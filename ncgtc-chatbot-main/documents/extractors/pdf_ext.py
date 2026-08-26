"""PDF extraction via PyMuPDF — page-by-page (no giant single-string load)."""

from __future__ import annotations

from pathlib import Path


def extract_text_pdf(file_path: Path) -> str:
    import fitz  # PyMuPDF

    parts: list[str] = []
    with fitz.open(file_path) as doc:
        for page_index in range(doc.page_count):
            page = doc.load_page(page_index)
            text = page.get_text("text") or ""
            text = text.strip()
            if text:
                parts.append(f"--- Page {page_index + 1} ---\n{text}")
            # Drop page object promptly; do not accumulate raw page binaries
            del page
    return "\n\n".join(parts).strip()
