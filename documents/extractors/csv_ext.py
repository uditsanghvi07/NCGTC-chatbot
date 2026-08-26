"""
CSV text helper.

Structured CSV ingestion (parquet + per-row semantic docs) lives in
documents.csv_structured — this extractor only provides a lightweight
preview string if something calls extract_text() generically.
"""

from __future__ import annotations

from pathlib import Path

from documents.csv_structured import read_csv_file


def extract_text_csv(file_path: Path) -> str:
    df = read_csv_file(file_path)
    # Compact preview only — not used as the primary RAG path for CSV.
    preview = df.head(20).to_csv(index=False)
    return f"CSV columns: {', '.join(map(str, df.columns))}\nRows: {len(df)}\n\n{preview}".strip()
