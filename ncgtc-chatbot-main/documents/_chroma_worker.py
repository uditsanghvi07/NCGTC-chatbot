"""
Child-process Chroma writer/deleter/searcher for uploaded docs.

Kept separate so a native segfault in Chroma bindings cannot take down the API.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def _scope_allows(meta: dict, session_id: str) -> bool:
    scope = str((meta or {}).get("scope") or "").strip().lower()
    if not scope:
        return False
    if scope == "global":
        return True
    if scope == "session":
        return bool(session_id) and str((meta or {}).get("session_id") or "").strip() == session_id
    return False


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: _chroma_worker.py payload.json", file=sys.stderr)
        return 2

    payload = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    action = payload.get("action", "add")

    from langchain_chroma import Chroma
    from langchain_core.documents import Document
    from langchain_openai import OpenAIEmbeddings

    embeddings = OpenAIEmbeddings(
        model=payload["embedding_model"],
        api_key=payload["api_key"],
    )
    store = Chroma(
        collection_name=payload["collection"],
        embedding_function=embeddings,
        persist_directory=payload["persist_directory"],
    )

    if action == "delete":
        doc_id = payload["doc_id"]
        try:
            store.delete(where={"doc_id": doc_id})
        except Exception:
            store.delete(where={"doc_id": {"$eq": doc_id}})
        print("CHROMA_OK")
        return 0

    if action == "delete_session":
        session_id = payload["session_id"]
        # Chroma where can't easily express (scope=session AND session_id=X) on
        # all versions — fetch ids via get+filter when needed.
        try:
            store.delete(where={"session_id": session_id})
        except Exception:
            try:
                store.delete(where={"session_id": {"$eq": session_id}})
            except Exception as exc:
                print(f"delete_session failed: {exc}", file=sys.stderr)
                return 1
        print("CHROMA_OK")
        return 0

    if action == "search":
        # Over-fetch then filter by scope in-process so we don't rely on complex
        # Chroma $or filters (version-dependent).
        k = int(payload.get("k", 5))
        session_id = str(payload.get("session_id") or "").strip()
        fetch_k = max(k * 5, 25)
        pairs = store.similarity_search_with_relevance_scores(payload["query"], k=fetch_k)
        results = []
        for doc, score in pairs:
            meta = dict(doc.metadata or {})
            if not _scope_allows(meta, session_id):
                continue
            results.append(
                {
                    "page_content": doc.page_content,
                    "metadata": meta,
                    "score": score,
                }
            )
            if len(results) >= k:
                break
        print("CHROMA_OK")
        print(json.dumps(results, ensure_ascii=False))
        return 0

    docs = [
        Document(page_content=item["page_content"], metadata=item.get("metadata") or {})
        for item in payload["documents"]
    ]
    for doc in docs:
        clean = {}
        for key, value in (doc.metadata or {}).items():
            if isinstance(value, (str, int, float, bool)) or value is None:
                clean[key] = "" if value is None else value
            else:
                clean[key] = str(value)
        if not clean.get("scope") and clean.get("session_id"):
            clean["scope"] = "session"
        doc.metadata = clean

    store.add_documents(documents=docs, ids=payload["ids"])
    print("CHROMA_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
