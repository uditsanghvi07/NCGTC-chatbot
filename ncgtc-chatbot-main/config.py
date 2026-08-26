"""Single shared configuration for all NCGTC chatbot modules (reads .env)."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env")

DATA_DIR = PROJECT_ROOT / "data"
SCRAPED_PAGES_PATH = DATA_DIR / "scraped_pages.json"
CHROMA_DIR = DATA_DIR / "chroma"

ROOT_URL = "https://www.ncgtc.in/"
ALLOWED_DOMAINS = {"ncgtc.in", "www.ncgtc.in"}
MAX_CRAWL_DEPTH = int(os.getenv("MAX_CRAWL_DEPTH", "4"))
COLLECTION_NAME = "ncgtc_knowledge_base"
COLLECTION_BUILDING = f"{COLLECTION_NAME}_building"
COLLECTION_OLD = f"{COLLECTION_NAME}_old"

# --- Module 1: linked-document discovery (PDF/DOCX/DOC found on crawled pages) ---
DOC_EXTENSIONS = (".pdf", ".docx", ".doc")
DOWNLOADED_DOCS_DIR = DATA_DIR / "downloaded_docs"
DOWNLOADED_DOCS_INDEX_PATH = DATA_DIR / "downloaded_docs_index.json"
# Below this many characters of extracted text, flag the unit for manual review
# instead of silently indexing near-empty content.
MIN_EXTRACTED_UNIT_CHARS = 100
SHORT_CONTENT_FLAG_CHARS = MIN_EXTRACTED_UNIT_CHARS
CHROMA_INGEST_STAGING_SUFFIX = "_building"
CHROMA_INGEST_OLD_SUFFIX = "_old"

CHUNK_SIZE = 800
CHUNK_OVERLAP = 120
EMBED_BATCH_SIZE = int(os.getenv("EMBED_BATCH_SIZE", "100"))
# Session-upload vectors are deleted after this many hours of session inactivity.
SESSION_UPLOAD_TTL_HOURS = float(os.getenv("SESSION_UPLOAD_TTL_HOURS", "24"))
# Small boost applied to session-scoped retrieval hits vs global.
SESSION_SCOPE_SCORE_BOOST = float(os.getenv("SESSION_SCOPE_SCORE_BOOST", "1.1"))
# Keep chunks within this absolute margin of the best score as citable sources.
GROUNDING_SCORE_MARGIN = float(os.getenv("GROUNDING_SCORE_MARGIN", "0.08"))

# Polite crawl defaults
REQUEST_TIMEOUT_MS = 45_000
NAV_WAIT_MS = 2_500
USER_AGENT = (
    "NCGTC-RAG-IngestBot/1.0 (+local research crawler; respects robots.txt)"
)

# Boilerplate / low-value page signals
MIN_CONTENT_CHARS = 120
SKIP_PATH_PREFIXES = (
    "/admin/",
    "/uat/",
    "/login/",
)
# Linked documents are discovered + downloaded separately (DOC_EXTENSIONS).
# They are NOT queued as HTML pages, but they must not be silently ignored.
SKIP_EXTENSIONS = (
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
    ".svg",
    ".zip",
    ".rar",
    ".xls",
    ".xlsx",
    ".ppt",
    ".pptx",
    ".mp4",
    ".mp3",
    ".css",
    ".js",
    ".ico",
    ".xml",
    ".json",
)

# --- Module 2: RAG ---
EMBEDDING_PROVIDER = os.getenv("EMBEDDING_PROVIDER", "openai").strip().lower()
EMBEDDING_MODEL = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small").strip()
CHAT_MODEL = os.getenv("OPENAI_CHAT_MODEL", "gpt-4o-mini").strip()
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()

RETRIEVE_TOP_K = int(os.getenv("RETRIEVE_TOP_K", "4"))
MAX_HISTORY_TURNS = int(os.getenv("MAX_HISTORY_TURNS", "4"))
# LangChain Chroma relevance score: higher is better (0–1). Drop weaker hits.
# Calibrated 2026-08-10: answerable best scores 0.49–0.74, off-topic 0.15–0.29,
# gap≈0.20 → midpoint threshold 0.39 (see data/threshold_calibration_report.json).
RETRIEVE_SCORE_THRESHOLD = float(os.getenv("RETRIEVE_SCORE_THRESHOLD", "0.39"))
# Uploaded/attached documents get a more lenient cutoff than the open website
# search: the user explicitly attached this file, so any real match is worth
# surfacing, and cosine similarity for short/vague questions against a specific
# document chunk naturally scores lower than a well-matched website page.
UPLOAD_RETRIEVE_SCORE_THRESHOLD = float(os.getenv("UPLOAD_RETRIEVE_SCORE_THRESHOLD", "0.12"))

OFFICIAL_CONTACT_URL = "https://www.ncgtc.in/en/contact-us"
OFFICIAL_SITE_URL = "https://www.ncgtc.in/"

# --- Module 3: Backend API ---
CHAT_DB_PATH = Path(os.getenv("CHAT_DB_PATH", str(DATA_DIR / "chat_history.db")))
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",")
    if origin.strip()
]
# When true (default), also allow VS Code / GitHub Dev Tunnel origins via regex.
ALLOW_TUNNEL_CORS = os.getenv("ALLOW_TUNNEL_CORS", "1").strip().lower() in {
    "1",
    "true",
    "yes",
}
# Matches localhost + common VS Code / Codespaces / Dev Tunnels hostnames.
CORS_ORIGIN_REGEX = os.getenv(
    "CORS_ORIGIN_REGEX",
    r"^https?://("
    r"localhost|127\.0\.0\.1|"
    r"([a-z0-9-]+\.)*(devtunnels\.ms|github\.dev|app\.github\.dev|preview\.app\.github\.dev)"
    r")(:\d+)?$",
).strip()
RATE_LIMIT_CHAT = os.getenv("RATE_LIMIT_CHAT", "20/minute").strip()
SESSION_COOKIE_NAME = os.getenv("SESSION_COOKIE_NAME", "ncgtc_session_token").strip()
GEO_LOOKUP_TIMEOUT_SEC = float(os.getenv("GEO_LOOKUP_TIMEOUT_SEC", "3"))
HOST = os.getenv("HOST", "0.0.0.0").strip()
PORT = int(os.getenv("PORT", "8000"))
# Built widget (chat + /staff admin). Empty/missing = API only.
WIDGET_DIST_DIR = Path(os.getenv("WIDGET_DIST", str(PROJECT_ROOT / "widget" / "dist")))

# --- Module 4: Document uploads ---
UPLOADS_DIR = Path(os.getenv("UPLOADS_DIR", str(PROJECT_ROOT / "uploads")))
UPLOADED_DOCS_COLLECTION = os.getenv(
    "UPLOADED_DOCS_COLLECTION", "ncgtc_uploaded_docs"
).strip()
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(25 * 1024 * 1024)))
ALLOWED_UPLOAD_EXTENSIONS = {
    ".pdf",
    ".csv",
    ".ppt",
    ".pptx",
    ".docx",
    ".txt",
}
CSV_STORE_DIR = Path(os.getenv("CSV_STORE_DIR", str(DATA_DIR / "csv_store")))
RATE_LIMIT_UPLOAD = os.getenv("RATE_LIMIT_UPLOAD", "10/minute").strip()
# End-user (public, non-admin) inline chat upload — tighter than the admin rate.
RATE_LIMIT_PUBLIC_UPLOAD = os.getenv("RATE_LIMIT_PUBLIC_UPLOAD", "5/minute").strip()

# --- Module 5: Admin panel gate (MVP) ---
# SECURITY NOTE: This is a temporary single-credential gate for a private-network
# admin panel only. Before exposing this panel outside a trusted network, replace
# with proper role-based auth (NCGTC IdP / SSO). Do not treat this as production IAM.
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin").strip()
ADMIN_PASSWORD_HASH = os.getenv("ADMIN_PASSWORD_HASH", "").strip()
ADMIN_SESSION_SECRET = os.getenv("ADMIN_SESSION_SECRET", "").strip()
ADMIN_TOKEN_TTL_HOURS = int(os.getenv("ADMIN_TOKEN_TTL_HOURS", "12"))
EXTRACT_PREVIEW_CHARS = int(os.getenv("EXTRACT_PREVIEW_CHARS", "500"))
