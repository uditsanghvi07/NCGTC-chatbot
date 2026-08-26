"""Shared types for the RAG core."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Intent = Literal["conversational", "sensitive", "no_match", "grounded"]

VALID_INTENTS: frozenset[str] = frozenset(
    {"conversational", "sensitive", "no_match", "grounded"}
)


@dataclass(frozen=True)
class RetrievedChunk:
    """One retrieval hit that passed the relevance cutoff."""

    content: str
    title: str
    url: str
    score: float
    metadata: dict[str, Any] = field(default_factory=dict)

    def citation_label(self) -> str:
        title = (self.title or "").strip()
        if title:
            return title
        return (self.url or "NCGTC website").strip()
