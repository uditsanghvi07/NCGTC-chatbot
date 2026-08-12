"""Re-test the failure cases from the employee battery."""
from __future__ import annotations

from openai import OpenAI

from config import CHAT_MODEL, OPENAI_API_KEY
from rag.graph import run_chat_graph
from rag.retriever import is_document_referential, normalize_user_query, warm_up

warm_up()
client = OpenAI(api_key=OPENAI_API_KEY)
SID = "cba92c51-4f6e-4d18-a5b6-369d5514f0e2"

cases = [
    ("detais of dis document", SID),
    ("wha is totl amont on inovice", SID),
    ("expalin this", SID),
    ("pls expln attached pdf", SID),
    ("tell me bout this file", SID),
    ("wat is credit guarntee scheme", None),
    ("guarntee fee rate", None),
    ("what is ECLGS scheme", SID),
    ("hello", None),
    ("what is bitcoin price today", None),
]

for q, sid in cases:
    use_sid = sid or "web-only-test"
    print("=" * 64)
    print("Q:", q)
    print("normalized:", normalize_user_query(q))
    print("prefer_doc:", is_document_referential(q, session_id=sid))
    out = run_chat_graph(query=q, session_id=use_sid, history=[])
    srcs = [s.get("title", "")[:50] for s in (out.get("sources") or [])]
    print("intent:", out.get("intent"), "sources:", srcs)
    if out.get("fallback_text"):
        print("ANS:", out["fallback_text"][:200])
        continue
    msgs = out.get("openai_messages") or []
    if not msgs:
        print("ANS: (none)")
        continue
    resp = client.chat.completions.create(
        model=CHAT_MODEL, messages=msgs, temperature=0.2, max_tokens=200
    )
    print("ANS:", (resp.choices[0].message.content or "")[:280].replace("\n", " | "))
