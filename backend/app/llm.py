"""
ATLAS Enterprise AI — LLM integration (Google Gemini)
Modular provider interface so another LLM provider can be swapped in later.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Any, AsyncIterator, Protocol, runtime_checkable

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI

from app.config import get_settings
from app.observability import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class TokenUsage:
    """Provider-agnostic token usage metadata."""

    input_tokens: int
    output_tokens: int
    total_tokens: int
    model: str


@dataclass(frozen=True)
class LLMResult:
    """Structured LLM generation output with optional token metadata."""

    content: str
    model: str
    usage: TokenUsage | None = None
    finish_reason: str | None = None


@runtime_checkable
class LLMProvider(Protocol):
    """Abstract interface for chat completion providers."""

    async def generate(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.3,
    ) -> LLMResult: ...

    def stream(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.3,
    ) -> AsyncIterator[str]: ...


def _to_langchain_messages(messages: list[dict[str, str]]) -> list[BaseMessage]:
    lc_messages: list[BaseMessage] = []
    for m in messages:
        role = m.get("role", "user")
        content = m.get("content", "")
        if role == "system":
            lc_messages.append(SystemMessage(content=content))
        elif role == "user":
            lc_messages.append(HumanMessage(content=content))
        else:
            lc_messages.append(AIMessage(content=content))
    return lc_messages


def _extract_text(content: Any) -> str:
    """Normalise string or multimodal block list returned by LangChain into plain text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))
        return "".join(parts)
    return str(content) if content is not None else ""


def _extract_usage(response: Any, model_name: str) -> TokenUsage | None:
    meta = getattr(response, "usage_metadata", None)
    if not isinstance(meta, dict):
        return None
    input_t = int(meta.get("input_tokens", 0) or 0)
    output_t = int(meta.get("output_tokens", 0) or 0)
    total_t = int(meta.get("total_tokens", input_t + output_t) or (input_t + output_t))
    return TokenUsage(
        input_tokens=input_t,
        output_tokens=output_t,
        total_tokens=total_t,
        model=model_name,
    )


class GeminiLLMProvider:
    """Google Gemini implementation of LLMProvider via LangChain."""

    def __init__(self, model_name: str, api_key: str) -> None:
        self.model_name = model_name
        self._api_key = api_key

    def _client(self, temperature: float) -> ChatGoogleGenerativeAI:
        return ChatGoogleGenerativeAI(
            model=self.model_name,
            google_api_key=self._api_key,
            temperature=temperature,
        )

    async def generate(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.3,
    ) -> LLMResult:
        lc_messages = _to_langchain_messages(messages)
        client = self._client(temperature)
        response = await client.ainvoke(lc_messages)
        text = _extract_text(response.content)
        usage = _extract_usage(response, self.model_name)
        resp_meta = getattr(response, "response_metadata", {}) or {}
        finish_reason = resp_meta.get("finish_reason")
        logger.debug(
            "llm_generation_complete",
            model=self.model_name,
            tokens=usage.total_tokens if usage else None,
            finish_reason=finish_reason,
        )
        return LLMResult(
            content=text,
            model=self.model_name,
            usage=usage,
            finish_reason=finish_reason,
        )

    async def stream(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.3,
    ) -> AsyncIterator[str]:
        lc_messages = _to_langchain_messages(messages)
        client = self._client(temperature)
        async for chunk in client.astream(lc_messages):
            piece = _extract_text(chunk.content)
            if piece:
                yield piece


@lru_cache(maxsize=4)
def get_llm(temperature: float = 0.3) -> ChatGoogleGenerativeAI:
    """Return a cached LangChain-wrapped Gemini LLM."""
    settings = get_settings()
    model = ChatGoogleGenerativeAI(
        model=settings.gemini_model,
        google_api_key=settings.gemini_api_key,
        temperature=temperature,
    )
    logger.info("llm_initialized", model=settings.gemini_model)
    return model


@lru_cache(maxsize=1)
def get_llm_provider() -> LLMProvider:
    """Return the active modular LLM provider."""
    settings = get_settings()
    provider = GeminiLLMProvider(
        model_name=settings.gemini_model,
        api_key=settings.gemini_api_key,
    )
    logger.info("llm_provider_initialized", provider="gemini", model=settings.gemini_model)
    return provider


async def generate_response_with_metadata(
    messages: list[dict[str, str]],
    temperature: float = 0.3,
    provider: LLMProvider | None = None,
) -> LLMResult:
    """Generate a response and return text alongside token usage metadata."""
    active_provider = provider or get_llm_provider()
    return await active_provider.generate(messages, temperature=temperature)


async def generate_response(
    messages: list[dict[str, str]],
    temperature: float = 0.3,
    provider: LLMProvider | None = None,
) -> str:
    """
    Generate a single non-streaming response string.
    messages: list of {"role": "user"|"assistant"|"system", "content": "..."}
    """
    result = await generate_response_with_metadata(
        messages, temperature=temperature, provider=provider
    )
    return result.content


async def stream_response(
    messages: list[dict[str, str]],
    temperature: float = 0.3,
    provider: LLMProvider | None = None,
) -> AsyncIterator[str]:
    """Stream response text chunks asynchronously."""
    active_provider = provider or get_llm_provider()
    async for chunk in active_provider.stream(messages, temperature=temperature):
        yield chunk
