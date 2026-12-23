"""Official Meta Graph API uploader for Instagram Reels (Professional account).

Platform rules handled (v1.1 Section 15):
- Professional (Business/Creator) Instagram account only.
- Uses official resumable upload (`upload_type=resumable`) so local MP4 files need NO public URL.
- Checks daily content publishing limit before uploading and warns if near/at quota.
"""

from __future__ import annotations

from typing import Any

import httpx

from content_factory.publishers.base import PlatformStatus, PublishRecord, PublishRequest

GRAPH_BASE = "https://graph.facebook.com/v21.0"


def check_ig_publishing_limit(client: httpx.Client, ig_user_id: str, token: str) -> tuple[bool, str | None]:
    """Return (can_publish, warning_or_error)."""
    res = client.get(
        f"{GRAPH_BASE}/{ig_user_id}/content_publishing_limit",
        params={"fields": "config,quota_usage", "access_token": token},
    )
    if res.status_code != 200:
        return True, f"Could not check Instagram publishing quota (HTTP {res.status_code})."
    data = res.json().get("data", [])
    if not data:
        return True, None
    entry = data[0]
    used = int(entry.get("quota_usage", 0))
    total = int(entry.get("config", {}).get("quota_total", 25))
    if used >= total:
        return False, f"Instagram publishing quota exhausted ({used}/{total} used in 24h)."
    if total - used <= 2:
        return True, f"Instagram quota nearly full ({used}/{total} used in 24h)."
    return True, None


def upload_instagram_reel(req: PublishRequest, creds: dict[str, Any] | None) -> PublishRecord:
    if not creds or not creds.get("access_token") or not creds.get("ig_user_id"):
        return PublishRecord(
            platform="instagram",
            status=PlatformStatus.NOT_CONFIGURED,
            error="Instagram Professional `ig_user_id` and `access_token` are not configured.",
        )
    if not req.video_path.exists():
        return PublishRecord(
            platform="instagram",
            status=PlatformStatus.FAILED,
            error=f"Video file missing: {req.video_path}",
            attempts=1,
        )

    ig_user_id = str(creds["ig_user_id"]).strip()
    token = str(creds["access_token"]).strip()
    caption = f"{req.title}\n\n{req.description}\n{' '.join(req.hashtags)}".strip()[:2200]
    file_bytes = req.video_path.read_bytes()

    try:
        with httpx.Client(timeout=120.0) as client:
            can_pub, quota_msg = check_ig_publishing_limit(client, ig_user_id, token)
            if not can_pub:
                return PublishRecord(
                    platform="instagram",
                    status=PlatformStatus.FAILED,
                    error=quota_msg,
                    attempts=1,
                )

            # Step 1: create resumable Reel container
            init_res = client.post(
                f"{GRAPH_BASE}/{ig_user_id}/media",
                data={
                    "media_type": "REELS",
                    "upload_type": "resumable",
                    "caption": caption,
                    "access_token": token,
                },
            )
            if init_res.status_code != 200:
                return PublishRecord(
                    platform="instagram",
                    status=PlatformStatus.FAILED,
                    error=f"Instagram container create failed (HTTP {init_res.status_code}): {init_res.text[:300]}",
                    attempts=1,
                )
            init_data = init_res.json()
            creation_id = init_data.get("id")
            uri = init_data.get("uri")
            if not creation_id or not uri:
                return PublishRecord(
                    platform="instagram",
                    status=PlatformStatus.FAILED,
                    error="Instagram resumable init missing `id` or `uri`.",
                    attempts=1,
                )

            # Step 2: upload local MP4 bytes directly (no public URL needed)
            up_res = client.post(
                uri,
                headers={
                    "Authorization": f"OAuth {token}",
                    "offset": "0",
                    "file_size": str(len(file_bytes)),
                },
                content=file_bytes,
            )
            if up_res.status_code not in (200, 201):
                return PublishRecord(
                    platform="instagram",
                    status=PlatformStatus.FAILED,
                    error=f"Instagram binary upload failed (HTTP {up_res.status_code}): {up_res.text[:300]}",
                    attempts=1,
                )

            # Step 3: publish container
            pub_res = client.post(
                f"{GRAPH_BASE}/{ig_user_id}/media_publish",
                data={"creation_id": creation_id, "access_token": token},
            )
            if pub_res.status_code != 200:
                return PublishRecord(
                    platform="instagram",
                    status=PlatformStatus.FAILED,
                    error=f"Instagram publish failed (HTTP {pub_res.status_code}): {pub_res.text[:300]}",
                    warning=quota_msg,
                    attempts=1,
                )
            pub_id = pub_res.json().get("id")
            if not pub_id:
                return PublishRecord(
                    platform="instagram",
                    status=PlatformStatus.FAILED,
                    error="Instagram did not return a confirmed media ID.",
                    attempts=1,
                )

            return PublishRecord(
                platform="instagram",
                status=PlatformStatus.PUBLISHED,
                post_id=str(pub_id),
                post_url=None,
                warning=quota_msg,
                attempts=1,
            )
    except httpx.HTTPError as exc:
        return PublishRecord(
            platform="instagram",
            status=PlatformStatus.FAILED,
            error=f"Instagram HTTP error: {exc}",
            attempts=1,
        )
