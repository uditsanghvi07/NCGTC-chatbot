"""DOCX extraction via python-docx."""

from __future__ import annotations

from pathlib import Path


def extract_text_docx(file_path: Path) -> str:
    from docx import Document

    document = Document(str(file_path))
    parts: list[str] = []

    for para in document.paragraphs:
        text = (para.text or "").strip()
        if text:
            parts.append(text)

    # Keep simple tables readable (header-aware pipe rows)
    for table in document.tables:
        rows: list[str] = []
        for row in table.rows:
            cells = [" ".join((cell.text or "").split()) for cell in row.cells]
            cells = [c for c in cells if c]
            if cells:
                rows.append(" | ".join(cells))
        if rows:
            parts.append("TABLE:\n" + "\n".join(rows))

    return "\n\n".join(parts).strip()
