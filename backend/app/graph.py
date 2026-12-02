"""
ATLAS Enterprise AI — LangGraph Workflow
Modular 9-node AI orchestration pipeline with typed state, memory windowing,
query understanding, RAG grounding, guardrails, and approval routing.
"""

from __future__ import annotations

import re
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.guardrails import GuardrailError, validate_input, validate_output
from app.llm import generate_response_with_metadata
from app.memory import load_conversation_history, save_conversation_turn
from app.observability import get_logger
from app.rag import (
    NO_CONTEXT_MESSAGE,
    RAG_SYSTEM_PROMPT,
    build_citations,
    format_context_block,
)
from app.services.approval_service import create_approval_request
from app.services.retrieval import RetrievedChunk, retrieve_relevant_chunks

logger = get_logger(__name__)

# Deterministic consequential-action rules (LLM cannot self-approve)
_SENSITIVE_ACTION_RULES: list[tuple[str, re.Pattern[str], str]] = [
    (
        "delete_documents",
        re.compile(r"\b(delete|remove|purge|wipe)\s+(all\s+)?(documents?|files?|knowledge\s+base)\b", re.IGNORECASE),
        "Bulk or irreversible document deletion requires human approval.",
    ),
    (
        "database_mutation",
        re.compile(r"\b(execute|run|apply)\s+(a\s+)?(database\s+migration|schema\s+change|drop\s+table|sql\s+update)\b", re.IGNORECASE),
        "Database mutation or migration requests require human approval.",
    ),
    (
        "external_communication",
        re.compile(r"\b(send|dispatch|email|broadcast)\s+(an?\s+)?(external\s+)?(email|report|notification)\s+to\b", re.IGNORECASE),
        "External communications require human approval.",
    ),
    (
        "access_change",
        re.compile(r"\b(grant|revoke|modify|elevate)\s+(user\s+)?(permissions?|roles?|admin\s+access)\b", re.IGNORECASE),
        "Permission or role changes require human approval.",
    ),
]

_FOLLOWUP_PRONOUNS = re.compile(r"\b(it|its|that|this|they|them|those|the\s+same)\b", re.IGNORECASE)


# ------------------------------------------------------------------ #
# Typed State Definition
# ------------------------------------------------------------------ #
class AtlasState(TypedDict, total=False):
    # Inputs
    user_id: str
    conversation_id: str
    question: str
    document_ids: list[str] | None

    # Processing
    validated_question: str
    history: list[dict[str, str]]
    intent: str
    search_query: str
    retrieved_chunks: list[RetrievedChunk]
    sources: list[dict[str, Any]]
    raw_answer: str
    grounded: bool
    usage: dict[str, Any] | None
    rag_result: dict[str, Any] | None

    # Approval routing
    requires_approval: bool
    action_type: str | None
    action_payload: dict[str, Any] | None
    approval_id: str | None
    approval_reason: str | None

    # Output
    assistant_message_id: str | None
    final_answer: str
    error: str | None
    started_at: float | None


# ------------------------------------------------------------------ #
# Query Understanding Helpers
# ------------------------------------------------------------------ #
def classify_action_sensitivity(text: str) -> tuple[bool, str | None, str | None]:
    """Deterministically detect consequential action requests."""
    for action_type, pattern, reason in _SENSITIVE_ACTION_RULES:
        if pattern.search(text):
            return True, action_type, reason
    return False, None, None


def rewrite_followup_query(question: str, history: list[dict[str, str]]) -> str:
    """
    If the query relies on pronouns and prior user turns exist, append brief
    context from the most recent user turn to improve vector retrieval recall.
    """
    if not history or not _FOLLOWUP_PRONOUNS.search(question):
        return question
    prior_user_turns = [m["content"] for m in history if m.get("role") == "user"]
    if not prior_user_turns:
        return question
    last_topic = prior_user_turns[-1][:200]
    return f"{last_topic} — {question}"


# ------------------------------------------------------------------ #
# Node Implementations
# ------------------------------------------------------------------ #
async def node_input_guardrail(state: AtlasState) -> dict[str, Any]:
    try:
        validated = validate_input(state["question"])
        return {"validated_question": validated, "error": None}
    except GuardrailError as exc:
        logger.warning("graph_input_guardrail_rejected", code=exc.code)
        return {"error": str(exc), "final_answer": ""}


def route_after_input_guardrail(state: AtlasState) -> str:
    return "finalize_response" if state.get("error") else "load_memory"


