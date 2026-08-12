"""Module 2 — RAG core & grounded prompting (pure functions, no HTTP/streaming)."""

from rag.intent import classify_intent, quick_precheck
from rag.message_builder import build_messages
from rag.retriever import apply_grounding_gate, is_document_referential, retrieve
from rag.types import Intent, RetrievedChunk

__all__ = [
    "RetrievedChunk",
    "Intent",
    "retrieve",
    "apply_grounding_gate",
    "is_document_referential",
    "classify_intent",
    "quick_precheck",
    "build_messages",
]
