"""LLM 文本生成适配器（统一支持 vLLM 主生产 / Ollama 本地开发 / 外部 OpenAI 兼容 API）。

包含：
- 并发信号量限流（``LLM_MAX_CONCURRENCY``）
- 轻量连续失败熔断器（失败时显式提示模型不可用，绝不编造数字）
- 结构化时延与错误日志
- 轻量健康探活 ``check_llm_health()``
"""
from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen

from app.config import LLM_MAX_CONCURRENCY, LLMConfig, get_llm_config

logger = logging.getLogger("app.llm")


class OllamaModelError(RuntimeError):
    """Raised when the active LLM provider cannot produce usable text."""


class _CircuitBreaker:
    """轻量熔断器：连续失败达到阈值后短暂熔断，避免雪崩阻塞。"""

    def __init__(self, failure_threshold: int = 5, reset_seconds: float = 30.0) -> None:
        self.failure_threshold = failure_threshold
        self.reset_seconds = reset_seconds
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_at: float | None = None

    def allow(self) -> bool:
        with self._lock:
            if self._opened_at is None:
                return True
            if (time.monotonic() - self._opened_at) >= self.reset_seconds:
                self._opened_at = None
                self._failures = 0
                return True
            return False

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._opened_at = None

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._failures >= self.failure_threshold:
                self._opened_at = time.monotonic()

    def reset(self) -> None:
        with self._lock:
            self._failures = 0
            self._opened_at = None


_LLM_BREAKER = _CircuitBreaker()
_LLM_SEM_LOCK = threading.Lock()
_LLM_SEM_LIMIT = 0
_LLM_SEMAPHORE: threading.BoundedSemaphore | None = None


def _get_llm_semaphore() -> threading.BoundedSemaphore:
    global _LLM_SEM_LIMIT, _LLM_SEMAPHORE
    desired = max(1, int(os.environ.get("LLM_MAX_CONCURRENCY", str(LLM_MAX_CONCURRENCY))))
    with _LLM_SEM_LOCK:
        if _LLM_SEMAPHORE is None or _LLM_SEM_LIMIT != desired:
            _LLM_SEM_LIMIT = desired
            _LLM_SEMAPHORE = threading.BoundedSemaphore(desired)
        return _LLM_SEMAPHORE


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
    """Return a LangChain chat model object for the active LLM provider."""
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


def check_llm_health(
    llm_config: LLMConfig | None = None,
    *,
    timeout: float | None = None,
) -> dict[str, Any]:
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

    probe_timeout = float(timeout) if timeout is not None else min(float(cfg.timeout_seconds), 5.0)
    req = Request(probe_url, headers=headers, method="GET")
    try:
        with urlopen(req, timeout=probe_timeout) as resp:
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
    """Create a rate-limited, circuit-broken prompt-to-text callable."""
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
        if not _LLM_BREAKER.allow():
            raise OllamaModelError("模型服务暂时熔断，请稍后重试（不会编造数据）")

        sem = _get_llm_semaphore()
        t0 = time.perf_counter()
        with sem:
            try:
                response = llm.invoke(prompt)
            except Exception as exc:
                _LLM_BREAKER.record_failure()
                elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
                logger.warning("llm_call_failed latency_ms=%s error=%s", elapsed_ms, exc)
                raise OllamaModelError(f"模型调用失败: {exc}") from exc

        text = _extract_response_text(response).strip()
        if not text:
            _LLM_BREAKER.record_failure()
            raise OllamaModelError("模型返回内容为空")

        _LLM_BREAKER.record_success()
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        logger.debug("llm_call_ok latency_ms=%s chars=%d", elapsed_ms, len(text))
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
