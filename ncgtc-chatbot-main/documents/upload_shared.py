"""Shared upload helpers used by both admin and public (chat) upload routes."""

from __future__ import annotations

import logging
import re
from pathlib import Path

from fastapi import HTTPException, UploadFile

from config import MAX_UPLOAD_BYTES

logger = logging.getLogger("ncgtc.documents.upload_shared")

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_filename(name: str) -> str:
    base = Path(name or "upload.bin").name
    cleaned = _SAFE_NAME_RE.sub("_", base).strip("._")
    return cleaned or "upload.bin"


def file_type_of(filename: str) -> str:
    return Path(filename).suffix.lower().lstrip(".")


async def save_upload_to_disk(
    upload: UploadFile,
    dest: Path,
    *,
    max_bytes: int = MAX_UPLOAD_BYTES,
) -> int:
    """
    Stream to disk with a hard size cap. Raises HTTP 413 if over max_bytes
    — does not attempt further processing of oversized files.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    try:
        with dest.open("wb") as out:
            while True:
                chunk = await upload.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    out.close()
                    dest.unlink(missing_ok=True)
                    if dest.parent.exists() and not any(dest.parent.iterdir()):
                        dest.parent.rmdir()
                    max_mb = max_bytes / (1024 * 1024)
                    raise HTTPException(
                        status_code=413,
                        detail=(
                            f"File too large. Maximum allowed size is {max_mb:.0f}MB. "
                            "Oversized files are not processed."
                        ),
                    )
                out.write(chunk)
    except HTTPException:
        raise
    except Exception as exc:
        dest.unlink(missing_ok=True)
        logger.exception("Failed saving upload to %s", dest)
        raise HTTPException(status_code=500, detail=f"Failed to save upload: {exc}") from exc
    finally:
        await upload.close()
    return size
