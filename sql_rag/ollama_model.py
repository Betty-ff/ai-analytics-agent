"""Ollama text-generation adapter for the Text-to-SQL pipeline."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen

from config import LLMConfig, get_llm_config


class OllamaModelError(RuntimeError):
    """Raised when the active LLM provider cannot produce usable text."""


def _is_deepseek_endpoint(base_url: str) -> bool:
    return "deepseek" in (base_url or "").lower()


def create_chat_model(
    *,
    model: str | None = None,
    base_url: str | None = None,
    provider: str | None = None,
    temperature: float = 0.1,
    max_tokens: int = 4096,
    timeout: float | None = None,
    max_retries: int | None = None,
    disable_thinking: bool | None = None,
) -> Any:
    """Return a LangChain chat model object for the active LLM provider.

    Used by the Agent and any caller that needs a chat model object rather
    than a bare prompt-to-text callable. Supports ``ollama``, ``openai``
    (external OpenAI-compatible API), and ``vllm`` (local OpenAI-compatible
    endpoint without DeepSeek-specific ``thinking`` parameters).
    """
    cfg = get_llm_config(
        provider=provider,
        model=model,
        base_url=base_url,
        timeout_seconds=timeout,
        max_retries=max_retries,
        disable_thinking=disable_thinking,
    )

    if cfg.provider in {"openai", "vllm"}:
        try:
            from langchain_openai import ChatOpenAI
        except ImportError as exc:
            raise OllamaModelError(
                "未安装 langchain-openai，请执行 pip install langchain-openai"
            ) from exc

        extra_body: dict[str, Any] = {}
        if cfg.provider == "openai" and cfg.disable_thinking and _is_deepseek_endpoint(cfg.base_url):
            # DeepSeek 新版模型默认开启思考模式，思考模式下工具调用会返回 400
            extra_body["thinking"] = {"type": "disabled"}

        kwargs: dict[str, Any] = {
            "model": cfg.model,
            "api_key": cfg.api_key or ("EMPTY" if cfg.provider == "vllm" else ""),
            "base_url": cfg.base_url,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "timeout": cfg.timeout_seconds,
            "max_retries": cfg.max_retries,
        }
        if extra_body:
            kwargs["extra_body"] = extra_body

        return ChatOpenAI(**kwargs)

    try:
        from langchain_ollama import ChatOllama
    except ImportError as exc:
        raise OllamaModelError("未安装 langchain-ollama") from exc

    return ChatOllama(
        model=cfg.model,
        base_url=cfg.base_url,
        temperature=temperature,
        num_predict=max_tokens,
        client_kwargs={"timeout": cfg.timeout_seconds},
    )


def check_llm_health(llm_config: LLMConfig | None = None) -> dict[str, Any]:
    """轻量检查 LLM Provider 连通性，永不抛出未捕获异常。"""
    cfg = llm_config or get_llm_config()
    if cfg.provider == "openai" and not cfg.api_key:
        return {
            "ok": False,
            "provider": cfg.provider,
            "model": cfg.model,
            "detail": "未配置 OPENAI_API_KEY",
        }

    if cfg.provider == "ollama":
        probe_url = f"{cfg.base_url.rstrip('/')}/api/tags"
    else:
        probe_url = f"{cfg.base_url.rstrip('/')}/models"

    headers: dict[str, str] = {}
    if cfg.api_key and cfg.api_key != "EMPTY":
        headers["Authorization"] = f"Bearer {cfg.api_key}"

    req = Request(probe_url, headers=headers, method="GET")
    try:
        with urlopen(req, timeout=min(float(cfg.timeout_seconds), 5.0)) as resp:
            status = getattr(resp, "status", 200)
        return {
            "ok": 200 <= int(status) < 400,
            "provider": cfg.provider,
            "model": cfg.model,
            "detail": f"HTTP {status}",
        }
    except URLError as exc:
        return {
            "ok": False,
            "provider": cfg.provider,
            "model": cfg.model,
            "detail": f"端点不可达: {exc.reason}",
        }
    except Exception as exc:
        return {
            "ok": False,
            "provider": cfg.provider,
            "model": cfg.model,
            "detail": f"健康检查失败: {exc}",
        }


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

