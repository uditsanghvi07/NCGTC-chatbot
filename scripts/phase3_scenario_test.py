#!/usr/bin/env python3
"""
Phase 3/4 four-step scoped retrieval scenario test.

a) General NCGTC question → global website source
b) Upload a PDF (session scope), ask about it → session filename
c) Same general NCGTC question → still global
d) Upload a CSV, ask something only the CSV knows → CSV specifically
"""

from __future__ import annotations

import json
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from documents.processor import process_document, purge_session, stored_file_path  # noqa: E402
from documents.registry import create_document, init_documents_table  # noqa: E402
from rag.graph import run_chat_graph  # noqa: E402
from rag.retriever import retrieve  # noqa: E402


def _upload_bytes(session_id: str, filename: str, data: bytes, file_type: str) -> str:
    doc_id = str(uuid.uuid4())
    dest = stored_file_path(doc_id, filename)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    create_document(
        doc_id=doc_id,
        filename=filename,
        file_type=file_type,
        size_bytes=len(data),
        uploaded_by="phase3-test",
        status="processing",
        scope="session",
        session_id=session_id,
    )
    process_document(doc_id)
    return doc_id


def _sources_from_chunks(chunks) -> list[dict]:
    out = []
    for c in chunks:
        out.append(
            {
                "title": c.title,
                "url": c.url,
                "score": round(c.score, 4),
                "scope": (c.metadata or {}).get("scope"),
                "source_type": (c.metadata or {}).get("source_type"),
                "filename": (c.metadata or {}).get("filename"),
            }
        )
    return out


def main() -> int:
    init_documents_table()
    session_id = f"phase3-test-{uuid.uuid4()}"
    report: dict = {"session_id": session_id, "steps": []}

    # a) General NCGTC
    q_a = "What is the credit guarantee scheme?"
    chunks_a = retrieve(q_a, session_id=session_id, apply_gate=True)
    report["steps"].append(
        {
            "step": "a_general_ncgtc",
            "query": q_a,
            "sources": _sources_from_chunks(chunks_a),
            "scopes": sorted({(c.metadata or {}).get("scope") or "global" for c in chunks_a}),
        }
    )

    # b) Upload a tiny PDF-like text as .txt (PDF binary would need real PDF bytes;
    #    use docx/txt that the pipeline supports — plan allows PDF; we use a minimal
    #    real PDF via PyMuPDF if available, else txt).
    pdf_name = "session_widget_spec.pdf"
    try:
        import fitz

        doc = fitz.open()
        page = doc.new_page()
        page.insert_text(
            (72, 72),
            "SESSION ONLY WIDGET SPEC\nThe indigo widget serial is ZEBRA-9911.\n"
            "This fact appears nowhere on the NCGTC website.",
        )
        pdf_bytes = doc.tobytes()
        doc.close()
        _upload_bytes(session_id, pdf_name, pdf_bytes, "pdf")
    except Exception as exc:
        report["pdf_upload_error"] = str(exc)
        pdf_name = "session_widget_spec.txt"
        _upload_bytes(
            session_id,
            pdf_name,
            b"SESSION ONLY WIDGET SPEC\nThe indigo widget serial is ZEBRA-9911.\n",
            "txt",
        )

    q_b = "What is the indigo widget serial?"
    chunks_b = retrieve(q_b, session_id=session_id, apply_gate=True)
    report["steps"].append(
        {
            "step": "b_session_pdf",
            "query": q_b,
            "sources": _sources_from_chunks(chunks_b),
            "scopes": sorted({(c.metadata or {}).get("scope") or "global" for c in chunks_b}),
        }
    )

    # c) Same general question again
    chunks_c = retrieve(q_a, session_id=session_id, apply_gate=True)
    report["steps"].append(
        {
            "step": "c_general_again",
            "query": q_a,
            "sources": _sources_from_chunks(chunks_c),
            "scopes": sorted({(c.metadata or {}).get("scope") or "global" for c in chunks_c}),
        }
    )

    # d) CSV unique fact
    csv_name = "session_inventory.csv"
    csv_bytes = (
        b"sku,color,units\n"
        b"ALPHA-1,crimson,42\n"
        b"BETA-2,teal,7\n"
    )
    _upload_bytes(session_id, csv_name, csv_bytes, "csv")
    q_d = "How many units of ALPHA-1 crimson are in the inventory CSV?"
    chunks_d = retrieve(q_d, session_id=session_id, apply_gate=True)
    report["steps"].append(
        {
            "step": "d_session_csv",
            "query": q_d,
            "sources": _sources_from_chunks(chunks_d),
            "scopes": sorted({(c.metadata or {}).get("scope") or "global" for c in chunks_d}),
        }
    )

    # Also exercise LangGraph end-to-end on step a and b
    g_a = run_chat_graph(query=q_a, session_id=session_id, history=[])
    g_b = run_chat_graph(query=q_b, session_id=session_id, history=[])
    report["graph"] = {
        "a_intent": g_a.get("intent"),
        "a_sources": g_a.get("sources"),
        "a_grounding": g_a.get("grounding_passed"),
        "b_intent": g_b.get("intent"),
        "b_sources": g_b.get("sources"),
        "b_grounding": g_b.get("grounding_passed"),
    }

    # Cleanup test session uploads
    purge_session(session_id)

    out = ROOT / "data" / "phase3_scenario_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
