"""Ollama text-generation adapter for the Text-to-SQL pipeline."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from config import LLM_MODEL, OLLAMA_BASE_URL


class OllamaModelError(RuntimeError):
    """Raised when Ollama generation cannot produce usable text."""


def create_ollama_model_callable(
    *,
    llm: Any | None = None,
    model: str | None = None,
    base_url: str | None = None,
    temperature: float = 0.0,
    num_predict: int = 1024,
) -> Callable[[str], str]:
    """Create a prompt-to-text callable backed by ChatOllama."""
    if llm is None:
        try:
            from langchain_ollama import ChatOllama
        except ImportError as exc:
            raise OllamaModelError("未安装 langchain-ollama") from exc

        llm = ChatOllama(
            model=model or LLM_MODEL,
            base_url=base_url or OLLAMA_BASE_URL,
            temperature=temperature,
            num_predict=num_predict,
        )

    def call(prompt: str) -> str:
        if not isinstance(prompt, str) or not prompt.strip():
            raise OllamaModelError("Prompt 不能为空")

        try:
            response = llm.invoke(prompt)
        except Exception as exc:
            raise OllamaModelError(f"Ollama 调用失败: {exc}") from exc

        text = _extract_response_text(response).strip()
        if not text:
            raise OllamaModelError("Ollama 返回内容为空")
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

