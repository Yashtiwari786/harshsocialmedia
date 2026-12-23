"""Automated Quality Gate (v1.1 Section 16).

Runs before human approval and blocks the video with explicit reasons if any check fails:
- Factual claims missing source links, or news topic with fewer than 2 independent sources.
- Script too similar to any video generated in the last 30 days.
- Any visual/voice asset missing recorded license metadata.
- Narration audio silent or severely clipped.
- Subtitles empty or overflowing mobile safe line length.
- Video resolution != 1080x1920 or duration outside configured bounds.
- Sensitive topic flags (deaths, conflict, medical/financial advice) requiring manual review.

An LLM's own opinion never counts as fact verification.
"""

from __future__ import annotations

import json
import math
import re
import wave
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

import numpy as np
from pydantic import BaseModel, Field

from content_factory.config import AppConfig
from content_factory.models import (
    RenderResult,
    ResearchReport,
    SourceEvidence,
    StageName,
    SubtitleAsset,
    TopicCandidate,
    VideoScript,
    VisualBundle,
    VoiceAsset,
)
from content_factory.state import JobStore


class QualityCheckItem(BaseModel):
    code: str
    passed: bool
    severity: Literal["block", "review", "info"] = "block"
    message: str


class QualityReport(BaseModel):
    job_id: str
    passed: bool
    blocked_reasons: list[str] = Field(default_factory=list)
    manual_review_reasons: list[str] = Field(default_factory=list)
    checks: list[QualityCheckItem] = Field(default_factory=list)
    checked_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


def _tokenize(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9\u0900-\u097f]{3,}", text.lower())
    stop = {"the", "and", "for", "that", "this", "with", "from", "are", "was", "have", "your", "you"}
    return {w for w in words if w not in stop}


def jaccard_similarity(text_a: str, text_b: str) -> float:
    a, b = _tokenize(text_a), _tokenize(text_b)
    if not a or not b:
        return 0.0
    return len(a & b) / float(len(a | b))


def _independent_domains(urls: list[str]) -> set[str]:
    domains: set[str] = set()
    for url in urls:
        try:
            host = urlparse(url).netloc.lower().lstrip("www.")
            if host:
                domains.add(host)
        except Exception:
            continue
    return domains


def _independent_publishers(sources: list[SourceEvidence]) -> set[str]:
    """Count publishers. Google News links all share one domain, so use the publisher name there."""
    publishers: set[str] = set()
    for src in sources:
        domains = _independent_domains([src.url])
        if domains == {"news.google.com"} and src.source_name.strip():
            publishers.add(src.source_name.strip().lower())
        elif domains:
            publishers.update(domains)
    return publishers


def check_wav_audio(wav_path: Path) -> tuple[bool, str]:
    """Detect silent or severely clipped PCM WAV narration."""
    if not wav_path.exists():
        return False, f"Audio file missing: {wav_path}"
    try:
        with wave.open(str(wav_path), "rb") as wf:
            sampwidth = wf.getsampwidth()
            frames = wf.readframes(wf.getnframes())
    except Exception as exc:
        return False, f"Unable to read WAV audio: {exc}"

    if not frames or sampwidth != 2:
        return False, "Audio file is empty or unsupported sample width."

    samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if samples.size == 0:
        return False, "Audio contains zero samples."

    rms = float(np.sqrt(np.mean(samples**2)))
    peak = float(np.max(np.abs(samples)))
    clipped_ratio = float(np.mean(np.abs(samples) >= 0.995))

    if rms < 0.004 or peak < 0.02:
        return False, f"Audio appears silent (rms={rms:.4f}, peak={peak:.4f})."
    if clipped_ratio > 0.03:
        return False, f"Audio is clipped ({clipped_ratio * 100:.1f}% samples at full scale)."
    return True, f"Audio healthy (rms={rms:.3f}, peak={peak:.3f}, clipped={clipped_ratio * 100:.2f}%)."


