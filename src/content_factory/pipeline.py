"""Stage-by-stage Phase 1 pipeline orchestrator with save/resume and GPU lock."""

from __future__ import annotations

import hashlib
import urllib.parse
import uuid
from datetime import datetime, timezone
from pathlib import Path

from content_factory.config import AppConfig, FeedConfig
from content_factory.discovery import detect_sensitivity_flags, discover_topics, fetch_feed
from content_factory.hardware import detect_hardware
from content_factory.models import (
    HardwareProfile,
    JobState,
    Language,
    RenderResult,
    ResearchReport,
    StageName,
    SubtitleAsset,
    TopicCandidate,
    VideoScript,
    VisualBundle,
    VoiceAsset,
)
from content_factory.ollama_client import OllamaClient
from content_factory.renderer import render_video
from content_factory.research import research_topic
from content_factory.script_gen import choose_template, generate_script
from content_factory.state import GPU_STAGE_LOCK, JobStore
from content_factory.subtitles import generate_subtitles
from content_factory.tts import synthesize_voice
from content_factory.visuals import generate_visual_bundle


def new_job_id() -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    return f"{ts}_{uuid.uuid4().hex[:6]}"


class DiscoveryBundle(TopicCandidate):
    """Stores the selected topic candidate as the discover stage artifact."""


def _discover_custom_topic(cfg: AppConfig, custom_topic: str) -> TopicCandidate:
    """Build a TopicCandidate for an admin-provided topic backed by free Google News RSS search."""
    query = urllib.parse.quote_plus(custom_topic.strip())
    search_feed = FeedConfig(
        name="Google News Search",
        url=f"https://news.google.com/rss/search?q={query}&hl=en-IN&gl=IN&ceid=IN:en",
        category=cfg.channel.niche,
        reliability=0.86,
        kind="google_news",
    )
    sources = []
    try:
        parsed = fetch_feed(
            search_feed,
            timeout_sec=cfg.discovery.request_timeout_sec,
            user_agent=cfg.discovery.user_agent,
            max_items=5,
        )
        sources = [ev for ev, _traffic in parsed]
    except Exception:
        sources = []

    if not sources:
        raise RuntimeError(
            f"No public RSS news sources found for custom topic '{custom_topic}'. "
            "Try a broader search term so research stays backed by real citations."
        )

    tid = hashlib.sha1(custom_topic.strip().lower().encode("utf-8")).hexdigest()[:12]
    flags = detect_sensitivity_flags(f"{custom_topic} {' '.join(s.title for s in sources)}")
    return TopicCandidate(
        id=tid,
        title=custom_topic.strip(),
        category=cfg.channel.niche,
        summary=sources[0].snippet or sources[0].title,
        sources=sources,
        published_at=sources[0].published_at,
        sensitivity_flags=flags,
        needs_manual_review=bool(flags),
    )


