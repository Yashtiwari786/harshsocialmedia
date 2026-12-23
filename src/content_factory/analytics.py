"""Analytics & Learning Loop (v1.1 Section 18).

Stores real post-publish metrics (views, watch time, retention, likes, shares)
and compares performance by topic category, hook style, duration bucket, and posting hour.
Produces ranking suggestions for the user to approve — never silently edits config.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class PostMetric(BaseModel):
    job_id: str
    platform: str  # youtube | facebook | instagram
    post_id: str
    topic_category: str = "general"
    hook_label: str = "hook_1"
    duration_sec: float = 45.0
    posting_hour: int = Field(default=9, ge=0, le=23)
    views: int = Field(default=0, ge=0)
    watch_time_sec: float = Field(default=0.0, ge=0.0)
    retention_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    likes: int = Field(default=0, ge=0)
    shares: int = Field(default=0, ge=0)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


def _duration_bucket(sec: float) -> str:
    if sec < 40:
        return "short_35_39s"
    if sec <= 50:
        return "medium_40_50s"
    return "long_51_60s"


class AnalyticsStore:
    def __init__(self, metrics_file: str | Path = "data/analytics/metrics.json") -> None:
        self.metrics_file = Path(metrics_file)
        self.metrics_file.parent.mkdir(parents=True, exist_ok=True)

    def load_all(self) -> list[PostMetric]:
        if not self.metrics_file.exists():
            return []
        raw = json.loads(self.metrics_file.read_text(encoding="utf-8"))
        return [PostMetric.model_validate(item) for item in raw]

    def record(self, metric: PostMetric) -> None:
        items = self.load_all()
        # Update existing record for same (platform, post_id) instead of duplicating
        items = [m for m in items if not (m.platform == metric.platform and m.post_id == metric.post_id)]
        items.append(metric)
        self.metrics_file.write_text(
            json.dumps([m.model_dump(mode="json") for m in items], indent=2),
            encoding="utf-8",
        )

    def summarize(self) -> dict[str, Any]:
        items = self.load_all()
        if not items:
            return {
                "total_posts": 0,
                "by_category": {},
                "by_hook": {},
                "by_duration": {},
                "by_posting_hour": {},
                "suggestions": ["Publish videos and record metrics to unlock ranking suggestions."],
            }

        def _group_avg(key_fn) -> dict[str, dict[str, float]]:
            buckets: dict[str, list[PostMetric]] = defaultdict(list)
            for m in items:
                buckets[str(key_fn(m))].append(m)
            out: dict[str, dict[str, float]] = {}
            for k, vals in buckets.items():
                n = float(len(vals))
                out[k] = {
                    "posts": int(n),
                    "avg_views": round(sum(v.views for v in vals) / n, 1),
                    "avg_retention_pct": round(sum(v.retention_pct for v in vals) / n, 1),
                    "avg_likes": round(sum(v.likes for v in vals) / n, 1),
                    "avg_shares": round(sum(v.shares for v in vals) / n, 1),
                }
            return out

        by_cat = _group_avg(lambda m: m.topic_category)
        by_hook = _group_avg(lambda m: m.hook_label)
        by_dur = _group_avg(lambda m: _duration_bucket(m.duration_sec))
        by_hour = _group_avg(lambda m: f"{m.posting_hour:02d}:00")

        suggestions: list[str] = []
        best_cat = max(by_cat.items(), key=lambda kv: kv[1]["avg_views"])
        suggestions.append(
            f"Top topic category: '{best_cat[0]}' ({best_cat[1]['avg_views']} avg views). "
            "Approve boosting its relevance weight in config/default.yaml?"
        )
        best_hook = max(by_hook.items(), key=lambda kv: kv[1]["avg_retention_pct"])
        suggestions.append(
            f"Best hook style: '{best_hook[0]}' ({best_hook[1]['avg_retention_pct']}% avg retention)."
        )
        best_dur = max(by_dur.items(), key=lambda kv: kv[1]["avg_retention_pct"])
        suggestions.append(
            f"Best duration bucket: '{best_dur[0]}' ({best_dur[1]['avg_retention_pct']}% avg retention)."
        )
        best_hour = max(by_hour.items(), key=lambda kv: kv[1]["avg_views"])
        suggestions.append(
            f"Best posting hour: {best_hour[0]} ({best_hour[1]['avg_views']} avg views)."
        )

        return {
            "total_posts": len(items),
            "by_category": by_cat,
            "by_hook": by_hook,
            "by_duration": by_dur,
            "by_posting_hour": by_hour,
            "suggestions": suggestions,
        }
