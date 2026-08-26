"""Pydantic request/response models for the backend API."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ChatStreamRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=128)
    message: str = Field(..., min_length=1, max_length=8000)
    # Optional display name captured client-side (sidebar "Your name" field).
    # Stored/updated on the session row — never used for auth.
    display_name: str | None = Field(default=None, max_length=80)


class SessionProfileRequest(BaseModel):
    """Save visitor name (and ensure session exists) without sending a chat message."""

    session_id: str = Field(..., min_length=1, max_length=128)
    display_name: str | None = Field(default=None, max_length=80)
