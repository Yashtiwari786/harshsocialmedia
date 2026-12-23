"""Official Meta Graph API uploader for Facebook Page Reels.

Platform rules handled (v1.1 Section 15):
- Facebook Pages only (requires `page_id` + Page `access_token`).
- Reels must be between 3 and 90 seconds long.
- Uses official 3-step resumable upload (start -> binary upload -> finish).
"""

from __future__ import annotations

from typing import Any

import httpx

from content_factory.publishers.base import PlatformStatus, PublishRecord, PublishRequest

GRAPH_BASE = "https://graph.facebook.com/v21.0"


def upload_facebook_reel(req: PublishRequest, creds: dict[str, Any] | None) -> PublishRecord:
    if not creds or not creds.get("access_token") or not creds.get("page_id"):
        return PublishRecord(
            platform="facebook",
            status=PlatformStatus.NOT_CONFIGURED,
            error="Facebook Page `page_id` and `access_token` are not configured.",
        )
    if not req.video_path.exists():
        return PublishRecord(
            platform="facebook",
            status=PlatformStatus.FAILED,
            error=f"Video file missing: {req.video_path}",
            attempts=1,
        )
    if not (3.0 <= req.duration_sec <= 90.0):
        return PublishRecord(
            platform="facebook",
            status=PlatformStatus.FAILED,
            error=f"Facebook Reels must be 3-90 seconds (got {req.duration_sec:.1f}s).",
            attempts=1,
        )

    page_id = str(creds["page_id"]).strip()
    token = str(creds["access_token"]).strip()
    endpoint = f"{GRAPH_BASE}/{page_id}/video_reels"
    file_bytes = req.video_path.read_bytes()
    caption = f"{req.title}\n\n{req.description}\n{' '.join(req.hashtags)}".strip()

    try:
        with httpx.Client(timeout=120.0) as client:
            # Step 1: start upload session
            start_res = client.post(
                endpoint,
                data={"upload_phase": "start", "access_token": token},
            )
            if start_res.status_code != 200:
                return PublishRecord(
                    platform="facebook",
                    status=PlatformStatus.FAILED,
                    error=f"Facebook start phase failed (HTTP {start_res.status_code}): {start_res.text[:300]}",
                    attempts=1,
                )
            start_data = start_res.json()
            video_id = start_data.get("video_id")
            upload_url = start_data.get("upload_url")
            if not video_id or not upload_url:
                return PublishRecord(
                    platform="facebook",
                    status=PlatformStatus.FAILED,
                    error="Facebook start response missing video_id or upload_url.",
                    attempts=1,
                )

            # Step 2: upload binary bytes to rupload URL
            up_res = client.post(
                upload_url,
                headers={
                    "Authorization": f"OAuth {token}",
                    "offset": "0",
                    "file_size": str(len(file_bytes)),
                },
                content=file_bytes,
            )
            if up_res.status_code not in (200, 201):
                return PublishRecord(
                    platform="facebook",
                    status=PlatformStatus.FAILED,
                    error=f"Facebook binary upload failed (HTTP {up_res.status_code}): {up_res.text[:300]}",
                    attempts=1,
                )

            # Step 3: finish & publish
            fin_res = client.post(
                endpoint,
                data={
                    "access_token": token,
                    "video_id": video_id,
                    "upload_phase": "finish",
                    "video_state": "PUBLISHED",
                    "description": caption,
                },
            )
            if fin_res.status_code != 200:
                return PublishRecord(
                    platform="facebook",
                    status=PlatformStatus.FAILED,
                    error=f"Facebook finish phase failed (HTTP {fin_res.status_code}): {fin_res.text[:300]}",
                    attempts=1,
                )
            fin_data = fin_res.json()
            if not fin_data.get("success", False):
                return PublishRecord(
                    platform="facebook",
                    status=PlatformStatus.FAILED,
                    error=f"Facebook did not confirm publication: {fin_data}",
                    attempts=1,
                )

            return PublishRecord(
                platform="facebook",
                status=PlatformStatus.PUBLISHED,
                post_id=str(video_id),
                post_url=f"https://www.facebook.com/reel/{video_id}",
                attempts=1,
            )
    except httpx.HTTPError as exc:
        return PublishRecord(
            platform="facebook",
            status=PlatformStatus.FAILED,
            error=f"Facebook HTTP error: {exc}",
            attempts=1,
        )
