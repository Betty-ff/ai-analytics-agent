"""Small Chinese-friendly TF-IDF knowledge base for RAG."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity


@dataclass(frozen=True)
class KnowledgeChunk:
    source: str
    section: str
    text: str


@dataclass(frozen=True)
class SearchResult:
    source: str
    section: str
    text: str
    score: float


def split_markdown_document(
    text: str,
    source: str,
    *,
    max_chars: int = 1200,
) -> list[KnowledgeChunk]:
    """Split Markdown by level-two headings and cap chunk length."""
    if not isinstance(text, str) or not text.strip():
        return []

    sections: list[tuple[str, list[str]]] = []
    current_section = "正文"
    current_lines: list[str] = []
    parent_section = ""

    for line in text.splitlines():
        heading = re.match(r"^(##|###)\s+(.+?)\s*$", line)
        if heading:
            if current_lines and _has_body_text(current_lines):
                sections.append((current_section, current_lines))
            level = heading.group(1)
            title = heading.group(2).strip()
            if level == "##":
                parent_section = title
                current_section = title
            else:
                current_section = (
                    f"{parent_section} / {title}"
                    if parent_section
                    else title
                )
            current_lines = [line]
        else:
            current_lines.append(line)

    if current_lines:
        if _has_body_text(current_lines):
            sections.append((current_section, current_lines))

    chunks: list[KnowledgeChunk] = []
    for section, lines in sections:
        section_text = "\n".join(lines).strip()
        if not section_text:
            continue
        for part in _split_long_text(section_text, max_chars):
            chunks.append(
                KnowledgeChunk(
                    source=source,
                    section=section,
                    text=part,
                )
            )
    return chunks


def build_knowledge_base(
    documents: Mapping[str, str],
) -> "KnowledgeBase":
    """Build a knowledge base from source-name to document text."""
    chunks: list[KnowledgeChunk] = []
    for source, text in documents.items():
        chunks.extend(split_markdown_document(text, source))
    return KnowledgeBase(chunks)


class KnowledgeBase:
    """In-memory TF-IDF vector index with source citations."""

    def __init__(self, chunks: Sequence[KnowledgeChunk]):
        self.chunks = [
            chunk for chunk in chunks if chunk.text.strip()
        ]
        self._vectorizer: TfidfVectorizer | None = None
        self._matrix = None
        if self.chunks:
            self._vectorizer = TfidfVectorizer(
                analyzer="char",
                ngram_range=(2, 4),
                lowercase=True,
            )
            corpus = [
                f"{chunk.section}\n{chunk.text}"
                for chunk in self.chunks
            ]
            self._matrix = self._vectorizer.fit_transform(corpus)

    def search(self, query: str, top_k: int = 3) -> list[SearchResult]:
        """Return the most relevant chunks with source citations."""
        if (
            self._vectorizer is None
            or self._matrix is None
            or not isinstance(query, str)
            or not query.strip()
            or top_k < 1
        ):
            return []

        query_vector = self._vectorizer.transform([query])
        scores = cosine_similarity(query_vector, self._matrix).ravel()
        indices = scores.argsort()[::-1]

        results: list[SearchResult] = []
        for index in indices:
            score = float(scores[index])
            if score <= 0:
                continue
            chunk = self.chunks[int(index)]
            results.append(
                SearchResult(
                    source=chunk.source,
                    section=chunk.section,
                    text=chunk.text,
                    score=round(score, 6),
                )
            )
            if len(results) >= top_k:
                break
        return results


def _split_long_text(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]

    paragraphs = [part.strip() for part in text.split("\n\n") if part.strip()]
    if len(paragraphs) <= 1:
        return [
            text[index : index + max_chars].strip()
            for index in range(0, len(text), max_chars)
            if text[index : index + max_chars].strip()
        ]

    parts: list[str] = []
    current = ""
    for paragraph in paragraphs:
        candidate = f"{current}\n\n{paragraph}".strip()
        if current and len(candidate) > max_chars:
            parts.append(current)
            current = paragraph
        else:
            current = candidate
    if current:
        parts.append(current)
    return parts


def _has_body_text(lines: Sequence[str]) -> bool:
    return any(
        line.strip() and not re.match(r"^#{1,3}\s+", line)
        for line in lines
    )

