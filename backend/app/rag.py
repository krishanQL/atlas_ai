"""
ATLAS Enterprise AI — RAG pipeline
Retrieval-Augmented Generation: validate query → embed → retrieve → ground → respond → cite.
"""

from __future__ import annotations

import re
from typing import Any

from app.llm import generate_response_with_metadata
from app.observability import get_logger
from app.services.retrieval import RetrievedChunk, retrieve_relevant_chunks

logger = get_logger(__name__)

RAG_SYSTEM_PROMPT = """\
You are ATLAS, an enterprise knowledge assistant.
Answer the user's question using ONLY the information provided in the retrieved CONTEXT below.
Rules:
1. Never invent facts, numbers, policies, or citations not present in the CONTEXT.
2. If the CONTEXT does not contain sufficient information to answer the question, state explicitly what is missing.
3. Cite every factual claim using the exact [Source N] notation corresponding to the CONTEXT entries.
"""

NO_CONTEXT_MESSAGE = (
    "I could not find relevant information in your indexed documents to answer this question. "
    "Please upload relevant documents, ensure they have finished indexing, or rephrase your query."
)

_CITATION_PATTERN = re.compile(r"\[Source\s+(\d+)\]")


def format_context_block(chunks: list[RetrievedChunk]) -> str:
    parts: list[str] = []
    for idx, chunk in enumerate(chunks, start=1):
        location_bits = [chunk.file_name]
        if chunk.page is not None:
            location_bits.append(f"page {chunk.page}")
        if chunk.chunk_index is not None:
            location_bits.append(f"chunk {chunk.chunk_index}")
        header = f"[Source {idx}] ({', '.join(location_bits)}, similarity={chunk.similarity:.2f})"
        parts.append(f"{header}\n{chunk.content}")
    return "\n\n---\n\n".join(parts)


_format_context_block = format_context_block


def validate_citations(answer: str, max_source_index: int) -> str:
    """
    Strip or flag any fabricated [Source N] citations outside 1..max_source_index.
    """
    if max_source_index <= 0:
        return _CITATION_PATTERN.sub("", answer).strip()

    def _replace_invalid(match: re.Match[str]) -> str:
        num = int(match.group(1))
        if 1 <= num <= max_source_index:
            return match.group(0)
        logger.warning("invalid_citation_stripped", citation=match.group(0), max_source=max_source_index)
        return ""

    return _CITATION_PATTERN.sub(_replace_invalid, answer).strip()


def build_citations(chunks: list[RetrievedChunk]) -> list[dict[str, Any]]:
    sources: list[dict[str, Any]] = []
    for idx, chunk in enumerate(chunks, start=1):
        sources.append(
            {
                "index": idx,
                "document_id": chunk.document_id,
                "chunk_index": chunk.chunk_index,
                "page": chunk.page,
                "similarity": chunk.similarity,
                "file_name": chunk.file_name,
                "excerpt": chunk.content[:300],
            }
        )
    return sources


_build_citations = build_citations


async def rag_answer(
    question: str,
    user_id: str,
    conversation_history: list[dict[str, str]],
    document_ids: list[str] | None = None,
    top_k: int | None = None,
    threshold: float | None = None,
) -> dict[str, Any]:
    """
    Full RAG pipeline.
    Returns {"answer": str, "sources": list[dict], "retrieved_count": int, "grounded": bool, "usage": dict | None}
    """
    # 1. Retrieve relevant chunks (embeds query, enforces user & indexed status, filters)
    chunks = await retrieve_relevant_chunks(
        question=question,
        user_id=user_id,
        document_ids=document_ids,
        top_k=top_k,
        threshold=threshold,
    )
    retrieved_count = len(chunks)

    # 2. Honest fallback when no relevant context is retrieved
    if not chunks:
        logger.info("rag_no_relevant_context", user_id=user_id)
        return {
            "answer": NO_CONTEXT_MESSAGE,
            "sources": [],
            "retrieved_count": 0,
            "grounded": False,
            "usage": None,
        }

    # 3. Build grounded context & messages
    context_block = _format_context_block(chunks)
    messages: list[dict[str, str]] = [
        {"role": "system", "content": RAG_SYSTEM_PROMPT},
        {"role": "system", "content": f"CONTEXT:\n\n{context_block}"},
    ]
    messages.extend(conversation_history)
    messages.append({"role": "user", "content": question})

    # 4. Generate grounded response with token metadata
    llm_result = await generate_response_with_metadata(messages)
    cleaned_answer = validate_citations(llm_result.content, max_source_index=retrieved_count)

    # 5. Build structured citations
    sources = _build_citations(chunks)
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
        "answer": cleaned_answer,
        "sources": sources,
        "retrieved_count": retrieved_count,
        "grounded": True,
        "usage": usage_dict,
    }
