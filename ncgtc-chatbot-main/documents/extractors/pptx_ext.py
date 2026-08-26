"""PPTX extraction via python-pptx — slide text + speaker notes."""

from __future__ import annotations

from pathlib import Path


def extract_text_pptx(file_path: Path) -> str:
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    try:
        prs = Presentation(str(file_path))
    except Exception as exc:
        raise ValueError(
            "Could not read presentation. Legacy .ppt (binary) is not supported; "
            "please upload .pptx."
        ) from exc

    parts: list[str] = []

    def _shape_text(shape) -> list[str]:
        collected: list[str] = []
        if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
            text = (shape.text_frame.text or "").strip()
            if text:
                collected.append(text)
        if shape.shape_type == MSO_SHAPE_TYPE.TABLE:
            rows: list[str] = []
            table = shape.table
            for row in table.rows:
                cells = [" ".join((cell.text or "").split()) for cell in row.cells]
                cells = [c for c in cells if c]
                if cells:
                    rows.append(" | ".join(cells))
            if rows:
                collected.append("TABLE:\n" + "\n".join(rows))
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            for child in shape.shapes:
                collected.extend(_shape_text(child))
        return collected

    for idx, slide in enumerate(prs.slides, start=1):
        slide_bits: list[str] = []
        for shape in slide.shapes:
            slide_bits.extend(_shape_text(shape))
        if slide.has_notes_slide:
            notes = (slide.notes_slide.notes_text_frame.text or "").strip()
            if notes:
                slide_bits.append(f"Notes: {notes}")
        if slide_bits:
            parts.append(f"--- Slide {idx} ---\n" + "\n".join(slide_bits))

    return "\n\n".join(parts).strip()