async def node_load_memory(state: AtlasState) -> dict[str, Any]:
    try:
        history = load_conversation_history(
            conversation_id=state["conversation_id"],
            user_id=state["user_id"],
        )
        return {"history": history}
    except Exception as exc:
        logger.exception("graph_load_memory_failed", reason=str(exc))
        return {"error": "Failed to load conversation history."}


async def node_understand_query(state: AtlasState) -> dict[str, Any]:
    if state.get("error"):
        return {}
    question = state["validated_question"]
    history = state.get("history", [])

    requires_approval, action_type, reason = classify_action_sensitivity(question)
    intent = "action_request" if requires_approval else "document_qa"
    search_query = rewrite_followup_query(question, history)

    logger.debug(
        "query_understood",
        intent=intent,
        requires_approval=requires_approval,
        action_type=action_type,
    )
    return {
        "intent": intent,
        "search_query": search_query,
        "requires_approval": requires_approval,
        "action_type": action_type,
        "action_payload": {"requested_command": question} if requires_approval else None,
        "approval_reason": reason,
    }


async def node_retrieve_context(state: AtlasState) -> dict[str, Any]:
    if state.get("error"):
        return {}
    try:
        chunks = await retrieve_relevant_chunks(
            question=state.get("search_query") or state["validated_question"],
            user_id=state["user_id"],
            document_ids=state.get("document_ids"),
        )
        sources = build_citations(chunks)
        return {"retrieved_chunks": chunks, "sources": sources}
    except Exception as exc:
        logger.exception("graph_retrieval_failed", reason=str(exc))
        return {"error": "Document retrieval failed."}


async def node_generate_response(state: AtlasState) -> dict[str, Any]:
    if state.get("error"):
        return {}

    chunks: list[RetrievedChunk] = state.get("retrieved_chunks", [])
    sources: list[dict[str, Any]] = state.get("sources", [])

    # Consequential action detected — do not execute; prepare approval explanation
    if state.get("requires_approval"):
        reason = state.get("approval_reason") or "Action requires human review."
        answer = (
            f"This request involves a sensitive action (`{state.get('action_type')}`) "
            f"and requires human approval before proceeding. Reason: {reason}"
        )
        return {
            "raw_answer": answer,
            "grounded": False,
            "usage": None,
            "rag_result": {
                "answer": answer,
                "sources": sources,
                "retrieved_count": len(chunks),
                "grounded": False,
            },
        }

    # Strict no-context honesty when no relevant chunks are found
    if not chunks:
        return {
            "raw_answer": NO_CONTEXT_MESSAGE,
            "grounded": False,
            "usage": None,
            "rag_result": {
                "answer": NO_CONTEXT_MESSAGE,
                "sources": [],
                "retrieved_count": 0,
                "grounded": False,
            },
        }

    context_block = format_context_block(chunks)
    messages: list[dict[str, str]] = [
        {"role": "system", "content": RAG_SYSTEM_PROMPT},
        {"role": "system", "content": f"CONTEXT:\n\n{context_block}"},
    ]
    messages.extend(state.get("history", []))
    messages.append({"role": "user", "content": state["validated_question"]})

    try:
        llm_result = await generate_response_with_metadata(messages)
        usage_dict = (
            {
                "input_tokens": llm_result.usage.input_tokens,
                "output_tokens": llm_result.usage.output_tokens,
                "total_tokens": llm_result.usage.total_tokens,
                "model": llm_result.usage.model,
            }
            if llm_result.usage
            else None
        )
        return {
            "raw_answer": llm_result.content,
            "grounded": True,
            "usage": usage_dict,
            "rag_result": {
                "answer": llm_result.content,
                "sources": sources,
                "retrieved_count": len(chunks),
                "grounded": True,
                "usage": usage_dict,
            },
        }
    except Exception as exc:
        err_str = str(exc)
        logger.exception("graph_generation_failed", reason=err_str)
        if "RESOURCE_EXHAUSTED" in err_str or "429" in err_str:
            return {"error": "AI provider rate limit exceeded. Please retry later."}
        return {"error": "Failed to generate AI response."}


async def node_output_guardrail(state: AtlasState) -> dict[str, Any]:
    if state.get("error"):
        return {}
    try:
        cleaned = validate_output(
            state.get("raw_answer", ""),
            sources=state.get("sources", []),
            grounded=bool(state.get("grounded", False)),
        )
        return {"raw_answer": cleaned}
    except GuardrailError as exc:
        logger.warning("graph_output_guardrail_rejected", code=exc.code)
        return {"error": str(exc), "final_answer": ""}


