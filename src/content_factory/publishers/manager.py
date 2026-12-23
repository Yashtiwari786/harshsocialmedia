"""PublishManager orchestrating One-Click Approve & Upload (v1.1 Section 14).

Guarantees:
- NEVER publishes a video that has not been approved.
- Stores platform post IDs per job so nothing is ever posted twice.
- Retries only failed/unposted platforms.
- Never reports success unless confirmed by the official platform API.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from content_factory.config import AppConfig
from content_factory.models import RenderResult, StageName, VideoScript
from content_factory.publishers.base import PlatformName, PlatformStatus, PublishRecord, PublishRequest
from content_factory.publishers.facebook import upload_facebook_reel
from content_factory.publishers.instagram import upload_instagram_reel
from content_factory.publishers.youtube import UNAUDITED_WARNING, upload_youtube_short
from content_factory.secrets_vault import TokenVault
from content_factory.state import JobStore

ALL_PLATFORMS: tuple[PlatformName, ...] = ("youtube", "facebook", "instagram")

UploaderFn = Callable[[PublishRequest, dict[str, Any] | None], PublishRecord]

DEFAULT_UPLOADERS: dict[PlatformName, UploaderFn] = {
    "youtube": upload_youtube_short,
    "facebook": upload_facebook_reel,
    "instagram": upload_instagram_reel,
}


def build_publish_request(
    store: JobStore,
    cfg: AppConfig,
    job_id: str,
    contains_synthetic_media: bool = True,
    youtube_privacy_status: str = "private",
) -> PublishRequest:
    script = store.load_artifact(job_id, StageName.SCRIPT, VideoScript)
    render = store.load_artifact(job_id, StageName.RENDER, RenderResult)
    video_path = Path(render.video_path)
    if not video_path.exists():
        video_path = Path(cfg.paths.output_dir) / job_id / "video.mp4"
    return PublishRequest(
        job_id=job_id,
        video_path=video_path,
        title=script.title,
        description=script.description,
        hashtags=script.hashtags,
        duration_sec=render.duration_sec,
        contains_synthetic_media=contains_synthetic_media,
        youtube_privacy_status=youtube_privacy_status,  # type: ignore[arg-type]
    )


def publish_job(
    job_id: str,
    cfg: AppConfig,
    store: JobStore | None = None,
    vault: TokenVault | None = None,
    platforms: list[PlatformName] | None = None,
    contains_synthetic_media: bool = True,
    youtube_privacy_status: str = "private",
    uploaders: dict[PlatformName, UploaderFn] | None = None,
) -> dict[str, dict[str, Any]]:
    """Publish an APPROVED job to selected platforms, skipping already-published ones."""
    job_store = store or JobStore(cfg.paths.runs_dir)
    token_vault = vault or TokenVault()
    state = job_store.load_state(job_id)

    if state.extra.get("approval_status") != "approved":
        raise PermissionError(
            f"Refusing to publish job '{job_id}': approval_status is '{state.extra.get('approval_status', 'pending')}', not 'approved'."
        )

    req = build_publish_request(
        job_store,
        cfg,
        job_id,
        contains_synthetic_media=contains_synthetic_media,
        youtube_privacy_status=youtube_privacy_status,
    )
    chosen: list[PlatformName] = platforms or list(ALL_PLATFORMS)
    dispatch = uploaders or DEFAULT_UPLOADERS
    records: dict[str, dict[str, Any]] = dict(state.extra.get("publish_records", {}))

    for plat in chosen:
        existing = records.get(plat)
        # Never post twice to a platform that already has a confirmed post ID
        if existing and existing.get("status") == PlatformStatus.PUBLISHED.value and existing.get("post_id"):
            continue

        creds = token_vault.get_platform(plat)
        uploader = dispatch[plat]
        rec = uploader(req, creds)
        prev_attempts = int((existing or {}).get("attempts", 0))
        rec.attempts = prev_attempts + 1
        records[plat] = rec.model_dump(mode="json")

    state.extra["publish_records"] = records
    job_store.save_state(state)
    return records


def retry_failed_platform(
    job_id: str,
    platform: PlatformName,
    cfg: AppConfig,
    store: JobStore | None = None,
    vault: TokenVault | None = None,
    contains_synthetic_media: bool = True,
    uploaders: dict[PlatformName, UploaderFn] | None = None,
) -> dict[str, dict[str, Any]]:
    """Retry ONLY the specified failed platform for an already-approved job."""
    return publish_job(
        job_id=job_id,
        cfg=cfg,
        store=store,
        vault=vault,
        platforms=[platform],
        contains_synthetic_media=contains_synthetic_media,
        uploaders=uploaders,
    )


def get_platform_overview(vault: TokenVault | None = None) -> dict[str, Any]:
    tv = vault or TokenVault()
    statuses = {p: tv.token_status(p) for p in ALL_PLATFORMS}
    return {
        "platforms": statuses,
        "youtube_audit_warning": UNAUDITED_WARNING,
    }
