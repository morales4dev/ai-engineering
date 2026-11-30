"""HTTP contracts for agent profiles and runs."""

from __future__ import annotations

import base64
import binascii
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

_AVATAR_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
_MAX_AVATAR_BYTES = 512 * 1024
_AVATAR_SIGNATURES = {
    "image/png": lambda data: data.startswith(b"\x89PNG\r\n\x1a\n"),
    "image/jpeg": lambda data: data.startswith(b"\xff\xd8\xff"),
    "image/gif": lambda data: data.startswith((b"GIF87a", b"GIF89a")),
    "image/webp": lambda data: data.startswith(b"RIFF") and data[8:12] == b"WEBP",
}


class AgentProfileInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    persona: str = Field(default="", max_length=2000)
    model: str | None = Field(default=None, max_length=100)
    reasoning_effort: Literal["minimal", "low", "medium", "high"] | None = None
    max_iterations: int | None = Field(default=None, ge=1, le=20)
    search_top_k: int | None = Field(default=None, ge=1, le=30)
    search_distance_threshold: float | None = Field(default=None, ge=0, le=2)
    is_default: bool = False
    avatar_base64: str | None = Field(default=None, max_length=699_052)
    avatar_content_type: str | None = None

    @model_validator(mode="after")
    def validate_avatar(self) -> AgentProfileInput:
        if self.avatar_base64 is None and self.avatar_content_type is None:
            return self
        if self.avatar_base64 is None or self.avatar_content_type not in _AVATAR_TYPES:
            raise ValueError("Avatar must be a PNG, JPEG, GIF or WEBP image.")
        try:
            data = base64.b64decode(self.avatar_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("Avatar data must be valid base64.") from exc
        if not data or len(data) > _MAX_AVATAR_BYTES:
            raise ValueError("Avatar must be non-empty and no larger than 512 KiB.")
        if not _AVATAR_SIGNATURES[self.avatar_content_type](data):
            raise ValueError("Avatar content does not match its image type.")
        return self


class AgentProfile(AgentProfileInput):
    id: int
    created_at: datetime
    updated_at: datetime


class AgentRunRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    transcript: str = Field(min_length=100, max_length=50_000)
    persona: str | None = Field(default=None, max_length=2000)
    model: str | None = Field(default=None, max_length=100)
    reasoning_effort: Literal["minimal", "low", "medium", "high"] | None = None
    max_iterations: int = Field(default=10, ge=1, le=20)
    search_top_k: int | None = Field(default=None, ge=1, le=30)
    search_distance_threshold: float | None = Field(default=None, ge=0, le=2)


class AgentStepResult(BaseModel):
    reasoning: str | None
    tool: str
    arguments: Any
    observation: dict[str, Any]


class AgentRunResult(BaseModel):
    status: str
    steps: list[AgentStepResult] = Field(default_factory=list)
    estimate: dict[str, Any] | None = None
    error: str | None = None
