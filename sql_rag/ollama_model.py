"""Ollama text-generation adapter for the Text-to-SQL pipeline."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from config import (
    LLM_MODEL,
    LLM_PROVIDER,
    OLLAMA_BASE_URL,
    OPENAI_API_KEY,
    OPENAI_BASE_URL,
    OPENAI_DISABLE_THINKING,
)


class OllamaModelError(RuntimeError):
    """Raised when the active LLM provider cannot produce usable text."""


def create_chat_model(
    *,
    model: str | None = None,
    base_url: str | None = None,
    temperature: float = 0.1,
    max_tokens: int = 4096,
) -> Any:
    """Return a LangChain chat model object for the active LLM provider.

    Used by the Agent and any caller that needs a chat model object rather
    than a bare prompt-to-text callable.
    """
    if LLM_PROVIDER == "openai":
        try:
            from langchain_openai import ChatOpenAI
        except ImportError as exc:
            raise OllamaModelError(
                "未安装 langchain-openai，请执行 pip install langchain-openai"
            ) from exc

        extra_body: dict[str, Any] = {}
        if OPENAI_DISABLE_THINKING:
            # DeepSeek 新版模型默认开启思考模式，思考模式下工具调用会返回 400
            extra_body["thinking"] = {"type": "disabled"}

        return ChatOpenAI(
            model=model or LLM_MODEL,
            api_key=OPENAI_API_KEY,
            base_url=base_url or OPENAI_BASE_URL,
            temperature=temperature,
            max_tokens=max_tokens,
            extra_body=extra_body,
        )

    try:
        from langchain_ollama import ChatOllama
    except ImportError as exc:
        raise OllamaModelError("未安装 langchain-ollama") from exc

    return ChatOllama(
        model=model or LLM_MODEL,
        base_url=base_url or OLLAMA_BASE_URL,
        temperature=temperature,
        num_predict=max_tokens,
    )


def create_ollama_model_callable(
    *,
    llm: Any | None = None,
    model: str | None = None,
    base_url: str | None = None,
    temperature: float = 0.0,
    num_predict: int = 1024,
) -> Callable[[str], str]:
    """Create a prompt-to-text callable backed by the active LLM provider."""
    if llm is None:
        llm = create_chat_model(
            model=model,
            base_url=base_url,
            temperature=temperature,
            max_tokens=num_predict,
        )

    def call(prompt: str) -> str:
        if not isinstance(prompt, str) or not prompt.strip():
            raise OllamaModelError("Prompt 不能为空")

        try:
            response = llm.invoke(prompt)
        except Exception as exc:
            raise OllamaModelError(f"模型调用失败: {exc}") from exc

        text = _extract_response_text(response).strip()
        if not text:
            raise OllamaModelError("模型返回内容为空")
        return text

    return call


def _extract_response_text(response: Any) -> str:
    if isinstance(response, str):
        return response

    content = getattr(response, "content", response)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return "\n".join(parts)
    return ""

