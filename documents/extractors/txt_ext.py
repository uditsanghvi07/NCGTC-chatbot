"""Plain-text extraction with encoding fallback."""

from __future__ import annotations

from pathlib import Path


def extract_text_txt(file_path: Path) -> str:
    raw = file_path.read_bytes()
    for encoding in ("utf-8", "utf-8-sig", "latin-1"):
        try:
            return raw.decode(encoding).strip()
        except UnicodeDecodeError:
            continue
    # latin-1 never fails on bytes; keep a last-resort replace decode
    return raw.decode("utf-8", errors="replace").strip()
