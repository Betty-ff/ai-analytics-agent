"""Local embedding providers with no external API dependency."""

from __future__ import annotations

import hashlib
import json
import math
import urllib.error
import urllib.request
from collections.abc import Sequence
from typing import Any, Protocol

from config import EMBEDDING_MODEL, EMBEDDING_PROVIDER, OLLAMA_BASE_URL


class EmbeddingRuntimeError(RuntimeError):
    """Raised when an embedding provider is unavailable or invalid."""


class EmbeddingProvider(Protocol):
    model: str
    provider_name: str
    is_fallback: bool

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one dense vector per input text."""


class OllamaEmbeddingProvider:
    """Ollama embedding provider using only localhost HTTP."""

    def __init__(
        self,
        model: str = EMBEDDING_MODEL,
        *,
        base_url: str = OLLAMA_BASE_URL,
        timeout_seconds: float = 120.0,
    ):
        self.model = model
        self.provider_name = "ollama"
        self.is_fallback = False
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        values = [str(text) for text in texts]
        if not values:
            return []
        try:
            payload = self._post_json(
                "/api/embed",
                {"model": self.model, "input": values},
            )
            embeddings = payload.get("embeddings")
            if isinstance(embeddings, list) and len(embeddings) == len(values):
                return [_normalize(vector) for vector in embeddings]
        except (urllib.error.URLError, TimeoutError, ValueError):
            pass

        return [
            _normalize(
                self._post_json(
                    "/api/embeddings",
                    {"model": self.model, "prompt": value},
                ).get("embedding", [])
            )
            for value in values
        ]

    def _post_json(self, path: str, payload: dict) -> dict:
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(
            request,
            timeout=self.timeout_seconds,
        ) as response:
            return json.loads(response.read().decode("utf-8"))


class HashingEmbeddingProvider:
    """Deterministic local fallback for tests and offline smoke checks."""

    def __init__(self, *, dimensions: int = 256):
        self.model = f"hash-{dimensions}"
        self.provider_name = "hash"
        self.is_fallback = True
        self.dimensions = dimensions

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._embed_one(str(text)) for text in texts]

    def _embed_one(self, text: str) -> list[float]:
        vector = [0.0] * self.dimensions
        normalized = text.casefold()
        for width in (2, 3, 4):
            for index in range(max(0, len(normalized) - width + 1)):
                token = normalized[index : index + width]
                digest = hashlib.sha256(token.encode("utf-8")).digest()
                bucket = int.from_bytes(digest[:4], "big") % self.dimensions
                sign = 1.0 if digest[4] % 2 else -1.0
                vector[bucket] += sign
        return _normalize(vector)


def create_embedding_provider(
    provider: str | None = None,
    model: str | None = None,
) -> EmbeddingProvider:
    """Create the configured local embedding provider."""
    active_provider = (provider or EMBEDDING_PROVIDER).strip().lower()
    if active_provider == "ollama":
        return OllamaEmbeddingProvider(model or EMBEDDING_MODEL)
    if active_provider == "hash":
        return HashingEmbeddingProvider()
    raise ValueError(f"不支持的 Embedding Provider: {active_provider}")


def preflight_embedding_provider(
    provider: EmbeddingProvider,
    *,
    allow_fallback: bool = True,
    sample_texts: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Validate that a provider returns usable vectors before evaluation."""
    if not allow_fallback and bool(getattr(provider, "is_fallback", False)):
        raise EmbeddingRuntimeError(
            "正式评测不允许使用 fallback Embedding Provider"
        )

    texts = list(
        sample_texts
        or (
            "RAG embedding health check",
            "GMV 与退款口径",
        )
    )
    if not texts:
        raise EmbeddingRuntimeError("Embedding preflight 样本不能为空")

    try:
        vectors = provider.embed(texts)
    except Exception as exc:
        raise EmbeddingRuntimeError(
            f"Embedding Provider 调用失败: {type(exc).__name__}: {exc}"
        ) from exc

    if not isinstance(vectors, list) or len(vectors) != len(texts):
        raise EmbeddingRuntimeError(
            "Embedding Provider 返回的向量数量与输入不一致"
        )

    dimensions: set[int] = set()
    for index, vector in enumerate(vectors):
        if not isinstance(vector, list) or not vector:
            raise EmbeddingRuntimeError(
                f"Embedding 向量为空：样本 {index}"
            )
        numeric = []
        for value in vector:
            try:
                number = float(value)
            except (TypeError, ValueError) as exc:
                raise EmbeddingRuntimeError(
                    f"Embedding 向量包含非数值：样本 {index}"
                ) from exc
            if not math.isfinite(number):
                raise EmbeddingRuntimeError(
                    f"Embedding 向量包含非有限值：样本 {index}"
                )
            numeric.append(number)
        if not any(abs(value) > 1e-12 for value in numeric):
            raise EmbeddingRuntimeError(
                f"Embedding 向量全为零：样本 {index}"
            )
        dimensions.add(len(numeric))

    if len(dimensions) != 1:
        raise EmbeddingRuntimeError(
            "Embedding 向量维度不一致：" + "、".join(map(str, sorted(dimensions)))
        )

    return {
        "provider": str(getattr(provider, "provider_name", "unknown")),
        "model": str(getattr(provider, "model", "unknown")),
        "dimensions": next(iter(dimensions)),
        "is_fallback": bool(getattr(provider, "is_fallback", False)),
        "sample_count": len(texts),
    }


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    return float(
        sum(a * b for a, b in zip(left, right))
        / (
            math.sqrt(sum(a * a for a in left))
            * math.sqrt(sum(b * b for b in right))
            or 1.0
        )
    )


def _normalize(vector: Sequence[float]) -> list[float]:
    values = [float(value) for value in vector]
    norm = math.sqrt(sum(value * value for value in values))
    if norm == 0:
        return values
    return [value / norm for value in values]
