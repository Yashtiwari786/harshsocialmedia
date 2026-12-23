"""Shared data models for official social media publishing."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

PlatformName = Literal["youtube", "facebook", "instagram"]


class PlatformStatus(str, Enum):
    NOT_CONFIGURED = "not_configured"
    QUEUED = "queued"
    UPLOADING = "uploading"
    PROCESSING = "processing"
    PUBLISHED = "published"
    FAILED = "failed"


class PublishRequest(BaseModel):
    job_id: str
    video_path: Path
    title: str
    description: str = ""
    hashtags: list[str] = Field(default_factory=list)
    duration_sec: float = 0.0
    contains_synthetic_media: bool = True
    youtube_privacy_status: Literal["private", "unlisted", "public"] = "private"


class PublishRecord(BaseModel):
    platform: PlatformName
    status: PlatformStatus = PlatformStatus.QUEUED
    post_id: str | None = None
    post_url: str | None = None
    error: str | None = None
    warning: str | None = None
    attempts: int = 0
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
