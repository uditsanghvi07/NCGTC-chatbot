# NCGTC chatbot — one container
# Widget UI (chat) + staff admin at /staff + FastAPI on port 8000
#
# Do NOT build/deploy the standalone admin app (:5173).
# Do NOT set Vite base to /staff/.
# Do NOT set VITE_API_BASE_URL (must stay empty = same origin).

# ---- Stage 1: build widget (includes admin/src at /staff) ----
FROM node:20-alpine AS widget-build
WORKDIR /src

COPY widget/package.json widget/package-lock.json ./widget/
COPY widget ./widget
COPY admin/src ./admin/src
COPY shared ./shared

WORKDIR /src/widget
ENV VITE_API_BASE_URL=
RUN npm ci && npx vite build

# ---- Stage 2: API + built UI ----
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOST=0.0.0.0 \
    PORT=8000 \
    WIDGET_DIST=/app/widget/dist

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
        libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY backend ./backend
COPY rag ./rag
COPY documents ./documents
COPY ingestion ./ingestion
COPY config.py ingest.py ./
COPY data/curated ./seed/curated
COPY --from=widget-build /src/widget/dist ./widget/dist
COPY docker-entrypoint.sh /docker-entrypoint.sh
RUN sed -i 's/\r$//' /docker-entrypoint.sh && chmod +x /docker-entrypoint.sh \
    && mkdir -p /app/data /app/uploads /app/data/csv_store /app/data/curated

EXPOSE 8000

# Persist these on the host via docker compose volumes:
#   data/           chat_history.db, knowledge_vectors.db, uploaded_vectors.db, csv_store
#   uploads/        original uploaded files
VOLUME ["/app/data", "/app/uploads"]

ENTRYPOINT ["/docker-entrypoint.sh"]
