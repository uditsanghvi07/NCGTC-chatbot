"""Format-specific text extraction behind a single dispatcher."""

from __future__ import annotations

from pathlib import Path

from documents.extractors.csv_ext import extract_text_csv
from documents.extractors.docx_ext import extract_text_docx
from documents.extractors.pdf_ext import extract_text_pdf
from documents.extractors.pptx_ext import extract_text_pptx
from documents.extractors.txt_ext import extract_text_txt

_EXTRACTORS = {
    "pdf": extract_text_pdf,
    "docx": extract_text_docx,
    "pptx": extract_text_pptx,
    "ppt": extract_text_pptx,  # python-pptx only supports modern PPTX containers
    "txt": extract_text_txt,
    "csv": extract_text_csv,
}


def extract_text(file_path: str | Path, file_type: str) -> str:
    """
    Extract plain text for a supported format.

    Each format lives in its own module; add XLSX later by registering a new
    extractor here without touching PDF/DOCX/etc. code.
    """
    path = Path(file_path)
    kind = (file_type or path.suffix.lstrip(".")).lower().strip(".")
    if kind not in _EXTRACTORS:
        raise ValueError(f"Unsupported file type for extract_text: {kind}")
    if not path.is_file():
        raise FileNotFoundError(f"File not found: {path}")
    return _EXTRACTORS[kind](path)
