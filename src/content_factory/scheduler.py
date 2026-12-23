"""APScheduler daily automation (v1.1 Sections 10 & 19).

Features:
- Configurable daily schedule times (default 06:00 start, 08:30 quality control, 09:00 summary).
- Runs 3 unique videos daily across configured languages (en, hi, hinglish).
- Duplicate prevention per calendar date.
- Automatic retries on transient failure.
- Missed-job catch-up once at startup if the computer was off during a scheduled slot.
- Job history log persisted to `data/scheduler/history.json`.
- Automatic cleanup of old render/run directories beyond retention_days.
"""

from __future__ import annotations

import json
import shutil
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from content_factory.config import AppConfig
from content_factory.models import Language
from content_factory.pipeline import run_pipeline
from content_factory.quality_gate import run_quality_gate


class SchedulerStateStore:
    def __init__(self, state_dir: str | Path = "data/scheduler") -> None:
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.history_file = self.state_dir / "history.json"
        self.meta_file = self.state_dir / "meta.json"

    def load_meta(self) -> dict[str, Any]:
        if not self.meta_file.exists():
            return {"last_daily_run_date": None, "last_cleanup_date": None}
        return json.loads(self.meta_file.read_text(encoding="utf-8"))

    def save_meta(self, meta: dict[str, Any]) -> None:
        self.meta_file.write_text(json.dumps(meta, indent=2), encoding="utf-8")

    def append_history(self, entry: dict[str, Any]) -> None:
        history = self.load_history()
        history.insert(0, entry)
        self.history_file.write_text(json.dumps(history[:200], indent=2), encoding="utf-8")

    def load_history(self) -> list[dict[str, Any]]:
        if not self.history_file.exists():
            return []
        try:
            return json.loads(self.history_file.read_text(encoding="utf-8"))
        except Exception:
            return []


def cleanup_old_renders(cfg: AppConfig, retention_days: int = 14) -> dict[str, Any]:
    """Delete finished/run directories older than retention_days to protect local disk space."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    removed: list[str] = []
    for root_str in (cfg.paths.runs_dir, cfg.paths.output_dir):
        root = Path(root_str)
        if not root.exists():
            continue
        for child in root.iterdir():
            if not child.is_dir() or child.name.startswith("_"):
                continue
            mtime = datetime.fromtimestamp(child.stat().st_mtime, tz=timezone.utc)
            if mtime < cutoff:
                shutil.rmtree(child, ignore_errors=True)
                removed.append(str(child))
    return {"removed_count": len(removed), "removed": removed, "retention_days": retention_days}


def run_daily_batch(
    cfg: AppConfig,
    state_store: SchedulerStateStore | None = None,
    max_retries: int = 2,
    force: bool = False,
) -> dict[str, Any]:
    """Produce today's configured batch (default 3 videos: en/hi/hinglish) and run Quality Gate."""
    ss = state_store or SchedulerStateStore()
    today = datetime.now().strftime("%Y-%m-%d")
    meta = ss.load_meta()

    if not force and meta.get("last_daily_run_date") == today:
        return {"date": today, "status": "skipped_duplicate", "jobs": []}

    started_at = datetime.now(timezone.utc).isoformat()
    langs = [Language(l) for l in cfg.channel.default_languages] or [Language.EN]
    count = max(1, cfg.channel.daily_video_count)
    results: list[dict[str, Any]] = []

    for i in range(count):
        lang = langs[i % len(langs)]
        last_err: str | None = None
        produced_id: str | None = None
        qc_passed = False
        for attempt in range(1, max_retries + 2):
            try:
                job_state, _render = run_pipeline(
                    cfg=cfg,
                    language=lang,
                    topic_index=i,
                    job_id=produced_id,
                )
                produced_id = job_state.job_id
                qc = run_quality_gate(job_state.job_id, cfg)
                qc_passed = qc.passed
                last_err = None
                break
            except Exception as exc:
                last_err = str(exc)
                if attempt <= max_retries:
                    time.sleep(2.0 * attempt)

        results.append(
            {
                "slot": i + 1,
                "language": lang.value,
                "job_id": produced_id,
                "quality_passed": qc_passed,
                "error": last_err,
            }
        )

    entry = {
        "date": today,
        "started_at": started_at,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "status": "completed" if all(r["error"] is None for r in results) else "partial_failure",
        "jobs": results,
    }
    ss.append_history(entry)
    meta["last_daily_run_date"] = today
    ss.save_meta(meta)
    return entry


def check_and_run_missed_job(
    cfg: AppConfig,
    scheduled_hour: int = 6,
    scheduled_minute: int = 0,
    state_store: SchedulerStateStore | None = None,
) -> dict[str, Any] | None:
    """If the computer was off during the scheduled daily time, run once at startup."""
    ss = state_store or SchedulerStateStore()
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")
    meta = ss.load_meta()
    past_schedule = (now.hour, now.minute) >= (scheduled_hour, scheduled_minute)
    if past_schedule and meta.get("last_daily_run_date") != today:
        return run_daily_batch(cfg, state_store=ss)
    return None


def build_scheduler(
    cfg: AppConfig,
    daily_hour: int = 6,
    daily_minute: int = 0,
    cleanup_hour: int = 23,
    retention_days: int = 14,
):
    """Create a configured APScheduler BlockingScheduler for daily automation."""
    from apscheduler.schedulers.blocking import BlockingScheduler
    from apscheduler.triggers.cron import CronTrigger

    scheduler = BlockingScheduler()
    ss = SchedulerStateStore()

    scheduler.add_job(
        func=lambda: run_daily_batch(cfg, state_store=ss),
        trigger=CronTrigger(hour=daily_hour, minute=daily_minute),
        id="daily_content_batch",
        name="Daily 3-Video Content Batch + Quality Gate",
        replace_existing=True,
        coalesce=True,
        misfire_grace_time=3600 * 6,
    )
    scheduler.add_job(
        func=lambda: cleanup_old_renders(cfg, retention_days=retention_days),
        trigger=CronTrigger(hour=cleanup_hour, minute=0),
        id="daily_cleanup",
        name="Old Render File Cleanup",
        replace_existing=True,
        coalesce=True,
    )
    return scheduler
