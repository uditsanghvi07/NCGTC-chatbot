# NCGTC RAG Chatbot — Complete System Guide

Grounded Q&A assistant for **National Credit Guarantee Trustee Company (NCGTC), India**.

The chatbot answers **only from published NCGTC material** — scraped website pages, linked PDFs/DOCX from the site, and documents uploaded by staff or end-users. It does **not** invent scheme facts from general AI knowledge.

This document explains the full system end-to-end: how a message becomes an answer, how PDFs and CSVs are handled, how sessions work, how response speed is optimized, what every major folder/file does, and how security and privacy are enforced.

---

## Table of contents

1. [Big picture](#1-big-picture)
2. [End-to-end chat flow](#2-end-to-end-chat-flow)
3. [RAG pipeline (Module 2)](#3-rag-pipeline-module-2)
4. [Response speed optimizations](#4-response-speed-optimizations)
5. [Knowledge ingestion (Module 1)](#5-knowledge-ingestion-module-1)
6. [Document uploads — PDF, CSV, and more (Module 4)](#6-document-uploads--pdf-csv-and-more-module-4)
7. [Sessions and memory](#7-sessions-and-memory)
8. [Backend API (Module 3)](#8-backend-api-module-3)
9. [Frontend apps](#9-frontend-apps)
10. [Project structure — what each part means](#10-project-structure--what-each-part-means)
11. [Security and privacy](#11-security-and-privacy)
12. [Setup and daily run](#12-setup-and-daily-run)
13. [Configuration reference](#13-configuration-reference)
14. [Troubleshooting](#14-troubleshooting)
15. [How vectors work in this project](#15-how-vectors-work-in-this-project)
16. [Curated knowledge (manual high-priority facts)](#16-curated-knowledge-manual-high-priority-facts)
17. [Reliability features we built](#17-reliability-features-we-built)
18. [Complete file-by-file reference](#18-complete-file-by-file-reference)

---

## 1. Big picture

The system has **six logical modules** that work together:

| Module | Folder(s) | What it does |
|--------|-----------|--------------|
| **1 — Ingestion** | `ingestion/`, `ingest.py` | Crawl ncgtc.in, download linked PDFs/DOCX, chunk, embed → knowledge base |
| **2 — RAG** | `rag/` | Retrieve relevant chunks, classify intent, build prompts, anti-hallucination gates |
| **3 — Backend API** | `backend/` | FastAPI server: chat streaming, sessions, rate limits, geo lookup |
| **4 — Documents** | `documents/` | Upload pipeline: extract text, chunk/embed, CSV parquet store, vector search |
| **5 — Admin panel** | `admin/` | Internal React app for staff: login, view sessions, manage global uploads |
| **6 — Public chat** | `widget/` | Public React chat app: sidebar history, streaming replies, inline file attach |

### Architecture diagram

```text
┌─────────────────────────────────────────────────────────────────────────────┐
│  PUBLIC CHAT (widget :5174)          ADMIN PANEL (admin :5173)              │
│  - New chat / history                - Login (bcrypt + bearer token)        │
│  - Stream messages                   - View sessions + IP/location          │
│  - Attach PDF/CSV/…                  - Upload global knowledge docs         │
└───────────────┬──────────────────────────────────────┬──────────────────────┘
                │  POST /chat/stream (SSE)              │  /admin/*
                │  POST /chat/documents/upload          │
                ▼                                       ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│  FASTAPI BACKEND (:8000)  —  backend/main.py                               │
│  - Session + message SQLite (data/chat_history.db)                          │
│  - In-memory last-N-turn buffer (backend/memory.py)                         │
│  - Rate limits (SlowAPI)  - CORS  - Background geo + upload TTL cleanup     │
└───────────────┬─────────────────────────────────────────────────────────────┘
                │
                ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│  LANGGRAPH RAG  —  rag/graph.py                                             │
│  intent_classifier → scoped_retrieval → grounding_gate → generation         │
└───────────────┬─────────────────────────────────────────────────────────────┘
                │
      ┌─────────┴─────────┐
      ▼                   ▼
┌──────────────┐   ┌──────────────────────────────────────┐
│ WEBSITE KB   │   │ UPLOADED DOCS                         │
│ SQLite ANN   │   │ SQLite ANN (uploaded_vectors.db)      │
│ knowledge_   │   │ + optional Chroma fallback            │
│ vectors.db   │   │ + CSV parquet (data/csv_store/)       │
│ OR Chroma    │   │                                       │
│ data/chroma/ │   │ scope=global (admin) or session (chat)│
└──────────────┘   └──────────────────────────────────────┘
                │
                ▼
         OpenAI API
    (embeddings + gpt-4o-mini stream)
```

### Three knowledge sources

| Source | How it gets in | Vector store | Who can add it |
|--------|----------------|--------------|----------------|
| **Website pages** | `python ingest.py` crawl | `data/knowledge_vectors.db` or `data/chroma/` | Automated crawl |
| **Linked site PDFs/DOCX** | Crawl discovers links → download | Same as website KB | Automated crawl |
| **Uploaded files** | Admin or chat attach | `data/uploaded_vectors.db` | Staff (global) or user (session) |

> **Windows / Python 3.14 note:** Chroma's native bindings sometimes segfault on write. The system automatically falls back to **SQLite vector mirrors** (`knowledge_vectors.db`, `uploaded_vectors.db`) with in-memory numpy ANN search. Functionality is the same; only the storage engine differs.

---

## 2. End-to-end chat flow

Here is exactly what happens when a user sends a message in the public chat app.

### Step-by-step

```text
1. USER TYPES MESSAGE
   Widget sends POST /chat/stream
   Body: { session_id, message, display_name? }

2. BACKEND RECEIVES (backend/main.py)
   ├─ Rate-limit check (20/min per IP by default)
   ├─ Create session row if new (IP, user-agent, display_name)
   ├─ Start background geo lookup (never blocks first token)
   ├─ Save user message → SQLite (permanent audit log)
   ├─ Load last N turns from in-memory buffer
   └─ Call iter_sse_chat() → LangGraph

3. LANGGRAPH PREPARE (rag/graph.py) — runs in worker thread
   ├─ intent_classifier: greeting/sensitive? → skip retrieval
   ├─ scoped_retrieval: embed query + search KB + uploads
   ├─ grounding_gate: score threshold — pass or "not found"
   ├─ content_router: CSV structured path vs plain text
   └─ generation: build OpenAI messages with CONTEXT block

4. STREAM RESPONSE (backend/chat.py)
   ├─ SSE event: meta (intent, sources, chunk_count)
   ├─ SSE events: token (streaming text deltas)
   └─ SSE event: done (full text + source titles)

5. PERSIST
   ├─ Save assistant message → SQLite
   └─ Append to in-memory buffer (last 4–6 turns)
```

### SSE event types

| Event | When | Payload |
|-------|------|---------|
| `meta` | First | `intent`, `sources`, `chunk_count`, `grounding_passed` |
| `token` | During stream | `content` (one text fragment) |
| `done` | End | `content` (full reply), `sources` |
| `error` | Failure | `message` |

### Intent routing (what kind of answer?)

Every message is classified into one of four intents:

| Intent | Meaning | LLM behavior |
|--------|---------|--------------|
| **grounded** | Relevant chunks found | Answer **only** from CONTEXT; cite source titles |
| **no_match** | Real question, nothing relevant | Admit gap; redirect to official site/contact |
| **conversational** | Hello, thanks, small talk | Warm short reply; no scheme facts |
| **sensitive** | Self-harm, violence, illegal | Calm refusal; no NCGTC product talk |

**Anti-hallucination rule:** The model never receives NCGTC facts unless `intent=grounded` **and** chunks passed the grounding gate. The `no_match` path uses a fixed template — no LLM invention of scheme details.

---

## 3. RAG pipeline (Module 2)

### 3.1 LangGraph nodes (`rag/graph.py`)

```text
                    ┌──────────────────┐
                    │ intent_classifier │
                    └────────┬─────────┘
              conversational/sensitive?
                    │              │
                   yes             no
                    │              │
                    ▼              ▼
              ┌──────────┐   ┌─────────────────┐
              │generation│   │scoped_retrieval │
              └──────────┘   └────────┬────────┘
                                      │
                                      ▼
                              ┌───────────────┐
                              │ grounding_gate │
                              └───────┬───────┘
                          pass?       │        fail?
                            │         │         │
                            ▼         │         ▼
                    ┌──────────────┐  │   ┌──────────┐
                    │content_router│  │   │ fallback │
                    └──────┬───────┘  │   └──────────┘
                           │          │
                           ▼          │
                    ┌──────────┐       │
                    │generation│◄──────┘
                    └──────────┘
```

| Node | File | Job |
|------|------|-----|
| `intent_classifier` | `rag/intent.py` | Quick regex check for greetings/sensitive — skip expensive retrieval |
| `scoped_retrieval` | `rag/retriever.py` | Embed query once; search website KB + uploads |
| `grounding_gate` | `rag/retriever.py` | Score threshold — reject weak matches |
| `content_router` | `rag/graph.py` | Detect CSV/structured chunks |
| `generation` | `rag/message_builder.py` | Build system prompt + history + user message |
| `fallback` | `rag/graph.py` | Fixed "not in published material" text — no LLM |

### 3.2 Retrieval (`rag/retriever.py`)

**Website knowledge base search:**
1. Prefer `ingestion/sqlite_kb.py` in-memory numpy index (fast cosine similarity).
2. Fall back to Chroma `similarity_search_with_relevance_scores` if SQLite KB is empty.

**Uploaded document search:**
1. `documents/vectorstore.py` — SQLite ANN index over `uploaded_vectors.db`.
2. Searches both `scope=global` (admin uploads) and `scope=session` (chat attachments).

**Document-referential detection** — when the user says things like:
- "explain this file", "EXPALIN", "how many rows", "summarize the CSV", "sales data"

…the retriever:
1. Injects **leading chunks** from the session upload (not empty PDF headers).
2. Injects **CSV overview** (row count, columns, sample rows) from parquet.
3. Focuses on **one best upload** (latest or filename match) for vague "EXPLAIN" asks.
4. Uses a **lower score threshold** for uploads (`0.12` vs `0.39` for website).

### 3.3 Grounding gate

Chunks must clear a relevance score to be used:

| Source | Default threshold | Why different |
|--------|-------------------|---------------|
| Website pages | `0.39` | Calibrated on real NCGTC Q&A vs off-topic |
| Uploaded docs | `0.12` | Short/vague doc questions score lower naturally |

Additional rules:
- **Margin filter:** Keep chunks within `0.08` of the best score (avoid noise).
- **Upload path:** When user asks about "the file", only **their session's** upload chunks count.
- **Fail closed:** No chunks above threshold → `no_match` (never guess).

### 3.4 Prompts (`rag/prompts.py`)

Two system prompts:

**GROUNDED** — injected with a `CONTEXT` block built from retrieved chunks:
- Answer ONLY from context (website pages + uploaded files).
- **Current vs historical:** prefer newest dated source for leadership; only use old names when user asks about the past.
- **Role matching:** CEO ≠ COO ≠ CFO — answer the specific role asked.
- **Financial clarity:** distinguish NCGTC revenue, total income, trust corpus, and cumulative guarantees.
- Must explain/summarize uploaded docs when user asks.
- Handle typos like "EXPALIN".
- Cite source titles at the end.
- Plain text, no markdown, match user's language (English/Hindi/Hinglish).

**UNGROUNDED** — for conversational / sensitive / no_match:
- No NCGTC facts from memory.
- Branch-specific handling (greeting vs safety vs "not found").

### 3.5 Intent classification (`rag/intent.py`)

**Rule-based first** (no extra API call):
- Regex for greetings, small talk, sensitive topics, NCGTC keywords.
- Structural rule: chunks present + info question → `grounded`; no chunks → `no_match`.

**LLM fallback is disabled in production graph** (`use_llm_fallback=False`) to save latency. Rules cover the common cases.

### 3.6 Recency ranking — always prefer up-to-date facts (`rag/recency.py`)

**Problem:** Pure cosine similarity can return an old AGM notice or appointment circular instead of the current Board/Management page — e.g. wrong CEO name.

**Solution:** When the user asks a *current-fact* question (who is CEO/COO/CFO, management team, etc.), retrieval does more than vector search:

| Step | What happens |
|------|----------------|
| Detect intent | `is_current_fact_query()` — "who is CEO", "new CEO", "coo?" |
| Wider search | Pull more candidates (`search_k` > `top_k`) before ranking |
| Parse dates | `best_content_date()` reads "as on November 2025", `Date:` lines, FY years from chunk text |
| Recency boost | `recency_sort_key()` — newer dated chunks rank higher |
| Role boost | `ceo_role_boost()` — CEO query boosts CEO mentions, penalizes COO-only chunks |
| Stale filter | `filter_stale_leadership_chunks()` — drop old leadership text when a newer org page exists |
| Org page priority | Board/Management/organization URLs treated as "live" even without a date |

**Historical questions** (`who was CEO in 2018`, `former chairman`) flip the logic via `is_historical_query()` and `historical_year_sort_key()` — older dated sources are preferred.

**Important distinction encoded in prompts:** NCGTC corporate revenue (₹29–33 crore) ≠ guarantee corpus (₹94,000+ crore) ≠ cumulative guarantees (₹9 lakh crore). Curated financial files make this explicit.

### 3.7 Query normalization & short follow-ups (`rag/retriever.py`)

Before retrieval, `normalize_user_query()` fixes common typos and expands conversational follow-ups:

| User types | Normalized to |
|------------|---------------|
| `cheif excuiteve offcicer` | `chief executive officer` |
| `ok and coo ?` / `coo?` / `and cfo?` | `who is the coo of NCGTC` |
| `namste` / `kese ho` | kept for intent classifier (Hinglish) |

This lets users ask leadership questions in natural chat style without losing retrieval accuracy.

### 3.8 Multi-document focus — new vs previous upload

When a session has **multiple uploaded files**, the retriever picks one *focus document*:

| User signal | Focus document |
|-------------|----------------|
| "summarize this" / "new document" / "latest file" | Most recently uploaded |
| "previous document" / "old file" / "that resume" | Second-latest or filename match |
| `UditSanghviResume07-1.pdf` | Named file in session |

`message_builder.py` then filters chat history so old assistant answers about a different file do not bleed into the new document context. The prompt shows `ACTIVE UPLOADED DOCUMENT(S) FOR THIS TURN: …` so the LLM knows which file to answer about.

---

## 4. Response speed optimizations

These optimizations keep typical responses fast without sacrificing accuracy.

### 4.1 Startup warm-up

On backend start (`backend/main.py` lifespan):
- `warm_up_retriever()` loads numpy ANN indexes for website KB + uploads into RAM.
- First user message does not pay cold-start import/DB cost.

### 4.2 Skip retrieval when unnecessary

| Condition | Savings |
|-----------|---------|
| Greeting / sensitive (`quick_precheck`) | Skip embed + vector search entirely (~0 ms prepare) |
| Pure NCGTC website question | Skip upload vector scan (thousands of vectors avoided) |
| Document summarize with leading chunks | Skip website KB embed + search |
| CSV "how many rows" | Use overview chunk only — skip scanning row embeddings |

### 4.3 Single embed per turn

One OpenAI `embed_query()` call is shared between website KB search and upload search (`ingestion/sqlite_kb.embed_query`).

### 4.4 In-memory ANN indexes

Both `sqlite_kb.py` and `documents/vectorstore.py` keep vectors in numpy matrices with precomputed norms. Search is O(n) cosine similarity in RAM — no per-query SQLite reads.

### 4.5 Async / threaded boundaries

| Operation | Where | Why |
|-----------|-------|-----|
| LangGraph prepare | `asyncio.to_thread` | Retrieval + embed does not block other requests |
| Geo lookup | Background task | Never delays first SSE token |
| OpenAI stream | Async iterator | Tokens flow as they arrive |

### 4.6 Measured prepare times (typical, warm)

| Query type | Prepare time |
|------------|--------------|
| "hello" | ~7 ms |
| NCGTC website question | ~400–600 ms |
| CSV row count (overview path) | ~100–300 ms |
| Full doc explain with leading chunks | ~300–800 ms |

*Streaming time adds OpenAI generation on top (usually 1–4 seconds depending on answer length).*

### 4.7 Context size limits

- `RETRIEVE_TOP_K=4` (up to 6 for summarize asks).
- `max_chars_per_chunk=1100` in prompt formatting.
- `MAX_HISTORY_TURNS=4` in conversation buffer.
- `max_tokens=700` on OpenAI completion.

---

## 5. Knowledge ingestion (Module 1)

### What `python ingest.py` does

**Where crawling happens:** `ingestion/crawler.py` — uses **Playwright** (headless Chromium) because ncgtc.in is an Angular SPA; plain HTTP requests cannot see the rendered page content.

```text
1. CRAWL (Playwright)
   ncgtc.in is Angular-rendered → needs headless Chromium, not plain HTTP.
   Discovers HTML pages + linked PDF/DOCX/DOC URLs.
   Output: data/scraped_pages.json

2. DOWNLOAD LINKED DOCS
   PDFs/DOCX from discovered links → data/downloaded_docs/
   Index: data/downloaded_docs_index.json

3. EXTRACT + CLEAN
   HTML → text (ingestion/cleaner.py)
   PDF → PyMuPDF (documents/extractors/pdf_ext.py)
   DOCX → python-docx (documents/extractors/docx_ext.py)
   Flags near-empty extractions for manual review.

4. CHUNK
   800 chars, 120 overlap (config.py CHUNK_SIZE / CHUNK_OVERLAP)
   Preserves tables as "TABLE:" blocks where possible.

5. EMBED + STORE (blue-green)
   OpenAI text-embedding-3-small
   → Chroma collection ncgtc_knowledge_base
   → AND/OR SQLite mirror data/knowledge_vectors.db
```

### CLI commands

```powershell
python ingest.py --recrawl      # Force full re-scrape + embed
python ingest.py                # Incremental: only changed pages
python ingest.py --embed-only   # Skip crawl; embed from cached JSON
python ingest.py --scrape-only  # Crawl only; no embedding
```

### Curated pages (without full re-crawl)

For high-priority facts (financial overview, annual report analysis) that are not on the website yet:

```powershell
python scripts/ingest_curated_kb.py data/curated/ncgtc_revenue_financial_overview.txt `
  --title "NCGTC Revenue and Financial Overview" `
  --url "https://www.ncgtc.in/en/curated/revenue-financial-overview"

python scripts/ingest_curated_kb.py data/curated/ncgtc_annual_report_fy_2024_25_complete_analysis.txt `
  --title "NCGTC Annual Report FY 2024-25 Analysis" `
  --url "https://www.ncgtc.in/en/curated/annual-report-fy-2024-25"
```

This script: reads the `.txt` → chunks → embeds → writes to `knowledge_vectors.db` via `upsert_source()` (replaces only that URL's chunks, not the whole KB).

### Key ingestion files

| File | Purpose |
|------|---------|
| `ingest.py` | CLI entrypoint |
| `ingestion/crawler.py` | Playwright site crawl, link discovery |
| `ingestion/cleaner.py` | HTML boilerplate removal |
| `ingestion/chunker.py` | Split pages/docs into RAG chunks |
| `ingestion/embedder.py` | Batch OpenAI embeddings → Chroma |
| `ingestion/sqlite_kb.py` | SQLite vector mirror + in-memory search |
| `ingestion/doc_extract.py` | Bridge crawl cache → text extraction units |
| `ingestion/doc_store.py` | Downloaded linked document registry |
| `ingestion/store.py` | `scraped_pages.json` read/write cache |
| `scripts/ingest_curated_kb.py` | Add/update one curated text page into KB |

---

## 6. Document uploads — PDF, CSV, and more (Module 4)

### Supported formats

| Extension | Processing path | Storage |
|-----------|-----------------|---------|
| `.pdf` | PyMuPDF text extract → chunk → embed | Vectors + original file |
| `.docx` | python-docx extract → chunk → embed | Vectors + original file |
| `.pptx` | python-pptx extract → chunk → embed | Vectors + original file |
| `.txt` | Direct read → chunk → embed | Vectors + original file |
| `.csv` | pandas read → overview + row samples → embed | Vectors + parquet + original file |

Max file size: **25 MB** (`MAX_UPLOAD_BYTES`). Oversized files are rejected with HTTP 413 before processing.

### Upload scopes

| Scope | Set by | Lifetime | Searchable by |
|-------|--------|----------|---------------|
| `global` | Admin panel upload | Permanent (until admin deletes) | All users |
| `session` | Chat paperclip attach | TTL after inactivity (default 24h) | That session only |

### Processing pipeline (`documents/processor.py`)

```text
POST upload (multipart file)
        │
        ▼
save_upload_to_disk()  — stream with size cap, sanitize filename
        │
        ▼
create_document() in SQLite registry (status=queued)
        │
        ▼
Background: process_document()
        │
        ├─ CSV path:
        │    read_csv_file() — tries utf-8, cp1252, latin-1, etc.
        │    → save parquet (data/csv_store/{doc_id}.parquet)
        │    → build overview chunk (row count, columns, 8-row sample)
        │    → embed up to 120 evenly-sampled row chunks
        │
        └─ Other formats:
             extract_text() → RecursiveCharacterTextSplitter (800/120)
             → embed_documents()
        │
        ▼
status=embedded (or failed with error_message)
```

### Upload UI flow — "processing" → "ready" (widget)

When a user attaches a file in the chat paperclip:

```text
1. POST /chat/documents/upload
   → Server saves file to uploads/{doc_id}/, creates registry row (status=queued)
   → Returns { doc_id, filename, status: "queued" } immediately

2. Widget shows: "Attached: invoice.pdf — processing…"
   → Background task process_document() runs (extract → chunk → embed)

3. Widget polls GET /chat/documents/{doc_id}/status every ~2 seconds

4. When status=embedded:
   → Widget shows: "Attached: invoice.pdf — ready. Ask a question about it."
   → Vectors are now searchable in uploaded_vectors.db for this session

5. If status=failed:
   → Widget shows error_message from registry (e.g. empty PDF, bad encoding)
```

**Where each piece is stored:**

| What | Location |
|------|----------|
| Original file | `uploads/{doc_id}/{filename}` |
| Document metadata + status | SQLite registry (`documents/registry.py`) |
| Text chunks + embeddings | `data/uploaded_vectors.db` (or Chroma) |
| CSV parquet (structured data) | `data/csv_store/{doc_id}.parquet` |

Admin global uploads follow the same pipeline but with `scope=global` — searchable by all users, no TTL.

### CSV handling in detail (`documents/csv_structured.py`)

**Problem:** Excel-exported CSVs often use Windows-1252 encoding (byte `0x84` breaks utf-8).

**Solution:** Try encodings in order: `utf-8-sig`, `utf-8`, `cp1252`, `latin-1`, …

**RAG strategy for CSV:**
1. **Overview chunk** — always created: `"This file has 5000 rows and 12 columns…"` + sample.
2. **Row chunks** — up to 120 evenly-spaced rows embedded for semantic search.
3. **Runtime overview injection** — for "how many rows", the retriever reads parquet directly without scanning thousands of row vectors.

**At answer time:** If structured CSV chunks are in context, the model can cite exact row/column counts from the overview.

### PDF / DOCX extraction

| Format | Library | File |
|--------|---------|------|
| PDF | PyMuPDF (fitz) | `documents/extractors/pdf_ext.py` |
| DOCX | python-docx | `documents/extractors/docx_ext.py` |
| PPTX | python-pptx | `documents/extractors/pptx_ext.py` (if present) |

Linked PDFs from the website crawl use the same extractors via `ingestion/doc_extract.py`.

### Vector storage for uploads (`documents/vectorstore.py`)

1. Try Chroma subprocess write (`documents/_chroma_worker.py`).
2. On failure (common on Windows Py3.14): write to `data/uploaded_vectors.db`.
3. Keep in-memory numpy index for fast search.
4. Metadata on every chunk: `doc_id`, `filename`, `scope`, `session_id`, `uploaded_at`, `chunk_kind`.

### Purge and TTL

| Action | What gets deleted |
|--------|-------------------|
| Admin DELETE document | File on disk + all vectors + parquet + DB row (hard purge) |
| Session TTL cleanup (hourly) | Session-scoped uploads inactive > 24h |
| Chat "trash" icon | **Only removes from browser list** — server history is never deleted |

---

## 7. Sessions and memory

### Session ID

- Generated client-side as a UUID in the widget.
- Sent with every chat message and upload.
- Acts as the key for history, uploads, and admin review.

### Two layers of memory

| Layer | Storage | Purpose | Deleted? |
|-------|---------|---------|----------|
| **SQLite** | `data/chat_history.db` | Permanent audit log: sessions + all messages | **Never** (by design) |
| **In-memory buffer** | `backend/memory.py` | Last N turns for OpenAI context | Cleared on server restart |

### Session row fields (`backend/db.py`)

| Field | Visible to user | Visible to admin | Notes |
|-------|-----------------|------------------|-------|
| `session_id` | Yes (implicit) | Yes | UUID |
| `display_name` | Yes (sidebar) | Yes | Optional "Your name" |
| `ip_address` | **No** | Yes | From `X-Forwarded-For` or direct |
| `location` | **No** | Yes | City/region via ip-api.com (background) |
| `user_agent` | **No** | Yes | Browser string |
| `user_id` | No | Yes | `null` for guests (auth stub) |
| `created_at` | No | Yes | Session start time |

### Geo lookup (`backend/geo.py`)

- Runs **in background** after session create — never blocks chat.
- Private IPs (localhost, 192.168.x) → resolve server's public egress IP instead.
- Provider: ip-api.com (HTTP, configurable timeout 3s).
- Failures → `"unknown"` or `"local/unknown"`.

### Public vs admin session APIs

| Endpoint | Returns | Auth |
|----------|---------|------|
| `GET /chat/sessions/{id}` | Messages only | None (UUID is capability token) |
| `GET /admin/sessions` | All sessions + IP/location | Admin bearer token |
| `GET /admin/sessions/{id}` | Full thread + metadata | Admin bearer token |

---

## 8. Backend API (Module 3)

### Chat

| Method | Path | Purpose |
|--------|------|---------|
| `POST` | `/chat/stream` | SSE streaming chat |
| `POST` | `/chat/profile` | Save display name |
| `GET` | `/chat/sessions/{id}` | Rehydrate messages (public) |
| `GET` | `/health` | Liveness check |

### Public document attach

| Method | Path | Purpose |
|--------|------|---------|
| `POST` | `/chat/documents/upload` | Inline attach (session scope) |
| `GET` | `/chat/documents/{id}/status` | Poll processing status |

Rate limit: `5/minute` per IP (stricter than admin).

### Admin documents

| Method | Path | Purpose |
|--------|------|---------|
| `POST` | `/admin/documents/upload` | Global knowledge upload |
| `GET` | `/admin/documents` | List all documents |
| `GET` | `/admin/documents/{id}/status` | Processing status |
| `GET` | `/admin/documents/{id}/preview` | First ~500 chars extracted text |
| `DELETE` | `/admin/documents/{id}` | Hard purge |

### Admin auth + sessions

| Method | Path | Purpose |
|--------|------|---------|
| `POST` | `/admin/login` | Returns bearer token (12h TTL) |
| `GET` | `/admin/sessions` | Session table |
| `GET` | `/admin/sessions/{id}` | Full message thread |

### Rate limits (defaults)

| Endpoint | Limit |
|----------|-------|
| `/chat/stream` | 20/minute per IP |
| `/admin/documents/upload` | 10/minute per IP |
| `/chat/documents/upload` | 5/minute per IP |

OPTIONS preflight requests are **never** rate-limited (prevents CORS 400 errors).

---

## 9. Frontend apps

### Public chat (`widget/` — port 5174)

Single-page React + Vite app (ChatGPT-style layout):

| Component | Role |
|-----------|------|
| `ChatApp` | Root layout: sidebar + main panel, owns session state |
| `Sidebar` | New chat, history list, display name, delete-from-list |
| `ChatHeader` | Session title / branding |
| `MessageList` / `MessageBubble` | Render streamed messages + source pills |
| `ChatInput` | Send button + paperclip attach |
| `StarterPrompts` | Suggested first questions |

**Upload status in UI:** After attach, `ChatApp.tsx` polls `/chat/documents/{id}/status` until `embedded` or `failed`, updating the message bubble from "processing…" to "ready".

**API base URL:** `widget/src/api/baseUrl.ts`
- Empty `VITE_API_BASE_URL` → same-origin (Vite proxies `/chat` → backend).
- Required for VS Code port forwarding (forward only port 5174).

### Admin panel (`admin/` — port 5173)

Internal staff tool:

| Page | Role |
|------|------|
| `Login` | Username + password → bearer token in sessionStorage |
| `Sessions` | Table: name, IP, location, message count, last active |
| `SessionDetail` | Full conversation transcript |
| `Documents` | Upload/list/delete global knowledge files |

**API client:** `admin/src/api.ts` + `admin/src/baseUrl.ts`

### Shared design

- `shared/tokens.css` — NCGTC brand colors (blue/orange), glass UI tokens.
- Manrope font via `@fontsource/manrope`.

### Port forwarding / sharing

```powershell
.\scripts\start_share.ps1
```

Then in VS Code: forward port **5174** as Public → share the HTTPS tunnel URL.
The Vite proxy routes `/chat`, `/health` to the local API — no need to forward port 8000 separately.

---

## 10. Project structure — what each part means

```text
NCGTC-Chatbot/
├── .env                    # Secrets + config (NEVER commit)
├── .env.example            # Template for all env keys
├── config.py               # Single source of truth for all settings
├── requirements.txt        # Python dependencies
├── ingest.py               # Module 1 CLI: crawl + embed website
│
├── backend/                # Module 3 — FastAPI server
│   ├── main.py             # App entry, /chat/stream, lifespan, CORS
│   ├── chat.py             # SSE adapter + OpenAI streaming
│   ├── chat_routes.py      # /chat/profile, /chat/sessions/{id}
│   ├── db.py               # SQLite sessions + messages (permanent)
│   ├── memory.py           # In-process last-N-turn buffer
│   ├── geo.py              # IP → city/region lookup
│   ├── auth.py             # End-user token stub (future SSO)
│   ├── admin_auth.py       # Admin bcrypt login + HMAC tokens
│   ├── admin_routes.py     # Admin sessions + doc preview API
│   ├── public_documents_routes.py  # Chat inline upload API
│   ├── rate_limit.py       # SlowAPI per-IP limits
│   └── schemas.py          # Pydantic request/response models
│
├── rag/                    # Module 2 — retrieval + prompts + graph
│   ├── graph.py            # LangGraph state machine
│   ├── retriever.py        # Multi-source search + grounding gate + doc focus
│   ├── recency.py          # Current vs historical fact ranking (CEO, leadership)
│   ├── intent.py           # Rule-based intent classification (greetings, Hinglish)
│   ├── prompts.py          # Grounded vs ungrounded system prompts
│   ├── message_builder.py  # Assemble OpenAI messages; filter history per upload
│   └── types.py            # RetrievedChunk, Intent types
│
├── ingestion/              # Module 1 — website crawl + embed
│   ├── crawler.py          # Playwright crawl ncgtc.in
│   ├── cleaner.py          # HTML text extraction
│   ├── chunker.py          # Split into RAG chunks
│   ├── embedder.py         # OpenAI batch embed → Chroma
│   ├── sqlite_kb.py        # SQLite KB mirror + numpy ANN search
│   ├── doc_extract.py      # Linked PDF/DOCX text extraction
│   └── store.py            # scraped_pages.json cache
│
├── documents/              # Module 4 — upload pipeline
│   ├── processor.py        # Background extract → chunk → embed
│   ├── vectorstore.py      # Upload vectors + in-memory ANN
│   ├── csv_structured.py   # CSV encoding, parquet, overview chunks
│   ├── registry.py         # Document status SQLite table
│   ├── routes.py           # Admin upload HTTP routes
│   ├── upload_shared.py    # Filename sanitize, size-capped save
│   ├── cleanup.py          # Hourly session upload TTL purge
│   ├── extractors/         # pdf_ext, docx_ext, pptx_ext
│   └── _chroma_worker.py   # Isolated Chroma write subprocess
│
├── admin/                  # Module 5 — staff React app (:5173)
├── widget/                 # Module 6 — public React chat (:5174)
├── portal/                 # Module 7 — dummy ncgtc.in site + floating AI Assistant (:5175)
├── shared/tokens.css       # Shared design tokens
│
├── data/                   # Runtime data (gitignored)
│   ├── chat_history.db     # Sessions + messages
│   ├── knowledge_vectors.db  # Website KB SQLite vectors
│   ├── uploaded_vectors.db   # Upload SQLite vectors
│   ├── chroma/             # Chroma persistence (optional)
│   ├── csv_store/          # CSV parquet files
│   ├── scraped_pages.json  # Crawl cache
│   ├── curated/            # Manual high-priority text (financial overview, AR analysis)
│   └── downloaded_docs/    # Linked PDFs from crawl
│
├── uploads/                # Raw uploaded files (by doc_id/)
└── scripts/
    ├── start_share.ps1     # Start API + widget for tunnel sharing
    ├── ingest_curated_kb.py # Add one curated .txt page to knowledge_vectors.db
    ├── calibrate_threshold.py  # Tune RETRIEVE_SCORE_THRESHOLD
    └── inspect_collection.py   # Debug vector store contents
```

---

## 11. Security and privacy

### Secrets and data at rest

| Item | Protection |
|------|------------|
| `.env` | Gitignored — OpenAI key, admin password hash, session secret |
| `data/*.db` | Gitignored — chat history, vectors |
| `uploads/` | Gitignored — raw uploaded files |
| `data/chroma/` | Gitignored — vector store |

Back up `data/` and `uploads/` separately for disaster recovery.

### Admin authentication (MVP)

- Single username + bcrypt password hash in `.env`.
- Login returns HMAC-signed bearer token (12-hour TTL).
- **Not production IAM** — replace with NCGTC SSO/RBAC before exposing admin outside a private network.

### End-user authentication

- `backend/auth.py` → `verify_token()` is a **stub** (always guest).
- Hook point ready for future NCGTC IdP integration.
- Sessions work without login via client-generated UUID.

### Privacy boundaries

| Data | Public widget | Admin panel |
|------|---------------|-------------|
| Chat messages | Own session only | All sessions |
| IP address | Hidden | Visible |
| Location | Hidden | Visible |
| User agent | Hidden | Visible |
| Display name | User sets it | Visible |
| Uploaded files (session) | Own session | Via session review |

**Principle:** The public app never receives IP/location in API responses. Geo is collected server-side for staff moderation/analytics only.

### Rate limiting

Per-IP limits on chat and uploads prevent abuse. Configurable in `.env`.

### Upload safety

- Filename sanitization (`upload_shared.safe_filename`).
- Hard 25 MB cap — rejected before disk write completes.
- Allowed extensions whitelist only.
- Session uploads auto-purged after 24h inactivity.

### CORS

- Explicit origin list in `CORS_ORIGINS`.
- Regex allows localhost + VS Code Dev Tunnels / GitHub Codespaces when `ALLOW_TUNNEL_CORS=1`.
- Credentials enabled for future cookie auth.

### Document deletion

`DELETE /admin/documents/{id}` and session TTL cleanup perform **hard purge**:
- Original file on disk
- All vector embeddings
- CSV parquet
- Registry database row

There is no soft-delete or "recover from trash."

### Production checklist

- [ ] HTTPS everywhere (widget ↔ API ↔ OpenAI)
- [ ] Replace admin MVP login with SSO
- [ ] Implement `verify_token()` for end-user auth if needed
- [ ] Review ip-api.com terms for production traffic
- [ ] Set strong `ADMIN_SESSION_SECRET`
- [ ] Restrict admin panel to VPN / internal network
- [ ] Monitor rate limits and OpenAI usage/costs

---

## 12. Setup and daily run

### Prerequisites

- Python 3.11+ (3.14 works; Chroma may use SQLite fallback on Windows)
- Node.js 20+
- OpenAI API key

### One-time setup

```powershell
cd c:\path\to\NCGTC-Chatbot

# Python
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m playwright install chromium

# Config
copy .env.example .env
# Edit .env: OPENAI_API_KEY, ADMIN_PASSWORD_HASH, ADMIN_SESSION_SECRET

# Generate admin password hash
python -c "import bcrypt; print(bcrypt.hashpw(b'YOUR-PASSWORD', bcrypt.gensalt()).decode())"

# Frontend
copy admin\.env.example admin\.env
copy widget\.env.example widget\.env
copy portal\.env.example portal\.env
npm install --prefix admin
npm install --prefix widget
npm install --prefix portal

# Build knowledge base (first time)
python ingest.py --recrawl
```

### Daily run — three terminals

**Terminal A — API**
```powershell
.\.venv\Scripts\Activate.ps1
python -m backend.main
# → http://localhost:8000/health
```

**Terminal B — Public chat**
```powershell
npm run dev --prefix widget
# → http://localhost:5174
```

**Terminal D — Website + floating AI Assistant (new)**
```powershell
npm install --prefix portal
npm run dev --prefix portal
# → http://localhost:5175
```

Dummy NCGTC website with bottom-right **NCGTC AI Assistant** chatbot (asks name first, then quick-link buttons). Sessions appear in the admin panel with name, IP and location. Restart the API after adding port 5175 to `CORS_ORIGINS`.

### First-run smoke test

1. Widget: ask *"What is a credit guarantee scheme?"* → grounded answer with sources.
2. Widget: attach a CSV → ask *"how many rows?"* → correct count from overview.
3. Widget: type *"hello"* → short greeting, no scheme facts.
4. Admin: confirm session appears with IP, location, display name.

---

## 13. Configuration reference

All settings live in `config.py` (reads root `.env`).

### RAG

| Variable | Default | Meaning |
|----------|---------|---------|
| `OPENAI_CHAT_MODEL` | `gpt-4o-mini` | Chat completion model |
| `OPENAI_EMBEDDING_MODEL` | `text-embedding-3-small` | Embedding model |
| `RETRIEVE_TOP_K` | `4` | Max chunks in context |
| `RETRIEVE_SCORE_THRESHOLD` | `0.39` | Website grounding cutoff |
| `UPLOAD_RETRIEVE_SCORE_THRESHOLD` | `0.12` | Upload grounding cutoff |
| `MAX_HISTORY_TURNS` | `4` | Conversation buffer size |
| `GROUNDING_SCORE_MARGIN` | `0.08` | Keep chunks within this of best score |

### Backend

| Variable | Default | Meaning |
|----------|---------|---------|
| `HOST` / `PORT` | `0.0.0.0` / `8000` | API bind address |
| `RATE_LIMIT_CHAT` | `20/minute` | Chat rate limit |
| `CHAT_DB_PATH` | `data/chat_history.db` | Session/message DB |
| `SESSION_UPLOAD_TTL_HOURS` | `24` | Auto-delete inactive session uploads |
| `GEO_LOOKUP_TIMEOUT_SEC` | `3` | Geo API timeout |
| `ALLOW_TUNNEL_CORS` | `1` | Allow Dev Tunnel origins |

### Uploads

| Variable | Default | Meaning |
|----------|---------|---------|
| `MAX_UPLOAD_BYTES` | `26214400` (25 MB) | Max file size |
| `RATE_LIMIT_UPLOAD` | `10/minute` | Admin upload limit |
| `RATE_LIMIT_PUBLIC_UPLOAD` | `5/minute` | Chat attach limit |

### Admin

| Variable | Default | Meaning |
|----------|---------|---------|
| `ADMIN_USERNAME` | `admin` | Login username |
| `ADMIN_PASSWORD_HASH` | *(required)* | bcrypt hash |
| `ADMIN_SESSION_SECRET` | *(required)* | HMAC token signing key |
| `ADMIN_TOKEN_TTL_HOURS` | `12` | Token expiry |

### Frontend

| Variable | Default | Meaning |
|----------|---------|---------|
| `VITE_API_BASE_URL` | `http://localhost:8000` | API URL; empty = same-origin proxy |

---

## 14. Troubleshooting

| Symptom | Likely cause | Fix |
|---------|--------------|-----|
| Widget shows Vite import error | Missing `baseUrl.ts` | Ensure `admin/src/baseUrl.ts` exists next to `api.ts` |
| Widget cannot stream | Backend down or CORS | Check `:8000/health`; add origin to `CORS_ORIGINS` |
| CORS 400 on OPTIONS | Rate limit on preflight | Already fixed — restart backend if old version |
| "Not in published material" for valid NCGTC Q | Empty knowledge base | Run `python ingest.py --recrawl` |
| Upload stuck on processing | OpenAI key / extract failure | Check backend logs; `GET .../status` for `error_message` |
| CSV upload fails encoding | Windows Excel export | Fixed — uses cp1252/latin-1 fallback |
| "Explain file" returns nothing | Old vectors / no leading chunks | Re-upload file; ensure status=embedded |
| Admin login fails | Wrong hash | Regenerate bcrypt hash; match `ADMIN_USERNAME` |
| Chroma segfault on Windows | Py3.14 native bindings | Automatic SQLite fallback — check `uploaded_vectors.db` |
| Location shows local/unknown | Private IP | Expected locally; egress fallback should resolve city |
| Slow first message | Cold start | Normal once; warm-up runs at startup |
| Port forwarding 404 | Wrong port forwarded | Forward **5174** (widget), not 8000 |
| Wrong CEO / old leadership answer | Stale chunk ranked higher | Recency + role boost in `rag/recency.py`; re-ingest org pages |
| "coo?" after CEO answer gives wrong role | Follow-up not expanded | `normalize_user_query()` in `rag/retriever.py` |
| New upload but answer about old file | History bleed | `message_builder._normalize_history()` + focus doc in retriever |
| Revenue confused with corpus | Missing distinction | Ingest curated financial files via `ingest_curated_kb.py` |

---

## 15. How vectors work in this project

This section explains the vector/RAG mechanics in plain language — no external vector DB like Pinecone or FAISS is required.

### What is a "vector" here?

1. **Text** (a website page, PDF chunk, or CSV row) is sent to OpenAI `text-embedding-3-small`.
2. OpenAI returns a **list of ~1536 numbers** — a mathematical fingerprint of meaning.
3. That list is stored in SQLite (`knowledge_vectors.db` or `uploaded_vectors.db`) as JSON.
4. At query time, the user's question is embedded the same way → one query vector.

### How search works

```text
Query: "who is CEO of NCGTC"
        │
        ▼
embed_query()  →  [0.02, -0.11, 0.34, …]   (1536 dims)
        │
        ▼
Compare to every stored chunk vector using cosine similarity
(score 0.0 = unrelated, 1.0 = identical meaning)
        │
        ▼
Top-K chunks + recency/role re-ranking  →  CONTEXT block in prompt
        │
        ▼
gpt-4o-mini reads CONTEXT + question  →  grounded answer
```

### Where the math runs

| Store | DB file | Search engine | When loaded |
|-------|---------|---------------|-------------|
| Website KB | `data/knowledge_vectors.db` | `ingestion/sqlite_kb.py` — numpy matrix in RAM | Server startup (`warm_up_retriever`) |
| Uploads | `data/uploaded_vectors.db` | `documents/vectorstore.py` — numpy matrix in RAM | Server startup |
| Optional | `data/chroma/` | Chroma ANN | Used if native bindings work |

**Why SQLite + numpy instead of only Chroma?** On Windows with Python 3.14, Chroma's native write path can segfault. SQLite mirrors keep the same metadata contract and use in-memory cosine similarity — functionally equivalent for this scale (~thousands of chunks).

### Chunking settings

| Setting | Value | File |
|---------|-------|------|
| Chunk size | 800 characters | `config.py` → `CHUNK_SIZE` |
| Overlap | 120 characters | `config.py` → `CHUNK_OVERLAP` |
| Splitter | `RecursiveCharacterTextSplitter` | `documents/processor.py`, `ingestion/chunker.py` |

### Two separate vector databases — why?

| DB | Contents | Scope |
|----|----------|-------|
| `knowledge_vectors.db` | Website crawl + curated pages | All users, permanent |
| `uploaded_vectors.db` | Admin global + session chat uploads | Global or per-session |

They are never mixed in storage — `rag/retriever.py` searches both and merges results at ranking time.

---

## 16. Curated knowledge (manual high-priority facts)

Sometimes facts are clearer in a curated summary than scattered across PDFs on the site. Example files in `data/curated/`:

| File | Purpose |
|------|---------|
| `ncgtc_revenue_financial_overview.txt` | Revenue vs corpus vs guarantees — key misconceptions |
| `ncgtc_annual_report_fy_2024_25_complete_analysis.txt` | Full FY24-25 annual report breakdown |

### Why curated content matters for this chatbot

The annual report and website contain **conflicting dates and roles** (old AGM notices vs current Board page). Curated files let us encode the **correct, audited FY24-25 numbers** with explicit warnings:

- Revenue from operations = **₹29.20 crore** (not ₹33 crore — that is total income)
- Committed guarantee corpus = **₹94,222.50 crore** (not NCGTC revenue)
- Cumulative guarantees ≈ **₹9.02 lakh crore** (economic impact, not balance sheet)

### How to add or update curated content

1. Write or edit a `.txt` file in `data/curated/`.
2. Run `scripts/ingest_curated_kb.py` with `--title` and `--url`.
3. Restart the API (or rely on warm-up reload) — new chunks are searchable immediately.

`upsert_source()` in `ingestion/sqlite_kb.py` deletes old chunks for that URL and inserts fresh ones — safe to re-run after edits.

---

## 17. Reliability features we built

Summary of fixes that make answers trustworthy in real conversations.

### 17.1 Current vs historical leadership

| User asks | System behavior |
|-----------|-----------------|
| "who is CEO" / "new CEO" / "coo?" | Prefer newest dated Board/Management sources |
| "who was CEO in 2018" | Prefer sources from that era |
| Typo: "cheif excuiteve offcicer" | Normalized before search |

### 17.2 Conversational & multilingual (no false "not found")

| User asks | Intent | Response style |
|-----------|--------|----------------|
| "hello" / "namaste" / "kese ho" | `conversational` | Warm greeting, no scheme facts |
| "are u ai?" / "tum ko hindi aati hai" | `conversational` | Honest bot identity, language ability |
| "are u pm modi" | `conversational` | Polite clarification |

Handled in `rag/intent.py` (regex rules) + `UNGROUNDED_SYSTEM_PROMPT` in `rag/prompts.py`.

### 17.3 Multi-document sessions

| Scenario | Fix |
|----------|-----|
| Upload invoice, then upload resume, ask "summarize" | Focus = latest upload |
| "previous document" / named filename | Focus = that specific doc |
| Assistant still mentions old file | History filtered in `message_builder.py` |

### 17.4 Financial fact accuracy

Curated KB + prompt rules prevent mixing:

- NCGTC corporate income (~₹33 crore total income)
- Trust corpus (~₹94,000 crore committed)
- Cumulative guarantee value (~₹9 lakh crore loans covered)

### 17.5 Grounding gate (fail closed)

If no chunk clears the relevance threshold, the bot says *"not in published material"* — it does **not** invent scheme details from GPT's general knowledge.

---

## 18. Complete file-by-file reference

Quick lookup: **what does this file do?**

### Root

| File | One-line purpose |
|------|------------------|
| `config.py` | All env settings — models, paths, thresholds, rate limits |
| `ingest.py` | CLI to crawl ncgtc.in and build website knowledge base |
| `requirements.txt` | Python dependencies |
| `.env` | Secrets (OpenAI key, admin hash) — never commit |

### `backend/` — API server

| File | One-line purpose |
|------|------------------|
| `main.py` | FastAPI app, routes, lifespan warm-up, CORS, background cleanup |
| `chat.py` | SSE streaming adapter — calls LangGraph, yields token events |
| `chat_routes.py` | Public session rehydration, display name save |
| `db.py` | Permanent SQLite for sessions + messages |
| `memory.py` | In-process last-N-turn buffer for OpenAI context |
| `geo.py` | Background IP → city lookup for admin |
| `auth.py` | End-user auth stub (future SSO hook) |
| `admin_auth.py` | bcrypt login + HMAC bearer tokens |
| `admin_routes.py` | Admin session list + document preview |
| `public_documents_routes.py` | Chat paperclip upload + status poll |
| `rate_limit.py` | SlowAPI per-IP limits |
| `schemas.py` | Pydantic request/response models |

### `rag/` — brain of the chatbot

| File | One-line purpose |
|------|------------------|
| `graph.py` | LangGraph nodes: intent → retrieve → gate → generate |
| `retriever.py` | Search KB + uploads, typo fix, doc focus, grounding gate |
| `recency.py` | Date parsing, current/historical ranking, leadership filters |
| `intent.py` | Classify greeting / sensitive / grounded / no_match |
| `prompts.py` | System prompts + CONTEXT block formatter |
| `message_builder.py` | Build OpenAI messages; strip stale upload history |
| `types.py` | `RetrievedChunk`, `Intent` dataclasses |

### `ingestion/` — website knowledge pipeline

| File | One-line purpose |
|------|------------------|
| `crawler.py` | **Playwright** headless crawl of ncgtc.in (Angular site) |
| `cleaner.py` | Strip HTML nav/footer; extract readable text |
| `chunker.py` | Split pages into 800-char overlapping chunks |
| `embedder.py` | Batch embed chunks → Chroma collection |
| `sqlite_kb.py` | SQLite vector mirror + `embed_query()` + `upsert_source()` |
| `doc_extract.py` | Extract text from linked PDFs/DOCX found during crawl |
| `doc_store.py` | Track downloaded linked documents |
| `store.py` | Read/write `scraped_pages.json` crawl cache |

### `documents/` — upload pipeline

| File | One-line purpose |
|------|------------------|
| `processor.py` | Background: extract → chunk → embed uploaded files |
| `vectorstore.py` | Upload vectors in `uploaded_vectors.db` + numpy search |
| `csv_structured.py` | CSV encoding fallback, parquet save, overview chunks |
| `registry.py` | Document status table (queued/processing/embedded/failed) |
| `routes.py` | Admin upload HTTP endpoints |
| `upload_shared.py` | Sanitize filename, size-capped disk save |
| `cleanup.py` | Hourly purge of expired session uploads |
| `extractors/pdf_ext.py` | PyMuPDF PDF text extraction |
| `extractors/docx_ext.py` | python-docx extraction |
| `_chroma_worker.py` | Isolated subprocess for Chroma writes |

### `widget/` — public chat UI (port 5174)

| File | One-line purpose |
|------|------------------|
| `src/components/ChatApp.tsx` | Main layout, upload polling, session state |
| `src/components/ChatInput.tsx` | Message input + paperclip attach |
| `src/components/MessageList.tsx` | Render chat thread |
| `src/components/MessageBubble.tsx` | Single message + source pills |
| `src/components/Sidebar.tsx` | Chat history list |
| `src/api/chatStream.ts` | SSE client, upload API, status polling |
| `src/api/baseUrl.ts` | API base URL (proxy vs direct) |

### `admin/` — staff panel (port 5173)

| File | One-line purpose |
|------|------------------|
| `src/pages/Login.tsx` | Admin login form |
| `src/pages/Sessions.tsx` | Session table with IP/location |
| `src/pages/SessionDetail.tsx` | Full conversation view |
| `src/pages/Documents.tsx` | Global knowledge upload management |
| `src/api.ts` | Admin API client |

### `scripts/` — utilities

| File | One-line purpose |
|------|------------------|
| `ingest_curated_kb.py` | Add one curated text file to knowledge base |
| `start_share.ps1` | Start API + widget for VS Code port forwarding |
| `calibrate_threshold.py` | Tune grounding score threshold on sample Q&A |
| `inspect_collection.py` | Debug: list chunks in vector stores |

### `data/` — runtime (gitignored)

| Path | One-line purpose |
|------|------------------|
| `chat_history.db` | All sessions and messages (permanent audit) |
| `knowledge_vectors.db` | Website + curated chunk embeddings |
| `uploaded_vectors.db` | Upload chunk embeddings |
| `csv_store/*.parquet` | Structured CSV data for row-count queries |
| `scraped_pages.json` | Crawl cache before embedding |
| `curated/*.txt` | Source files for manual high-priority facts |
| `downloaded_docs/` | PDFs/DOCX pulled from website links |

### `uploads/` — raw files (gitignored)

Each upload saved as `uploads/{doc_id}/{original_filename}` until admin delete or session TTL purge.

---

## License / ownership

Internal NCGTC chatbot MVP. Do not commit secrets, production credentials, or user chat exports to public repositories.