def run_pipeline(
    cfg: AppConfig,
    language: Language = Language.EN,
    niche: str | None = None,
    job_id: str | None = None,
    topic_index: int = 0,
    user_take: str = "",
    custom_topic: str | None = None,
    target_duration_sec: int | None = None,
    stop_after: StageName | None = None,
    hardware: HardwareProfile | None = None,
) -> tuple[JobState, RenderResult | None]:
    """Run (or resume) the full Phase 1 pipeline from RSS topic discovery to MP4 render."""
    store = JobStore(cfg.paths.runs_dir)
    hw = hardware or detect_hardware()
    chosen_niche = niche or cfg.channel.niche

    if job_id and store.state_path(job_id).exists():
        state = store.load_state(job_id)
    else:
        jid = job_id or new_job_id()
        existing_count = len(store.list_jobs())
        state = store.create(jid, language=language, niche=chosen_niche, template_id=choose_template(existing_count))

    jdir = store.job_dir(state.job_id)
    ollama = OllamaClient(cfg.ollama)

    # 1. DISCOVER
    if store.is_completed(state, StageName.DISCOVER):
        topic = store.load_artifact(state.job_id, StageName.DISCOVER, TopicCandidate)
    else:
        store.mark_running(state, StageName.DISCOVER)
        try:
            if custom_topic and custom_topic.strip():
                topic = _discover_custom_topic(cfg, custom_topic.strip())
                errors: list[str] = []
            else:
                candidates, errors = discover_topics(cfg.discovery, niche=state.niche, limit=15)
                if not candidates:
                    detail = "; ".join(errors[:3]) if errors else "No items returned from RSS feeds."
                    raise RuntimeError(f"Topic discovery returned zero topics: {detail}")
                idx = min(max(0, topic_index), len(candidates) - 1)
                topic = candidates[idx]
            state.topic_id = topic.id
            state.topic_title = topic.title
            state.extra["discovery_errors"] = errors
            if target_duration_sec is not None:
                state.extra["target_duration_sec"] = int(target_duration_sec)
            store.mark_completed(state, StageName.DISCOVER, topic)
        except Exception as exc:
            store.mark_failed(state, StageName.DISCOVER, str(exc))
            raise

    if stop_after == StageName.DISCOVER:
        return state, None

    # 2. RESEARCH (Ollama)
    if store.is_completed(state, StageName.RESEARCH):
        report = store.load_artifact(state.job_id, StageName.RESEARCH, ResearchReport)
    else:
        store.mark_running(state, StageName.RESEARCH)
        try:
            with GPU_STAGE_LOCK:
                model_name = ollama.resolve_model(hw.recommended_ollama_model)
                report = research_topic(topic, ollama, model_name=model_name)
                if cfg.ollama.unload_after_stage:
                    ollama.unload_model(model_name)
            store.mark_completed(state, StageName.RESEARCH, report)
        except Exception as exc:
            store.mark_failed(state, StageName.RESEARCH, str(exc))
            raise

    if stop_after == StageName.RESEARCH:
        return state, None

    # 3. SCRIPT (Ollama)
    if store.is_completed(state, StageName.SCRIPT):
        script = store.load_artifact(state.job_id, StageName.SCRIPT, VideoScript)
    else:
        store.mark_running(state, StageName.SCRIPT)
        try:
            with GPU_STAGE_LOCK:
                model_name = ollama.resolve_model(hw.recommended_ollama_model)
                chosen_dur = int(target_duration_sec or state.extra.get("target_duration_sec") or cfg.channel.target_duration_sec)
                script = generate_script(
                    report=report,
                    client=ollama,
                    model_name=model_name,
                    language=state.language,
                    tone=cfg.channel.tone,
                    target_duration_sec=chosen_dur,
                    template_id=state.template_id,
                    user_take=user_take,
                    pronunciation_dict_path=cfg.paths.pronunciation_dict,
                )
                if cfg.ollama.unload_after_stage:
                    ollama.unload_model(model_name)
            store.mark_completed(state, StageName.SCRIPT, script)
        except Exception as exc:
            store.mark_failed(state, StageName.SCRIPT, str(exc))
            raise

    if stop_after == StageName.SCRIPT:
        return state, None

    # 4. VOICE (OHF-Voice/Piper1-gpl)
    if store.is_completed(state, StageName.VOICE):
        voice = store.load_artifact(state.job_id, StageName.VOICE, VoiceAsset)
    else:
        store.mark_running(state, StageName.VOICE)
        try:
            voice = synthesize_voice(
                text=script.tts_narration or script.full_narration,
                language=state.language,
                output_dir=jdir / "audio",
                cfg=cfg.tts,
            )
            store.mark_completed(state, StageName.VOICE, voice)
        except Exception as exc:
            store.mark_failed(state, StageName.VOICE, str(exc))
            raise

    if stop_after == StageName.VOICE:
        return state, None

    # 5. SUBTITLES (faster-whisper)
    if store.is_completed(state, StageName.SUBTITLES):
        subtitles = store.load_artifact(state.job_id, StageName.SUBTITLES, SubtitleAsset)
    else:
        store.mark_running(state, StageName.SUBTITLES)
        try:
            with GPU_STAGE_LOCK:
                subtitles = generate_subtitles(
                    audio_path=voice.audio_path,
                    output_dir=jdir / "subtitles",
                    cfg=cfg.whisper,
                    hardware=hw,
                    language=state.language,
                    style_name=cfg.video.caption_style,
                    width=cfg.video.width,
                    height=cfg.video.height,
                )
            store.mark_completed(state, StageName.SUBTITLES, subtitles)
        except Exception as exc:
            store.mark_failed(state, StageName.SUBTITLES, str(exc))
            raise

    if stop_after == StageName.SUBTITLES:
        return state, None

    # 6. VISUALS (local motion graphics & cover image; ComfyUI added in Phase 5)
    if store.is_completed(state, StageName.VISUALS):
        visuals = store.load_artifact(state.job_id, StageName.VISUALS, VisualBundle)
    else:
        store.mark_running(state, StageName.VISUALS)
        try:
            visuals = generate_visual_bundle(
                script=script,
                output_dir=jdir,
                channel_handle=cfg.channel.handle,
                width=cfg.video.width,
                height=cfg.video.height,
            )
            store.mark_completed(state, StageName.VISUALS, visuals)
        except Exception as exc:
            store.mark_failed(state, StageName.VISUALS, str(exc))
            raise

    if stop_after == StageName.VISUALS:
        return state, None

    # 7. RENDER (FFmpeg)
    if store.is_completed(state, StageName.RENDER):
        result = store.load_artifact(state.job_id, StageName.RENDER, RenderResult)
    else:
        store.mark_running(state, StageName.RENDER)
        try:
            result = render_video(
                job_id=state.job_id,
                script=script,
                voice=voice,
                subtitles=subtitles,
                visuals=visuals,
                output_dir=cfg.paths.output_dir,
                video_cfg=cfg.video,
                channel_cfg=cfg.channel,
            )
            store.mark_completed(state, StageName.RENDER, result)
        except Exception as exc:
            store.mark_failed(state, StageName.RENDER, str(exc))
            raise

    return state, result
