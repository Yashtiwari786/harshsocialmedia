from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from content_factory.config import AppConfig
from content_factory.models import Language, RenderResult, ScriptScene, StageName, VideoScript
from content_factory.publishers.base import PlatformStatus, PublishRecord, PublishRequest
from content_factory.publishers.facebook import upload_facebook_reel
from content_factory.publishers.manager import publish_job, retry_failed_platform
from content_factory.publishers.youtube import build_youtube_metadata
from content_factory.secrets_vault import TokenVault
from content_factory.state import JobStore


def test_encrypted_vault_and_expiry_warnings(tmp_path: Path):
    vault_file = tmp_path / "oauth.enc"
    key_file = tmp_path / "vault.key"
    vault = TokenVault(vault_path=vault_file, key_path=key_file)

    soon = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    vault.set_platform("youtube", {"access_token": "super-secret-token-xyz", "expires_at": soon})

    # Verify stored bytes are encrypted (plaintext secret never appears on disk)
    assert b"super-secret-token-xyz" not in vault_file.read_bytes()

    creds = vault.get_platform("youtube")
    assert creds is not None
    assert creds["access_token"] == "super-secret-token-xyz"

    status = vault.token_status("youtube", warn_days=7)
    assert status["configured"] is True
    assert status["expired"] is False
    assert "expires soon" in status["warning"]

    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    vault.set_platform("instagram", {"access_token": "expired-tok", "expires_at": past})
    ig_status = vault.token_status("instagram")
    assert ig_status["expired"] is True


def test_youtube_unaudited_locked_private_and_synthetic_flag(tmp_path: Path):
    req = PublishRequest(
        job_id="j1",
        video_path=tmp_path / "v.mp4",
        title="Test Short",
        description="Desc",
        hashtags=["#shorts", "#ai"],
        duration_sec=45.0,
        contains_synthetic_media=True,
        youtube_privacy_status="public",
    )
    meta_unaudited = build_youtube_metadata(req, project_audited=False)
    assert meta_unaudited["status"]["privacyStatus"] == "private"
    assert meta_unaudited["status"]["containsSyntheticMedia"] is True

    meta_audited = build_youtube_metadata(req, project_audited=True)
    assert meta_audited["status"]["privacyStatus"] == "public"


def test_facebook_duration_rule(tmp_path: Path):
    mp4 = tmp_path / "short.mp4"
    mp4.write_bytes(b"mp4")
    req = PublishRequest(job_id="j1", video_path=mp4, title="Too short", duration_sec=2.0)
    rec = upload_facebook_reel(req, {"access_token": "tok", "page_id": "123"})
    assert rec.status == PlatformStatus.FAILED
    assert "3-90 seconds" in (rec.error or "")


def test_publish_manager_approval_gate_dedup_and_retry(tmp_path: Path):
    cfg = AppConfig()
    cfg.paths.runs_dir = str(tmp_path / "runs")
    cfg.paths.output_dir = str(tmp_path / "output")
    store = JobStore(cfg.paths.runs_dir)
    vault = TokenVault(tmp_path / "oauth.enc", tmp_path / "vault.key")
    vault.set_platform("youtube", {"access_token": "yt"})
    vault.set_platform("facebook", {"access_token": "fb", "page_id": "1"})
    vault.set_platform("instagram", {"access_token": "ig", "ig_user_id": "2"})

    state = store.create("pub_job", Language.EN, "tech", "dark-kinetic-a")
    mp4 = tmp_path / "video.mp4"
    mp4.write_bytes(b"video")
    script = VideoScript(
        topic_id="t1",
        title="Publish Test",
        language=Language.EN,
        template_id="dark-kinetic-a",
        scenes=[ScriptScene(index=1, label="hook", narration="Hello", visual_prompt="hi")],
    )
    render = RenderResult(
        video_path=str(mp4),
        cover_path=str(tmp_path / "c.png"),
        srt_path=str(tmp_path / "s.srt"),
        ass_path=str(tmp_path / "s.ass"),
        metadata_path=str(tmp_path / "m.json"),
        duration_sec=42.0,
    )
    store.mark_completed(state, StageName.SCRIPT, script)
    store.mark_completed(state, StageName.RENDER, render)

    # 1. Must REFUSE when not approved
    with pytest.raises(PermissionError):
        publish_job("pub_job", cfg, store=store, vault=vault)

    # 2. Approve & publish — simulate YT published, FB failed, IG published
    state.extra["approval_status"] = "approved"
    store.save_state(state)
    calls: list[str] = []

    def fake_yt(req, creds):
        calls.append("youtube")
        return PublishRecord(platform="youtube", status=PlatformStatus.PUBLISHED, post_id="yt_123")

    def fake_fb_fail(req, creds):
        calls.append("facebook")
        return PublishRecord(platform="facebook", status=PlatformStatus.FAILED, error="Temp 500")

    def fake_ig(req, creds):
        calls.append("instagram")
        return PublishRecord(platform="instagram", status=PlatformStatus.PUBLISHED, post_id="ig_456")

    recs = publish_job(
        "pub_job",
        cfg,
        store=store,
        vault=vault,
        uploaders={"youtube": fake_yt, "facebook": fake_fb_fail, "instagram": fake_ig},
    )
    assert recs["youtube"]["post_id"] == "yt_123"
    assert recs["facebook"]["status"] == "failed"
    assert recs["instagram"]["post_id"] == "ig_456"
    assert calls == ["youtube", "facebook", "instagram"]

    # 3. Retry ONLY Facebook — YT and IG must NOT be called again
    calls.clear()

    def fake_fb_ok(req, creds):
        calls.append("facebook")
        return PublishRecord(platform="facebook", status=PlatformStatus.PUBLISHED, post_id="fb_789")

    recs2 = retry_failed_platform(
        "pub_job",
        "facebook",
        cfg,
        store=store,
        vault=vault,
        uploaders={"youtube": fake_yt, "facebook": fake_fb_ok, "instagram": fake_ig},
    )
    assert calls == ["facebook"]
    assert recs2["facebook"]["status"] == "published"
    assert recs2["facebook"]["post_id"] == "fb_789"
    assert recs2["facebook"]["attempts"] == 2