def node_approval_router(state: AtlasState) -> str:
    """Conditional edge: route to approval, persistence, or finalization."""
    if state.get("error"):
        return "finalize_response"
    if state.get("requires_approval"):
        return "request_approval"
    return "save_conversation"


async def node_request_approval(state: AtlasState) -> dict[str, Any]:
    """
    Persist a pending human-approval request in Supabase and halt execution
    of the consequential action until a human reviews it in the Approvals UI.
    """
    action_type = state.get("action_type") or "sensitive_action"
    reason = state.get("approval_reason") or "Consequential action requires human approval."
    payload = state.get("action_payload") or {"requested_command": state.get("validated_question", "")}
    if state.get("document_ids"):
        payload = {**payload, "document_ids": state["document_ids"]}

    try:
        record = create_approval_request(
            user_id=state["user_id"],
            conversation_id=state["conversation_id"],
            action_type=action_type,
            action_payload=payload,
            reason=reason,
        )
        answer = (
            f"Approval required for `{action_type}` (Request ID: `{record.id}`). "
            f"Reason: {reason} Please approve or reject this request in the Approvals dashboard."
        )
        return {
            "approval_id": record.id,
            "raw_answer": answer,
            "final_answer": answer,
        }
    except Exception as exc:
        logger.exception("graph_create_approval_failed", reason=str(exc))
        return {"error": "Failed to create human approval request."}


async def node_save_conversation(state: AtlasState) -> dict[str, Any]:
    if state.get("error"):
        return {"final_answer": ""}

    import time

    answer = state.get("raw_answer", "")
    started_at = state.get("started_at")
    latency_ms = (
        round((time.perf_counter() - float(started_at)) * 1000, 2)
        if isinstance(started_at, (int, float))
        else None
    )
    metadata = {
        "intent": state.get("intent", "document_qa"),
        "grounded": bool(state.get("grounded", False)),
        "usage": state.get("usage"),
        "latency_ms": latency_ms,
        "requires_approval": bool(state.get("requires_approval", False)),
        "approval_id": state.get("approval_id"),
        "action_type": state.get("action_type"),
    }
    try:
        _, assistant_msg_id = save_conversation_turn(
            conversation_id=state["conversation_id"],
            user_id=state["user_id"],
            user_content=state["validated_question"],
            assistant_content=answer,
            sources=state.get("sources", []),
            metadata=metadata,
        )
        return {"assistant_message_id": assistant_msg_id, "final_answer": answer}
    except Exception as exc:
        logger.exception("graph_save_conversation_failed", reason=str(exc))
        return {"error": "Failed to persist conversation turn."}


async def node_finalize_response(state: AtlasState) -> dict[str, Any]:
    if state.get("error"):
        return {"final_answer": state.get("final_answer") or ""}
    return {"final_answer": state.get("final_answer") or state.get("raw_answer", "")}


# ------------------------------------------------------------------ #
# Graph Assembly
# ------------------------------------------------------------------ #
def build_graph() -> StateGraph:
    g = StateGraph(AtlasState)

    g.add_node("input_guardrail", node_input_guardrail)
    g.add_node("load_memory", node_load_memory)
    g.add_node("understand_query", node_understand_query)
    g.add_node("retrieve_context", node_retrieve_context)
    g.add_node("generate_response", node_generate_response)
    g.add_node("output_guardrail", node_output_guardrail)
    g.add_node("request_approval", node_request_approval)
    g.add_node("save_conversation", node_save_conversation)
    g.add_node("finalize_response", node_finalize_response)

    g.add_edge(START, "input_guardrail")
    g.add_conditional_edges(
        "input_guardrail",
        route_after_input_guardrail,
        {
            "load_memory": "load_memory",
            "finalize_response": "finalize_response",
        },
    )
    g.add_edge("load_memory", "understand_query")
    g.add_edge("understand_query", "retrieve_context")
    g.add_edge("retrieve_context", "generate_response")
    g.add_edge("generate_response", "output_guardrail")

    g.add_conditional_edges(
        "output_guardrail",
        node_approval_router,
        {
            "save_conversation": "save_conversation",
            "request_approval": "request_approval",
            "finalize_response": "finalize_response",
        },
    )

    g.add_edge("request_approval", "save_conversation")
    g.add_edge("save_conversation", "finalize_response")
    g.add_edge("finalize_response", END)

    return g


def get_compiled_graph(checkpointer: Any = None):
    return build_graph().compile(checkpointer=checkpointer)