def run_quality_gate(
    job_id: str,
    cfg: AppConfig,
    store: JobStore | None = None,
    similarity_threshold: float = 0.70,
    max_subtitle_chars: int = 44,
    allow_short_smoke: bool = False,
) -> QualityReport:
    """Evaluate all Phase 3 Quality Gate checks for a job and persist quality.json."""
    job_store = store or JobStore(cfg.paths.runs_dir)
    state = job_store.load_state(job_id)
    checks: list[QualityCheckItem] = []

    def _try_load(stage: StageName, model_cls):
        try:
            return job_store.load_artifact(job_id, stage, model_cls)
        except Exception:
            return None

    topic: TopicCandidate | None = _try_load(StageName.DISCOVER, TopicCandidate)
    research: ResearchReport | None = _try_load(StageName.RESEARCH, ResearchReport)
    script: VideoScript | None = _try_load(StageName.SCRIPT, VideoScript)
    voice: VoiceAsset | None = _try_load(StageName.VOICE, VoiceAsset)
    subs: SubtitleAsset | None = _try_load(StageName.SUBTITLES, SubtitleAsset)
    visuals: VisualBundle | None = _try_load(StageName.VISUALS, VisualBundle)
    render: RenderResult | None = _try_load(StageName.RENDER, RenderResult)

    # 1. Fact citations & 2 independent sources for news
    if research is None:
        checks.append(QualityCheckItem(code="research_present", passed=False, message="Missing research report."))
    else:
        uncited = [f.claim for f in research.verified_facts if not f.source_urls]
        if uncited:
            checks.append(
                QualityCheckItem(
                    code="fact_citations",
                    passed=False,
                    message=f"{len(uncited)} verified fact(s) lack a source URL.",
                )
            )
        else:
            checks.append(
                QualityCheckItem(code="fact_citations", passed=True, message="All verified facts have source URLs.")
            )

        is_news = bool(topic and topic.category.lower() == "news")
        if is_news:
            publishers = _independent_publishers(research.citations)
            if len(publishers) < cfg.discovery.min_sources_for_news:
                checks.append(
                    QualityCheckItem(
                        code="news_min_sources",
                        passed=False,
                        message=(
                            f"News topic requires {cfg.discovery.min_sources_for_news} independent sources; "
                            f"found {len(publishers)} ({', '.join(sorted(publishers)) or 'none'})."
                        ),
                    )
                )
            else:
                checks.append(
                    QualityCheckItem(
                        code="news_min_sources",
                        passed=True,
                        message=f"News topic backed by {len(publishers)} independent sources.",
                    )
                )

    # 2. Similarity vs last 30 days
    if script is None:
        checks.append(QualityCheckItem(code="script_present", passed=False, message="Missing script artifact."))
    else:
        cutoff = datetime.now(timezone.utc) - timedelta(days=30)
        max_sim = 0.0
        closest_id = ""
        for other in job_store.list_jobs():
            if other.job_id == job_id or other.created_at < cutoff:
                continue
            other_path = job_store.artifact_path(other.job_id, StageName.SCRIPT)
            if not other_path.exists():
                continue
            try:
                other_script = json.loads(other_path.read_text(encoding="utf-8"))
                sim = jaccard_similarity(script.full_narration, str(other_script.get("full_narration", "")))
                if sim > max_sim:
                    max_sim = sim
                    closest_id = other.job_id
            except Exception:
                continue
        if max_sim >= similarity_threshold:
            checks.append(
                QualityCheckItem(
                    code="script_uniqueness_30d",
                    passed=False,
                    message=f"Script is too similar ({max_sim:.0%}) to job {closest_id} from the last 30 days.",
                )
            )
        else:
            checks.append(
                QualityCheckItem(
                    code="script_uniqueness_30d",
                    passed=True,
                    message=f"Script unique vs last 30 days (max similarity {max_sim:.0%}).",
                )
            )

    # 3. License tracking on voice + visuals
    missing_licenses: list[str] = []
    if voice is None or not voice.model_license.strip():
        missing_licenses.append("voice_model")
    if visuals is None:
        missing_licenses.append("visuals_bundle")
    else:
        for asset in visuals.scenes:
            if not asset.license.strip():
                missing_licenses.append(f"scene_{asset.scene_index}")
    if missing_licenses:
        checks.append(
            QualityCheckItem(
                code="asset_licenses",
                passed=False,
                message=f"Missing recorded license for: {', '.join(missing_licenses)}.",
            )
        )
    else:
        checks.append(QualityCheckItem(code="asset_licenses", passed=True, message="All assets have recorded licenses."))

    # 4. Audio silence / clipping check
    if voice is None:
        checks.append(QualityCheckItem(code="audio_quality", passed=False, message="Missing voice artifact."))
    else:
        ok, msg = check_wav_audio(Path(voice.audio_path))
        checks.append(QualityCheckItem(code="audio_quality", passed=ok, message=msg))

    # 5. Subtitles overflow check
    if subs is None or not subs.segments:
        checks.append(QualityCheckItem(code="subtitles_overflow", passed=False, message="Missing or empty subtitles."))
    else:
        overflowing = [s for s in subs.segments if len(s.text.strip()) > max_subtitle_chars]
        if overflowing:
            checks.append(
                QualityCheckItem(
                    code="subtitles_overflow",
                    passed=False,
                    message=f"{len(overflowing)} subtitle line(s) exceed {max_subtitle_chars} characters.",
                )
            )
        else:
            checks.append(
                QualityCheckItem(
                    code="subtitles_overflow",
                    passed=True,
                    message=f"All {len(subs.segments)} subtitle segments fit safe width.",
                )
            )

    # 6. Resolution & duration check
    if render is None or not Path(render.video_path).exists():
        checks.append(QualityCheckItem(code="render_specs", passed=False, message="Rendered video.mp4 not found."))
    else:
        res_ok = render.width == cfg.video.width and render.height == cfg.video.height
        min_d = 1.0 if allow_short_smoke else float(cfg.channel.min_duration_sec)
        max_d = float(cfg.channel.max_duration_sec)
        dur_ok = min_d <= render.duration_sec <= max_d
        if not res_ok or not dur_ok:
            checks.append(
                QualityCheckItem(
                    code="render_specs",
                    passed=False,
                    message=(
                        f"Video spec mismatch: {render.width}x{render.height} (expected {cfg.video.width}x{cfg.video.height}), "
                        f"duration {render.duration_sec:.1f}s (expected {min_d:.0f}-{max_d:.0f}s)."
                    ),
                )
            )
        else:
            checks.append(
                QualityCheckItem(
                    code="render_specs",
                    passed=True,
                    message=f"Video specs OK ({render.width}x{render.height}, {render.duration_sec:.1f}s).",
                )
            )

    # 7. Sensitivity check -> requires manual review
    if topic and topic.sensitivity_flags:
        checks.append(
            QualityCheckItem(
                code="sensitivity_review",
                passed=False,
                severity="review",
                message=f"Sensitive topic requires manual review: {', '.join(topic.sensitivity_flags)}.",
            )
        )
    else:
        checks.append(
            QualityCheckItem(code="sensitivity_review", passed=True, severity="review", message="No sensitivity flags.")
        )

    blocked = [c.message for c in checks if not c.passed and c.severity == "block"]
    reviews = [c.message for c in checks if not c.passed and c.severity == "review"]
    report = QualityReport(
        job_id=job_id,
        passed=len(blocked) == 0,
        blocked_reasons=blocked,
        manual_review_reasons=reviews,
        checks=checks,
    )

    out_path = job_store.job_dir(job_id) / "quality.json"
    out_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    state.extra["quality_passed"] = report.passed
    state.extra["quality_blocked_reasons"] = report.blocked_reasons
    state.extra["quality_manual_review_reasons"] = report.manual_review_reasons
    job_store.save_state(state)
    return report
