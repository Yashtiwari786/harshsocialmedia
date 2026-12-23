import zipfile
from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient

from content_factory.api import create_app
from content_factory.auth import AuthStore
from content_factory.config import AppConfig
from content_factory.models import (
    Language,
    ResearchReport,
    ScriptScene,
    SourceEvidence,
    StageName,
    TopicCandidate,
    VerifiedFact,
    VideoScript,
)
from content_factory.state import JobStore


def _build_test_client(tmp_path: Path):
    cfg = AppConfig()
    cfg.paths.runs_dir = str(tmp_path / "runs")
    cfg.paths.output_dir = str(tmp_path / "output")
    auth = AuthStore(tmp_path / "secrets" / "auth.json")
    auth.set_credentials("admin", "secret-pass-123")

    store = JobStore(cfg.paths.runs_dir)
    state = store.create("job_test_01", Language.EN, "tech", "dark-kinetic-a")
    topic = TopicCandidate(
        id="t1",
        title="Open Source AI Breakthrough",
        category="tech",
        sources=[SourceEvidence(title="AI News", url="https://example.com/ai", source_name="BBC")],
        sensitivity_flags=["financial_advice"],
        needs_manual_review=True,
    )
    report = ResearchReport(
        topic_id="t1",
        topic_title=topic.title,
        summary="Open source models keep improving locally.",
        verified_facts=[VerifiedFact(claim="Runs locally on consumer CPUs.", status="confirmed", source_urls=["https://example.com/ai"])],
        citations=topic.sources,
        model_used="qwen3:4b",
    )
    script = VideoScript(
        topic_id="t1",
        title="Local AI Is Here",
        language=Language.EN,
        template_id="dark-kinetic-a",
        hook_options=["Hook one", "Hook two", "Hook three"],
        scenes=[
            ScriptScene(index=1, label="hook", narration="Hook one", visual_prompt="ai", on_screen_text="LOCAL AI"),
            ScriptScene(index=2, label="fact", narration="It runs on your own PC.", visual_prompt="pc", on_screen_text="NO CLOUD"),
        ],
        full_narration="Hook one It runs on your own PC.",
        engagement_question="Would you run AI locally?",
        hashtags=["#shorts", "#ai"],
    )
    state.topic_id = topic.id
    state.topic_title = topic.title
    store.mark_completed(state, StageName.DISCOVER, topic)
    store.mark_completed(state, StageName.RESEARCH, report)
    store.mark_completed(state, StageName.SCRIPT, script)

    out_dir = Path(cfg.paths.output_dir) / "job_test_01"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "video.mp4").write_bytes(b"fake-mp4-bytes-for-api-test")
    (out_dir / "cover.png").write_bytes(b"fake-png-bytes")
    (out_dir / "subtitles.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nHi\n", encoding="utf-8")

    app = create_app(config=cfg, auth_store=auth)
    return TestClient(app)


def test_auth_required_and_login(tmp_path: Path):
    client = _build_test_client(tmp_path)
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/jobs").status_code == 401
    assert client.post("/api/auth/login", json={"username": "admin", "password": "wrong"}).status_code == 401

    res = client.post("/api/auth/login", json={"username": "admin", "password": "secret-pass-123"})
    assert res.status_code == 200
    assert client.get("/api/auth/me").json()["username"] == "admin"


def test_jobs_edit_approve_media_and_zip(tmp_path: Path):
    client = _build_test_client(tmp_path)
    client.post("/api/auth/login", json={"username": "admin", "password": "secret-pass-123"})

    stats = client.get("/api/stats").json()
    assert stats["total_jobs"] == 1
    assert stats["videos_rendered"] == 1
    assert stats["awaiting_approval"] == 1

    jobs = client.get("/api/jobs").json()["jobs"]
    assert len(jobs) == 1
    assert jobs[0]["needs_manual_review"] is True
    assert "financial_advice" in jobs[0]["sensitivity_flags"]

    # Edit script: switch hook to index 1 + add my take
    edit = client.put(
        "/api/jobs/job_test_01/script",
        json={"title": "Updated Title", "selected_hook_index": 1, "user_take": "Privacy matters."},
    )
    assert edit.status_code == 200
    assert edit.json()["script"]["title"] == "Updated Title"
    assert edit.json()["script"]["scenes"][0]["narration"] == "Hook two"
    assert "Privacy matters." in edit.json()["script"]["full_narration"]

    # Approve job
    appr = client.post("/api/jobs/job_test_01/approve", json={"note": "Looks great"})
    assert appr.status_code == 200
    assert appr.json()["approval_status"] == "approved"
    assert client.get("/api/stats").json()["approved"] == 1

    # Stream video & SRT
    assert client.get("/api/jobs/job_test_01/media/video").status_code == 200
    assert client.get("/api/jobs/job_test_01/media/srt").status_code == 200

    # Download daily ZIP
    zip_res = client.get("/api/export/daily-zip")
    assert zip_res.status_code == 200
    with zipfile.ZipFile(BytesIO(zip_res.content)) as zf:
        names = zf.namelist()
        assert "job_test_01/video.mp4" in names
        assert "PUBLISHING_CHECKLIST.txt" in names
