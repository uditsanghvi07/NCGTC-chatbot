"""CSV structured storage (parquet) + lightweight per-row semantic documents."""

from __future__ import annotations

import logging
from io import StringIO
from pathlib import Path
from typing import Any

import pandas as pd
from langchain_core.documents import Document

from config import CSV_STORE_DIR

logger = logging.getLogger("ncgtc.documents.csv")

# Excel / Windows exports are often cp1252; byte 0x84 is a common failure under utf-8.
_CSV_ENCODINGS = (
    "utf-8-sig",
    "utf-8",
    "cp1252",
    "windows-1252",
    "latin-1",
    "iso-8859-1",
    "cp437",
)


def decode_csv_bytes(data: bytes) -> tuple[str, str]:
    """Decode CSV bytes trying common encodings; latin-1 is the last-resort fallback."""
    if not data:
        return "", "utf-8"
    last_err: Exception | None = None
    for enc in _CSV_ENCODINGS:
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError as exc:
            last_err = exc
            continue
    # latin-1 maps every byte 0x00-0xFF — never raises UnicodeDecodeError.
    logger.warning(
        "CSV decode: all preferred encodings failed (%s); using latin-1",
        last_err,
    )
    return data.decode("latin-1"), "latin-1"


def read_csv_file(file_path: Path, **kwargs: Any) -> pd.DataFrame:
    """
    Read a CSV robustly across encodings (utf-8, Windows-1252, latin-1, …).

    Avoids pandas' default utf-8-only failure on Excel-exported CSVs.
    """
    path = Path(file_path)
    data = path.read_bytes()
    text, encoding = decode_csv_bytes(data)
    logger.info("Reading CSV %s encoding=%s bytes=%d", path.name, encoding, len(data))
    try:
        return pd.read_csv(StringIO(text), **kwargs)
    except pd.errors.ParserError:
        # European exports often use ';' — retry once with common separators.
        for sep in (";", "\t", "|"):
            try:
                df = pd.read_csv(StringIO(text), sep=sep, **kwargs)
                if df.shape[1] > 1:
                    logger.info("CSV %s parsed with sep=%r cols=%d", path.name, sep, df.shape[1])
                    return df
            except Exception:
                continue
        raise


def parquet_path_for(doc_id: str) -> Path:
    CSV_STORE_DIR.mkdir(parents=True, exist_ok=True)
    return CSV_STORE_DIR / f"{doc_id}.parquet"


def load_and_store_csv(file_path: Path, doc_id: str) -> tuple[pd.DataFrame, Path]:
    """Load CSV with pandas and persist as parquet for structured querying later."""
    df = read_csv_file(file_path)
    out = parquet_path_for(doc_id)
    df.to_parquet(out, index=False)
    logger.info("CSV stored as parquet doc_id=%s rows=%d path=%s", doc_id, len(df), out)
    return df, out


# Cap embedded row samples so a 5k+ row CSV does not blow embedding cost/time.
_MAX_CSV_ROW_DOCS = 120


def build_csv_overview_text(df: pd.DataFrame, filename: str) -> str:
    """Human-readable dataset summary — row count, columns, sample — for RAG."""
    columns = [str(c) for c in df.columns]
    n_rows = int(len(df))
    n_cols = len(columns)
    sample = df.head(8).fillna("").astype(str)
    sample_lines = sample.to_csv(index=False).strip()
    return (
        f"CSV dataset overview for {filename}.\n"
        f"This file has {n_rows} rows (data records) and {n_cols} columns.\n"
        f"Column names: {', '.join(columns)}.\n"
        f"Sample of the first {min(8, n_rows)} rows:\n{sample_lines}"
    ).strip()


