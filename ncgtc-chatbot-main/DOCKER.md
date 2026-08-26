# NCGTC chatbot — Docker deploy

One container. **Widget UI only.** Staff admin is **inside the widget** at `/staff`.

Do **not** deploy standalone `admin/` (port 5173).  
Do **not** set `base: "/staff/"` in Vite.  
Do **not** set `VITE_API_BASE_URL` (leave empty).

## URLs

| Page | URL |
|------|-----|
| Chat | `http://SERVER:8000/` |
| Admin | `http://SERVER:8000/staff` |
| Health | `http://SERVER:8000/health` |

## Before `docker compose up`

1. Copy `.env` next to `docker-compose.yml`. Required: `OPENAI_API_KEY`, `ADMIN_PASSWORD_HASH`. Set `CORS_ORIGINS` to your public URL, e.g. `http://YOUR_EC2_IP:8000`.

2. Create folders and copy the knowledge DB from a working machine (or answers will be empty):

```bash
mkdir -p data uploads data/csv_store
```

Copy at least:

- `data/knowledge_vectors.db` — website Q&A + MLI lists  
- Optional for MLI PDF names: `data/downloaded_docs/` + `data/downloaded_docs_index.json`  
- Optional: existing `data/chat_history.db`, `data/uploaded_vectors.db`

`chat_history.db` and `uploaded_vectors.db` are created automatically if missing.

## Run

```bash
docker compose up --build -d
docker compose logs -f
```

## Data on disk (host `./data` and `./uploads`)

| Path | What |
|------|------|
| `data/knowledge_vectors.db` | Website knowledge (required for NCGTC answers) |
| `data/chat_history.db` | Sessions + messages + document registry |
| `data/uploaded_vectors.db` | Admin/chat upload embeddings |
| `data/csv_store/` | CSV parquet |
| `data/downloaded_docs/` | Official PDFs from crawl |
| `uploads/` | Original uploaded files |

## Rebuild UI after frontend changes

```bash
docker compose up --build -d
```

## Crawling (optional, not in the image)

Crawl on a machine with Playwright, then copy `data/knowledge_vectors.db` (and `downloaded_docs/`) onto the server. Do not run a full recrawl inside this image unless you add Playwright browsers yourself.
