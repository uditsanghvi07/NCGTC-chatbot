"""Real-life government-employee style query battery for NCGTC chatbot."""
from __future__ import annotations

from openai import OpenAI

from config import CHAT_MODEL, OPENAI_API_KEY
from rag.graph import run_chat_graph
from rag.retriever import is_document_referential, warm_up

warm_up()
client = OpenAI(api_key=OPENAI_API_KEY)

# Session that has invoice + sales CSV
SID = "cba92c51-4f6e-4d18-a5b6-369d5514f0e2"

cases = [
    # A: vague / typo doc asks after upload
    ("expalin this", SID),
    ("explian", SID),
    ("what is this", SID),
    ("tell me bout this file", SID),
    ("wha is totl amont on inovice", SID),
    ("how meny row in this csv", SID),
    ("sumrise the sales data", SID),
    ("pls expln attached pdf", SID),
    ("detais of dis document", SID),
    # B: website with typos / missing words
    ("wat is credit guarntee scheme", None),
    ("what is eclgs", None),
    ("eligiblty for guarantee", None),
    ("who is ncgtc", None),
    ("guarntee fee rate", None),
    ("how 2 apply for cgtmse", None),
    # C: confusing / hallucination traps
    ("what is bitcoin price today", None),
    ("can you approve my loan now", None),
    ("hello", None),
    ("ok", None),
    # D: mixed - upload session but clear website ask
    ("what is ECLGS scheme", SID),
]


def answer(out: dict) -> str:
    if out.get("fallback_text"):
        return "FALLBACK: " + (out["fallback_text"] or "")[:220]
    msgs = out.get("openai_messages") or []
    if not msgs:
        return "(no messages)"
    max_tok = 220 if out.get("intent") == "grounded" else 120
    resp = client.chat.completions.create(
        model=CHAT_MODEL, messages=msgs, temperature=0.2, max_tokens=max_tok
    )
    return (resp.choices[0].message.content or "")[:320].replace("\n", " | ")


for q, sid in cases:
    use_sid = sid or "web-only-test"
    out = run_chat_graph(query=q, session_id=use_sid, history=[])
    intent = out.get("intent")
    srcs = [s.get("title", "")[:50] for s in (out.get("sources") or [])]
    prefer = is_document_referential(q, session_id=sid)
    print("=" * 64)
    print("Q:", q)
    print("intent:", intent, "| prefer_doc:", prefer, "| session:", bool(sid))
    print("sources:", srcs)
    print("ANS:", answer(out))