def dataframe_to_row_documents(
    df: pd.DataFrame,
    *,
    doc_id: str,
    filename: str,
    uploaded_by: str | None,
    uploaded_at: str,
    scope: str = "global",
    session_id: str | None = None,
    max_row_docs: int = _MAX_CSV_ROW_DOCS,
) -> list[Document]:
    """
    Build RAG docs for a CSV: one overview chunk (row/column counts) plus a
    capped sample of per-row documents for semantic lookup.
    """
    base_meta = {
        "doc_id": doc_id,
        "filename": filename,
        "uploaded_by": uploaded_by or "",
        "uploaded_at": uploaded_at,
        "source_type": "structured_data",
        "structured_data": True,
        "title": filename,
        "scope": scope or "global",
        "session_id": session_id or "",
    }

    docs: list[Document] = []
    overview = build_csv_overview_text(df, filename)
    docs.append(
        Document(
            page_content=overview,
            metadata={
                **base_meta,
                "chunk_index": 0,
                "chunk_kind": "csv_overview",
                "row_count": int(len(df)),
                "column_count": int(len(df.columns)),
            },
        )
    )

    columns = [str(c) for c in df.columns]
    # Evenly sample across the file when larger than the cap.
    n = len(df)
    if n <= max_row_docs:
        indices = list(range(n))
    else:
        step = n / float(max_row_docs)
        indices = sorted({min(n - 1, int(i * step)) for i in range(max_row_docs)})

    for chunk_i, row_idx in enumerate(indices, start=1):
        row = df.iloc[row_idx]
        pairs = []
        for col in columns:
            val = row[col]
            if pd.isna(val):
                continue
            pairs.append(f"{col}: {val}")
        if not pairs:
            continue
        content = (
            f"Row {row_idx} of {n} from {filename} (CSV has {n} total rows). "
            + "; ".join(pairs)
        )
        docs.append(
            Document(
                page_content=content,
                metadata={
                    **base_meta,
                    "chunk_index": chunk_i,
                    "chunk_kind": "csv_row",
                    "row_index": int(row_idx),
                    "row_count": int(n),
                },
            )
        )

    logger.info(
        "CSV documents created doc_id=%s overview=1 row_samples=%d total_rows=%d scope=%s",
        doc_id,
        len(docs) - 1,
        n,
        scope,
    )
    return docs


def session_csv_overview_hits(session_id: str) -> list[dict[str, Any]]:
    """
    Load overview text from parquet for session-scoped CSVs (works even for
    older uploads that were embedded as rows only, without an overview chunk).
    """
    sid = (session_id or "").strip()
    if not sid:
        return []
    try:
        from documents.registry import list_documents_for_session
    except Exception:
        return []

    hits: list[dict[str, Any]] = []
    for record in list_documents_for_session(sid):
        if (record.get("file_type") or "").lower() != "csv":
            continue
        if (record.get("status") or "").lower() != "embedded":
            continue
        doc_id = record["doc_id"]
        path = parquet_path_for(doc_id)
        if not path.is_file():
            continue
        try:
            df = pd.read_parquet(path)
        except Exception:
            logger.exception("Failed reading parquet for overview doc_id=%s", doc_id)
            continue
        filename = record.get("filename") or f"{doc_id}.csv"
        content = build_csv_overview_text(df, filename)
        hits.append(
            {
                "content": content,
                "score": 0.99,
                "metadata": {
                    "doc_id": doc_id,
                    "filename": filename,
                    "title": filename,
                    "scope": "session",
                    "session_id": sid,
                    "source_type": "structured_data",
                    "structured_data": True,
                    "chunk_kind": "csv_overview",
                    "chunk_index": 0,
                    "row_count": int(len(df)),
                    "column_count": int(len(df.columns)),
                    "uploaded_at": record.get("uploaded_at") or "",
                },
            }
        )
    # Newest CSV first.
    hits.sort(key=lambda h: str(h["metadata"].get("uploaded_at") or ""), reverse=True)
    return hits


def delete_parquet(doc_id: str) -> None:
    path = parquet_path_for(doc_id)
    if path.exists():
        path.unlink()
        logger.info("Deleted parquet for doc_id=%s", doc_id)
