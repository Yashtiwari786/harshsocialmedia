"""Official YouTube Data API v3 resumable uploader (OAuth 2.0).

Platform rules handled (v1.1 Section 15):
- Uploads from an unaudited Google Cloud API project stay PRIVATE until Google audit passes.
- Supports `status.containsSyntheticMedia` flag for altered/synthetic content disclosure.
- Uses official resumable upload endpoint; never uses browser automation or fake success.
"""

from __future__ import annotations

from typing import Any

import httpx

from content_factory.publishers.base import PlatformStatus, PublishRecord, PublishRequest

YOUTUBE_UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
UNAUDITED_WARNING = (
    "YouTube API uploads from an unaudited project are locked to PRIVATE until Google audit passes. "
    "Complete the YouTube API Services Audit or upload manually if you need immediate public visibility."
)


def build_youtube_metadata(req: PublishRequest, project_audited: bool = False) -> dict[str, Any]:
    privacy = req.youtube_privacy_status if project_audited else "private"
    tags = [h.lstrip("#") for h in req.hashtags if h.strip()][:15]
    return {
        "snippet": {
            "title": req.title[:100],
            "description": f"{req.description}\n\n{' '.join(req.hashtags)}".strip()[:5000],
            "tags": tags,
            "categoryId": "22",  # People & Blogs (general/multi-niche)
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": bool(req.contains_synthetic_media),
        },
    }


def upload_youtube_short(req: PublishRequest, creds: dict[str, Any] | None) -> PublishRecord:
    if not creds or not creds.get("access_token"):
        return PublishRecord(
            platform="youtube",
            status=PlatformStatus.NOT_CONFIGURED,
            error="YouTube OAuth access_token is not configured.",
            warning=UNAUDITED_WARNING,
        )
    if not req.video_path.exists():
        return PublishRecord(
            platform="youtube",
            status=PlatformStatus.FAILED,
            error=f"Video file missing: {req.video_path}",
            attempts=1,
        )

    audited = bool(creds.get("project_audited", False))
    metadata = build_youtube_metadata(req, project_audited=audited)
    file_bytes = req.video_path.read_bytes()
    headers = {
        "Authorization": f"Bearer {creds['access_token']}",
        "X-Upload-Content-Length": str(len(file_bytes)),
        "X-Upload-Content-Type": "video/mp4",
    }

    try:
        with httpx.Client(timeout=120.0) as client:
            init_res = client.post(
                YOUTUBE_UPLOAD_URL,
                params={"uploadType": "resumable", "part": "snippet,status"},
                headers=headers,
                json=metadata,
            )
            if init_res.status_code not in (200, 201):
                return PublishRecord(
                    platform="youtube",
                    status=PlatformStatus.FAILED,
                    error=f"YouTube init failed (HTTP {init_res.status_code}): {init_res.text[:300]}",
                    warning=None if audited else UNAUDITED_WARNING,
                    attempts=1,
                )
            upload_url = init_res.headers.get("Location")
            if not upload_url:
                return PublishRecord(
                    platform="youtube",
                    status=PlatformStatus.FAILED,
                    error="YouTube resumable init did not return a Location header.",
                    attempts=1,
                )

            put_res = client.put(
                upload_url,
                headers={"Content-Type": "video/mp4", "Content-Length": str(len(file_bytes))},
                content=file_bytes,
            )
            if put_res.status_code not in (200, 201):
                return PublishRecord(
                    platform="youtube",
                    status=PlatformStatus.FAILED,
                    error=f"YouTube binary upload failed (HTTP {put_res.status_code}): {put_res.text[:300]}",
                    attempts=1,
                )

            data = put_res.json()
            video_id = data.get("id")
            if not video_id:
                return PublishRecord(
                    platform="youtube",
                    status=PlatformStatus.FAILED,
                    error="YouTube response did not contain a confirmed video ID.",
                    attempts=1,
                )
            return PublishRecord(
                platform="youtube",
                status=PlatformStatus.PUBLISHED,
                post_id=video_id,
                post_url=f"https://youtube.com/shorts/{video_id}",
                warning=None if audited else UNAUDITED_WARNING,
                attempts=1,
            )
    except httpx.HTTPError as exc:
        return PublishRecord(
            platform="youtube",
            status=PlatformStatus.FAILED,
            error=f"YouTube HTTP error: {exc}",
            attempts=1,
        )
