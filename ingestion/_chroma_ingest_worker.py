"""
Child-process Chroma worker for knowledge-base ingestion (blue-green swap).

Isolated so a native segfault in Chroma bindings cannot take down the ingest CLI
or the API process. Supports bulk_add / count / rename / drop / list actions.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def _open_store(payload: dict):
    from langchain_chroma import Chroma
    from langchain_openai import OpenAIEmbeddings

    embeddings = OpenAIEmbeddings(
        model=payload["embedding_model"],
        api_key=payload["api_key"],
    )
    return Chroma(
        collection_name=payload["collection"],
        embedding_function=embeddings,
        persist_directory=payload["persist_directory"],
    ), embeddings


def _client(persist_directory: str):
    import chromadb

    return chromadb.PersistentClient(path=persist_directory)


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: _chroma_ingest_worker.py payload.json", file=sys.stderr)
        return 2

    payload = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    action = payload.get("action", "bulk_add")

    if action == "count":
        store, _ = _open_store(payload)
        count = store._collection.count()  # noqa: SLF001
        print("CHROMA_OK")
        print(json.dumps({"count": count}))
        return 0

    if action == "list_collections":
        client = _client(payload["persist_directory"])
        names = [c.name for c in client.list_collections()]
        print("CHROMA_OK")
        print(json.dumps({"collections": names}))
        return 0

    if action == "drop_collection":
        client = _client(payload["persist_directory"])
        name = payload["collection"]
        try:
            client.delete_collection(name)
        except Exception as exc:
            # Missing collection is fine during cleanup.
            print(f"drop warning: {exc}", file=sys.stderr)
        print("CHROMA_OK")
        print(json.dumps({"dropped": name}))
        return 0

    if action == "rename_collection":
        # Chroma has no native rename — copy into a new collection then drop old.
        from langchain_chroma import Chroma
        from langchain_core.documents import Document
        from langchain_openai import OpenAIEmbeddings

        embeddings = OpenAIEmbeddings(
            model=payload["embedding_model"],
            api_key=payload["api_key"],
        )
        persist = payload["persist_directory"]
        src_name = payload["from_collection"]
        dst_name = payload["to_collection"]

        client = _client(persist)
        existing = {c.name for c in client.list_collections()}
        if src_name not in existing:
            print(f"source collection missing: {src_name}", file=sys.stderr)
            return 1

        # Drop destination if it already exists (e.g. leftover _old).
        if dst_name in existing:
            client.delete_collection(dst_name)

        src = Chroma(
            collection_name=src_name,
            embedding_function=embeddings,
            persist_directory=persist,
        )
        raw = src._collection.get(include=["documents", "metadatas", "embeddings"])  # noqa: SLF001
        ids = raw.get("ids") or []
        documents = raw.get("documents") or []
        metadatas = raw.get("metadatas") or []
        embeddings_data = raw.get("embeddings")

        dst = Chroma(
            collection_name=dst_name,
            embedding_function=embeddings,
            persist_directory=persist,
        )
        if ids:
            # Prefer raw embeddings when available to avoid re-calling OpenAI.
            if embeddings_data is not None and len(embeddings_data) == len(ids):
                dst._collection.add(  # noqa: SLF001
                    ids=ids,
                    documents=documents,
                    metadatas=metadatas,
                    embeddings=list(embeddings_data),
                )
            else:
                docs = [
                    Document(page_content=doc or "", metadata=meta or {})
                    for doc, meta in zip(documents, metadatas, strict=False)
                ]
                dst.add_documents(documents=docs, ids=ids)

        client.delete_collection(src_name)
        print("CHROMA_OK")
        print(json.dumps({"renamed_from": src_name, "renamed_to": dst_name, "count": len(ids)}))
        return 0

    if action == "bulk_add":
        from langchain_core.documents import Document

        store, _ = _open_store(payload)
        docs = []
        for item in payload["documents"]:
            meta = {}
            for key, value in (item.get("metadata") or {}).items():
                if isinstance(value, (str, int, float, bool)) or value is None:
                    meta[key] = "" if value is None else value
                else:
                    meta[key] = str(value)
            docs.append(Document(page_content=item["page_content"], metadata=meta))
        store.add_documents(documents=docs, ids=payload["ids"])
        print("CHROMA_OK")
        print(json.dumps({"added": len(docs)}))
        return 0

    if action == "inspect_sources":
        store, _ = _open_store(payload)
        raw = store._collection.get(include=["metadatas"])  # noqa: SLF001
        counts: dict[str, int] = {}
        for meta in raw.get("metadatas") or []:
            if not meta:
                continue
            key = str(meta.get("source_url") or meta.get("url") or "<unknown>")
            counts[key] = counts.get(key, 0) + 1
        print("CHROMA_OK")
        print(json.dumps({"total": len(raw.get("ids") or []), "per_source": counts}))
        return 0

    print(f"unknown action: {action}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
