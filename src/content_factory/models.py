"""Pydantic data models shared across all pipeline stages."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Language(str, Enum):
    EN = "en"
    HI = "hi"
    HINGLISH = "hinglish"


class StageName(str, Enum):
    DISCOVER = "discover"
    RESEARCH = "research"
    SCRIPT = "script"
    VOICE = "voice"
    SUBTITLES = "subtitles"
    VISUALS = "visuals"
    RENDER = "render"


class StageStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class GPUInfo(BaseModel):
    vendor: str = "unknown"
    name: str = "None detected"
    vram_gb: float = 0.0
    cuda_available: bool = False


class HardwareProfile(BaseModel):
    os_name: str
    cpu_cores: int
    ram_total_gb: float
    ram_available_gb: float
    disk_free_gb: float
    disk_total_gb: float
    gpu: GPUInfo = Field(default_factory=GPUInfo)
    low_resource_mode: bool = True
    recommended_ollama_model: str = "qwen3:1.7b"
    recommended_whisper_model: str = "tiny"
    recommended_whisper_device: str = "cpu"
    recommended_whisper_compute_type: str = "int8"
    notes: list[str] = Field(default_factory=list)


class SourceEvidence(BaseModel):
    title: str
    url: str
    source_name: str
    published_at: str | None = None
    reliability: float = Field(default=0.75, ge=0.0, le=1.0)
    snippet: str = ""


class TopicCandidate(BaseModel):
    id: str
    title: str
    category: str = "general"
    summary: str = ""
    sources: list[SourceEvidence] = Field(default_factory=list)
    published_at: str | None = None
    freshness_score: float = 0.0
    popularity_score: float = 0.0
    relevance_score: float = 0.0
    audience_interest_score: float = 0.0
    reliability_score: float = 0.0
    total_score: float = 0.0
    approx_traffic: str | None = None
    needs_manual_review: bool = False
    sensitivity_flags: list[str] = Field(default_factory=list)


class VerifiedFact(BaseModel):
    claim: str
    status: Literal["confirmed", "unverified"] = "unverified"
    source_urls: list[str] = Field(default_factory=list)


class ResearchReport(BaseModel):
    topic_id: str
    topic_title: str
    summary: str
    verified_facts: list[VerifiedFact] = Field(default_factory=list)
    unverified_claims: list[str] = Field(default_factory=list)
    interesting_angles: list[str] = Field(default_factory=list)
    outline: list[str] = Field(default_factory=list)
    citations: list[SourceEvidence] = Field(default_factory=list)
    model_used: str = ""
    created_at: datetime = Field(default_factory=utc_now)


class ScriptScene(BaseModel):
    index: int
    label: str  # hook, context, fact, twist, conclusion, cta
    narration: str
    visual_prompt: str
    on_screen_text: str = ""
    estimated_duration_sec: float = 6.0


class VideoScript(BaseModel):
    topic_id: str
    title: str
    language: Language
    template_id: str
    hook_options: list[str] = Field(default_factory=list)
    selected_hook_index: int = 0
    scenes: list[ScriptScene] = Field(default_factory=list)
    full_narration: str = ""
    tts_narration: str = ""  # Devanagari-converted / phonetic-adjusted text for Piper
    user_take: str = ""
    engagement_question: str = ""
    description: str = ""
    hashtags: list[str] = Field(default_factory=list)
    estimated_duration_sec: float = 45.0
    word_count: int = 0
    citations: list[str] = Field(default_factory=list)
    model_used: str = ""
    created_at: datetime = Field(default_factory=utc_now)


class VoiceAsset(BaseModel):
    audio_path: str
    raw_audio_path: str | None = None
    engine: str = "piper"
    model_name: str
    model_license: str = "Unknown - verify before commercial use"
    language: Language
    length_scale: float = 0.95
    duration_sec: float = 0.0
    sample_rate: int = 22050
    normalized: bool = False


class SubtitleSegment(BaseModel):
    index: int
    start_sec: float
    end_sec: float
    text: str


class SubtitleAsset(BaseModel):
    srt_path: str
    ass_path: str
    language: str
    model_used: str
    segments: list[SubtitleSegment] = Field(default_factory=list)


class VisualAsset(BaseModel):
    scene_index: int
    image_path: str
    source: str = "generated-motion-graphics"
    license: str = "Original work (generated locally)"
    width: int = 1080
    height: int = 1920
    prompt: str = ""


class VisualBundle(BaseModel):
    template_id: str
    cover_path: str
    scenes: list[VisualAsset] = Field(default_factory=list)


class RenderResult(BaseModel):
    video_path: str
    cover_path: str
    srt_path: str
    ass_path: str
    metadata_path: str
    width: int = 1080
    height: int = 1920
    fps: int = 30
    duration_sec: float = 0.0
    file_size_bytes: int = 0
    rendered_at: datetime = Field(default_factory=utc_now)


class StageRecord(BaseModel):
    status: StageStatus = StageStatus.PENDING
    artifact_path: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error: str | None = None


class JobState(BaseModel):
    job_id: str
    topic_id: str | None = None
    topic_title: str | None = None
    language: Language = Language.EN
    niche: str = "general"
    template_id: str = "dark-kinetic-a"
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    stages: dict[str, StageRecord] = Field(
        default_factory=lambda: {s.value: StageRecord() for s in StageName}
    )
    extra: dict[str, Any] = Field(default_factory=dict)
