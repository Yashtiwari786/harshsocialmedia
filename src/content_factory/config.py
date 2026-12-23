"""Configuration loader backed by YAML and Pydantic validation."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


class FeedConfig(BaseModel):
    name: str
    url: str
    category: str = "general"
    reliability: float = Field(default=0.8, ge=0.0, le=1.0)
    kind: str = "rss"  # google_trends | google_news | rss


class ChannelConfig(BaseModel):
    name: str = "All-Niche India Pulse"
    niche: str = "india"
    tone: str = "energetic, crisp, factual, India-focused"
    visual_style: str = "bold-dark-kinetic"
    default_languages: list[str] = Field(default_factory=lambda: ["en", "hi", "hinglish"])
    target_duration_sec: int = 30
    min_duration_sec: int = 25
    max_duration_sec: int = 35
    daily_video_count: int = 3
    handle: str = "@indiapulse"
    logo_path: str = "assets/branding/logo.png"
    intro_path: str = "assets/branding/intro.mp4"
    outro_path: str = "assets/branding/outro.mp4"
    music_dir: str = "assets/music"
    stock_dir: str = "assets/stock"


class DiscoveryConfig(BaseModel):
    max_items_per_feed: int = 15
    request_timeout_sec: int = 15
    user_agent: str = "FreeAIContentFactory/1.1 (+self-hosted RSS reader)"
    min_sources_for_news: int = 2
    feeds: list[FeedConfig] = Field(default_factory=list)


class OllamaConfig(BaseModel):
    base_url: str = "http://127.0.0.1:11434"
    model: str = "auto"
    timeout_sec: int = 180
    temperature: float = 0.45
    unload_after_stage: bool = True
    num_ctx: int = 4096


class VoiceProfileConfig(BaseModel):
    model: str
    license: str = "Verify model card license before commercial use"
    download_url: str = ""


class TTSConfig(BaseModel):
    engine: str = "piper"
    models_dir: str = "data/models/piper"
    default_length_scale: float = 0.95
    target_lufs: float = -16.0
    voices: dict[str, VoiceProfileConfig] = Field(default_factory=dict)


class WhisperConfig(BaseModel):
    model_size: str = "auto"
    device: str = "auto"
    compute_type: str = "auto"
    beam_size: int = 5
    word_timestamps: bool = True


class VideoConfig(BaseModel):
    width: int = 1080
    height: int = 1920
    fps: int = 30
    video_codec: str = "libx264"
    audio_codec: str = "aac"
    crf: int = 21
    preset: str = "medium"
    audio_bitrate: str = "192k"
    background_music_volume: float = 0.12
    transition_duration_sec: float = 0.35
    caption_style: str = "bold-highlight"


class PathsConfig(BaseModel):
    runs_dir: str = "data/runs"
    output_dir: str = "data/output"
    pronunciation_dict: str = "config/pronunciation.json"


class AppConfig(BaseModel):
    channel: ChannelConfig = Field(default_factory=ChannelConfig)
    discovery: DiscoveryConfig = Field(default_factory=DiscoveryConfig)
    ollama: OllamaConfig = Field(default_factory=OllamaConfig)
    tts: TTSConfig = Field(default_factory=TTSConfig)
    whisper: WhisperConfig = Field(default_factory=WhisperConfig)
    video: VideoConfig = Field(default_factory=VideoConfig)
    paths: PathsConfig = Field(default_factory=PathsConfig)


def find_project_root(start: Path | None = None) -> Path:
    """Walk upward from `start` (or cwd) to locate the repo root containing config/default.yaml."""
    current = (start or Path.cwd()).resolve()
    for candidate in [current, *current.parents]:
        if (candidate / "config" / "default.yaml").exists():
            return candidate
    return Path.cwd().resolve()


def load_config(config_path: str | Path | None = None) -> AppConfig:
    """Load YAML config and apply safe environment variable overrides."""
    path_str = config_path or os.environ.get("CONTENT_FACTORY_CONFIG")
    if path_str:
        cfg_path = Path(path_str)
    else:
        cfg_path = find_project_root() / "config" / "default.yaml"

    data: dict[str, Any] = {}
    if cfg_path.exists():
        raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        if not isinstance(raw, dict):
            raise ValueError(f"Config file must be a YAML mapping: {cfg_path}")
        data = raw

    cfg = AppConfig.model_validate(data)

    if env_ollama_url := os.environ.get("OLLAMA_BASE_URL"):
        cfg.ollama.base_url = env_ollama_url.rstrip("/")
    if env_ollama_model := os.environ.get("OLLAMA_MODEL"):
        cfg.ollama.model = env_ollama_model.strip()

    return cfg
