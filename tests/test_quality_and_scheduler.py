import os
import wave
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from content_factory.config import AppConfig
from content_factory.models import (
    Language,
    RenderResult,
    ResearchReport,
    ScriptScene,
    SourceEvidence,
    StageName,
    SubtitleAsset,
    SubtitleSegment,
    TopicCandidate,
    VerifiedFact,
    VideoScript,
    VisualAsset,
    VisualBundle,
    VoiceAsset,
)
from content_factory.quality_gate import check_wav_audio, jaccard_similarity, run_quality_gate
from content_factory.scheduler import SchedulerStateStore, cleanup_old_renders, run_daily_batch
from content_factory.state import JobStore


def _make_wav(path: Path, amp: float = 0.4, seconds: float = 0.5, sr: int = 22050) -> Path:
    t = np.linspace(0, seconds, int(sr * seconds), endpoint=False)
    samples = np.clip(np.sin(2 * np.pi * 440 * t) * amp * 32767.0, -32767, 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(samples.tobytes())
    return path


def _populate_valid_job(tmp_path: Path, job_id: str, category: str = "science", num_sources: int = 2, script_text: str | None = None):
    cfg = AppConfig()
    cfg.paths.runs_dir = str(tmp_path / "runs")
    cfg.paths.output_dir = str(tmp_path / "output")
    store = JobStore(cfg.paths.runs_dir)
    state = store.create(job_id, Language.EN, category, "dark-kinetic-a")

    sources = [
        SourceEvidence(title=f"Src {i}", url=f"https://source{i}.example.com/article", source_name=f"S{i}")
        for i in range(1, num_sources + 1)
    ]
    topic = TopicCandidate(id=f"t_{job_id}", title="New Space Telescope", category=category, sources=sources)
    report = ResearchReport(
        topic_id=topic.id,
        topic_title=topic.title,
        summary="Telescope launched successfully.",
        verified_facts=[VerifiedFact(claim="Launched from Antarctica.", status="confirmed", source_urls=[sources[0].url])],
        citations=sources,
        model_used="qwen3:4b",
    )
    narration = script_text or "A new telescope launched from Antarctica to study distant exoplanets beyond our solar system."
    script = VideoScript(
        topic_id=topic.id,
        title="New Space Telescope",
        language=Language.EN,
        template_id="dark-kinetic-a",
        hook_options=["Hook 1"],
        scenes=[ScriptScene(index=1, label="hook", narration=narration, visual_prompt="space")],
        full_narration=narration,
    )
    wav_path = _make_wav(tmp_path / f"{job_id}.wav", amp=0.4)
    voice = VoiceAsset(
        audio_path=str(wav_path),
        model_name="en_US-lessac-medium.onnx",
        model_license="CC0",
        language=Language.EN,
        duration_sec=30.0,
        normalized=True,
    )
    subs = SubtitleAsset(
        srt_path=str(tmp_path / f"{job_id}.srt"),
        ass_path=str(tmp_path / f"{job_id}.ass"),
        language="en",
        model_used="base/cpu/int8",
        segments=[SubtitleSegment(index=1, start_sec=0.0, end_sec=2.0, text="A new telescope launched.")],
    )
    visuals = VisualBundle(
        template_id="dark-kinetic-a",
        cover_path=str(tmp_path / "cover.png"),
        scenes=[VisualAsset(scene_index=1, image_path=str(tmp_path / "s1.png"), license="Original work")],
    )
    out_dir = Path(cfg.paths.output_dir) / job_id
    out_dir.mkdir(parents=True, exist_ok=True)
    mp4 = out_dir / "video.mp4"
    mp4.write_bytes(b"mp4-bytes")
    render = RenderResult(
        video_path=str(mp4),
        cover_path=str(out_dir / "cover.png"),
        srt_path=str(out_dir / "subtitles.srt"),
        ass_path=str(out_dir / "subtitles.ass"),
        metadata_path=str(out_dir / "metadata.json"),
        width=1080,
        height=1920,
        fps=30,
        duration_sec=30.0,
        file_size_bytes=mp4.stat().st_size,
    )

    state.topic_id = topic.id
    state.topic_title = topic.title
    store.mark_completed(state, StageName.DISCOVER, topic)
    store.mark_completed(state, StageName.RESEARCH, report)
    store.mark_completed(state, StageName.SCRIPT, script)
    store.mark_completed(state, StageName.VOICE, voice)
    store.mark_completed(state, StageName.SUBTITLES, subs)
    store.mark_completed(state, StageName.VISUALS, visuals)
    store.mark_completed(state, StageName.RENDER, render)
    return cfg, store


def test_quality_gate_passes_clean_job(tmp_path: Path):
    cfg, store = _populate_valid_job(tmp_path, "clean_job", category="news", num_sources=2)
    report = run_quality_gate("clean_job", cfg, store=store)
    assert report.passed is True
    assert report.blocked_reasons == []


def test_quality_gate_blocks_single_source_news_and_similarity(tmp_path: Path):
    cfg, store = _populate_valid_job(tmp_path, "news_one_src", category="news", num_sources=1)
    rep1 = run_quality_gate("news_one_src", cfg, store=store)
    assert rep1.passed is False
    assert any("independent sources" in r for r in rep1.blocked_reasons)

    # Second identical script should be blocked by 30-day uniqueness check
    _populate_valid_job(tmp_path, "dup_job", category="science", num_sources=2)
    rep2 = run_quality_gate("dup_job", cfg, store=store)
    assert rep2.passed is False
    assert any("similar" in r for r in rep2.blocked_reasons)


def test_audio_silence_and_clipping(tmp_path: Path):
    silent = _make_wav(tmp_path / "silent.wav", amp=0.0001)
    ok_s, msg_s = check_wav_audio(silent)
    assert ok_s is False and "silent" in msg_s.lower()

    clipped = _make_wav(tmp_path / "clipped.wav", amp=1.8)
    ok_c, msg_c = check_wav_audio(clipped)
    assert ok_c is False and "clipped" in msg_c.lower()


def test_scheduler_duplicate_prevention_and_cleanup(tmp_path: Path):
    cfg = AppConfig()
    cfg.paths.runs_dir = str(tmp_path / "runs")
    cfg.paths.output_dir = str(tmp_path / "output")
    ss = SchedulerStateStore(tmp_path / "sched")
    today = datetime.now().strftime("%Y-%m-%d")
    ss.save_meta({"last_daily_run_date": today})
    res = run_daily_batch(cfg, state_store=ss, force=False)
    assert res["status"] == "skipped_duplicate"

    # Old render dir should be cleaned up
    old_dir = Path(cfg.paths.output_dir) / "old_job"
    old_dir.mkdir(parents=True, exist_ok=True)
    old_ts = (datetime.now(timezone.utc) - timedelta(days=20)).timestamp()
    os.utime(old_dir, (old_ts, old_ts))
    cleanup = cleanup_old_renders(cfg, retention_days=14)
    assert cleanup["removed_count"] == 1
    assert not old_dir.exists()
    assert jaccard_similarity("hello world space", "hello world space") == 1.0
