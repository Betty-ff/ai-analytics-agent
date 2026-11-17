"""Local embedding providers with no external API dependency."""

from __future__ import annotations

import hashlib
import json
import math
import urllib.error
import urllib.request
from collections.abc import Sequence
from typing import Protocol

from config import EMBEDDING_MODEL, EMBEDDING_PROVIDER, OLLAMA_BASE_URL


class EmbeddingProvider(Protocol):
    model: str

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
