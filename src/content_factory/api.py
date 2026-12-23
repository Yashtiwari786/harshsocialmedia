"""FastAPI backend for the Free AI Faceless Content Factory Dashboard (Phase 2).

Binds to localhost (127.0.0.1) with PBKDF2 + HMAC session login.
Serves real pipeline jobs, MP4/cover/subtitle previews, script editing,
hook selection, approve/reject controls, background generation, and daily ZIP export.
"""

from __future__ import annotations

import io
import json
import threading
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from content_factory.analytics import AnalyticsStore, PostMetric
from content_factory.auth import SESSION_COOKIE_NAME, AuthStore
from content_factory.comfyui_client import ComfyUIClient
from content_factory.config import AppConfig, load_config
from content_factory.hardware import detect_hardware
from content_factory.models import (
    JobState,
    Language,
    RenderResult,
    ResearchReport,
    StageName,
    StageStatus,
    SubtitleAsset,
    TopicCandidate,
    VideoScript,
    VisualBundle,
)
from content_factory.pipeline import new_job_id, run_pipeline
from content_factory.publishers.base import PlatformName
from content_factory.publishers.manager import get_platform_overview, publish_job, retry_failed_platform
from content_factory.quality_gate import run_quality_gate
from content_factory.scheduler import SchedulerStateStore, cleanup_old_renders
from content_factory.script_gen import estimate_duration_seconds, prepare_tts_text
from content_factory.secrets_vault import TokenVault
from content_factory.state import JobStore


class LoginRequest(BaseModel):
    username: str
    password: str


class GenerateRequest(BaseModel):
    language: Language = Language.EN
    niche: str | None = None
    topic_index: int = Field(default=0, ge=0, le=20)
    custom_topic: str = ""
    target_duration_sec: int | None = Field(default=None, ge=10, le=90)
    user_take: str = ""


class ScriptUpdateRequest(BaseModel):
    title: str | None = None
    selected_hook_index: int | None = Field(default=None, ge=0, le=2)
    user_take: str | None = None
    description: str | None = None
    hashtags: list[str] | None = None
    engagement_question: str | None = None
    scenes: list[dict[str, Any]] | None = None


class ApprovalRequest(BaseModel):
    note: str = ""


class ApproveAndUploadRequest(BaseModel):
    note: str = ""
    platforms: list[PlatformName] = Field(default_factory=lambda: ["youtube", "facebook", "instagram"])
    contains_synthetic_media: bool = True
    youtube_privacy_status: str = "private"


class PlatformTokenRequest(BaseModel):
    access_token: str
    expires_at: str | None = None
    page_id: str | None = None
    ig_user_id: str | None = None
    project_audited: bool = False


def _read_artifact_json(store: JobStore, job_id: str, stage: StageName) -> dict[str, Any] | None:
    path = store.artifact_path(job_id, stage)
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _job_summary(store: JobStore, cfg: AppConfig, state: JobState) -> dict[str, Any]:
    render_data = _read_artifact_json(store, state.job_id, StageName.RENDER)
    script_data = _read_artifact_json(store, state.job_id, StageName.SCRIPT)
    discover_data = _read_artifact_json(store, state.job_id, StageName.DISCOVER)

    out_dir = Path(cfg.paths.output_dir) / state.job_id
    video_file = out_dir / "video.mp4"
    cover_file = out_dir / "cover.png"

    approval_status = state.extra.get("approval_status", "pending")
    has_video = video_file.exists()
    failed_stages = [k for k, v in state.stages.items() if v.status == StageStatus.FAILED]

    return {
        "job_id": state.job_id,
        "topic_id": state.topic_id,
        "topic_title": state.topic_title or (script_data or {}).get("title") or "Untitled Job",
        "language": state.language.value,
        "niche": state.niche,
        "template_id": state.template_id,
        "created_at": state.created_at.isoformat(),
        "updated_at": state.updated_at.isoformat(),
        "approval_status": approval_status,
        "approval_note": state.extra.get("approval_note", ""),
        "approved_at": state.extra.get("approved_at"),
        "has_video": has_video,
        "has_cover": cover_file.exists(),
        "duration_sec": (render_data or {}).get("duration_sec") or (script_data or {}).get("estimated_duration_sec"),
        "file_size_bytes": video_file.stat().st_size if has_video else 0,
        "sensitivity_flags": (discover_data or {}).get("sensitivity_flags", []),
        "needs_manual_review": bool((discover_data or {}).get("needs_manual_review", False)),
        "stages": {k: v.model_dump(mode="json") for k, v in state.stages.items()},
        "failed_stages": failed_stages,
        "title": (script_data or {}).get("title") or state.topic_title or "Untitled",
        "hashtags": (script_data or {}).get("hashtags", []),
        "quality_passed": state.extra.get("quality_passed"),
        "quality_blocked_reasons": state.extra.get("quality_blocked_reasons", []),
        "publish_records": state.extra.get("publish_records", {}),
    }


def create_app(
    config: AppConfig | None = None,
    auth_store: AuthStore | None = None,
) -> FastAPI:
    cfg = config or load_config()
    auth = auth_store or AuthStore()
    store = JobStore(cfg.paths.runs_dir)

    app = FastAPI(title="Free AI Faceless Content Factory API", version="1.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:3000",
            "http://localhost:3000",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def require_user(request: Request) -> str:
        token = request.cookies.get(SESSION_COOKIE_NAME)
        if not token:
            auth_header = request.headers.get("Authorization", "")
            if auth_header.startswith("Bearer "):
                token = auth_header[7:].strip()
        user = auth.verify_session_token(token)
        if not user:
            raise HTTPException(status_code=401, detail="Authentication required.")
        return user

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "version": "1.1.0", "auth_required": True}

    @app.post("/api/auth/login")
    def login(body: LoginRequest, response: Response) -> dict[str, Any]:
        if not auth.verify_credentials(body.username, body.password):
            raise HTTPException(status_code=401, detail="Invalid username or password.")
        token = auth.create_session_token(body.username.strip())
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=token,
            httponly=True,
            samesite="lax",
            secure=False,  # localhost HTTP
            max_age=60 * 60 * 24,
        )
        return {"username": body.username.strip(), "token": token}

    @app.post("/api/auth/logout")
    def logout(response: Response) -> dict[str, Any]:
        response.delete_cookie(SESSION_COOKIE_NAME)
        return {"status": "logged_out"}

    @app.get("/api/auth/me")
    def me(user: str = Depends(require_user)) -> dict[str, Any]:
        return {"username": user}

    @app.get("/api/hardware")
    def hardware_info(_user: str = Depends(require_user)) -> dict[str, Any]:
        return detect_hardware().model_dump()

    @app.get("/api/stats")
    def stats(_user: str = Depends(require_user)) -> dict[str, Any]:
        jobs = store.list_jobs()
        summaries = [_job_summary(store, cfg, j) for j in jobs]
        return {
            "total_jobs": len(summaries),
            "topics_discovered": sum(1 for s in summaries if s["stages"]["discover"]["status"] == "completed"),
            "research_completed": sum(1 for s in summaries if s["stages"]["research"]["status"] == "completed"),
            "scripts_generated": sum(1 for s in summaries if s["stages"]["script"]["status"] == "completed"),
            "videos_rendered": sum(1 for s in summaries if s["has_video"]),
            "awaiting_approval": sum(1 for s in summaries if s["has_video"] and s["approval_status"] == "pending"),
            "approved": sum(1 for s in summaries if s["approval_status"] == "approved"),
            "rejected": sum(1 for s in summaries if s["approval_status"] == "rejected"),
            "failed_jobs": sum(1 for s in summaries if s["failed_stages"]),
        }

    @app.get("/api/jobs")
    def list_jobs(_user: str = Depends(require_user)) -> dict[str, Any]:
        jobs = store.list_jobs()
        return {"jobs": [_job_summary(store, cfg, j) for j in jobs]}

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str, _user: str = Depends(require_user)) -> dict[str, Any]:
        try:
            state = store.load_state(job_id)
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
        detail = _job_summary(store, cfg, state)
        detail["discover"] = _read_artifact_json(store, job_id, StageName.DISCOVER)
        detail["research"] = _read_artifact_json(store, job_id, StageName.RESEARCH)
        detail["script"] = _read_artifact_json(store, job_id, StageName.SCRIPT)
        detail["voice"] = _read_artifact_json(store, job_id, StageName.VOICE)
        detail["subtitles"] = _read_artifact_json(store, job_id, StageName.SUBTITLES)
        detail["visuals"] = _read_artifact_json(store, job_id, StageName.VISUALS)
        detail["render"] = _read_artifact_json(store, job_id, StageName.RENDER)
        return detail

    @app.put("/api/jobs/{job_id}/script")
    def update_script(job_id: str, body: ScriptUpdateRequest, _user: str = Depends(require_user)) -> dict[str, Any]:
        try:
            state = store.load_state(job_id)
            script = store.load_artifact(job_id, StageName.SCRIPT, VideoScript)
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="Job or script artifact not found.")

        if body.title is not None:
            script.title = body.title.strip()
        if body.selected_hook_index is not None and body.selected_hook_index < len(script.hook_options):
            script.selected_hook_index = body.selected_hook_index
            if script.scenes:
                script.scenes[0].narration = script.hook_options[body.selected_hook_index]
        if body.user_take is not None:
            script.user_take = body.user_take.strip()
        if body.description is not None:
            script.description = body.description.strip()
        if body.hashtags is not None:
            script.hashtags = [h if h.startswith("#") else f"#{h.lstrip('#')}" for h in body.hashtags if h.strip()]
        if body.engagement_question is not None:
            script.engagement_question = body.engagement_question.strip()
        if body.scenes is not None:
            for updated in body.scenes:
                idx = updated.get("index")
                for sc in script.scenes:
                    if sc.index == idx:
                        if "narration" in updated:
                            sc.narration = str(updated["narration"]).strip()
                        if "on_screen_text" in updated:
                            sc.on_screen_text = str(updated["on_screen_text"]).strip()
                        if "visual_prompt" in updated:
                            sc.visual_prompt = str(updated["visual_prompt"]).strip()

        full_text = " ".join(s.narration for s in script.scenes)
        if script.user_take and script.user_take.lower() not in full_text.lower():
            full_text = f"{full_text} {script.user_take}"
        if script.engagement_question and script.engagement_question.lower() not in full_text.lower():
            full_text = f"{full_text} {script.engagement_question}"
        script.full_narration = full_text.strip()
        script.word_count = len(script.full_narration.split())
        script.estimated_duration_sec = estimate_duration_seconds(script.word_count, script.language)
        script.tts_narration = prepare_tts_text(
            script.full_narration,
            language=script.language,
            dict_path=cfg.paths.pronunciation_dict,
        )

        store.mark_completed(state, StageName.SCRIPT, script)
        # Editing script resets approval so modified content is always reviewed before publishing
        state.extra["approval_status"] = "pending"
        state.extra["approval_note"] = "Edited script — awaiting re-approval"
        store.save_state(state)
        return {"status": "updated", "script": script.model_dump(mode="json")}

    @app.post("/api/jobs/{job_id}/quality-check")
    def quality_check(job_id: str, allow_short_smoke: bool = False, _user: str = Depends(require_user)) -> dict[str, Any]:
        try:
            report = run_quality_gate(job_id, cfg, store=store, allow_short_smoke=allow_short_smoke)
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="Job not found.")
        return report.model_dump(mode="json")

    @app.post("/api/jobs/{job_id}/approve")
    def approve_job(job_id: str, body: ApprovalRequest, _user: str = Depends(require_user)) -> dict[str, Any]:
        try:
            state = store.load_state(job_id)
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="Job not found.")
        video_file = Path(cfg.paths.output_dir) / job_id / "video.mp4"
        if not video_file.exists():
            raise HTTPException(status_code=400, detail="Cannot approve a job before video.mp4 is rendered.")
        if state.extra.get("quality_passed") is False:
            reasons = state.extra.get("quality_blocked_reasons") or ["Quality gate failed."]
            raise HTTPException(
                status_code=400,
                detail=f"Blocked by Quality Gate: {'; '.join(reasons)}",
            )
        state.extra["approval_status"] = "approved"
        state.extra["approval_note"] = body.note.strip()
        state.extra["approved_at"] = datetime.now(timezone.utc).isoformat()
        store.save_state(state)
        return {"job_id": job_id, "approval_status": "approved", "approved_at": state.extra["approved_at"]}

    @app.get("/api/scheduler/history")
    def scheduler_history(_user: str = Depends(require_user)) -> dict[str, Any]:
        ss = SchedulerStateStore()
        return {"meta": ss.load_meta(), "history": ss.load_history()}

    @app.post("/api/scheduler/cleanup")
    def trigger_cleanup(retention_days: int = 14, _user: str = Depends(require_user)) -> dict[str, Any]:
        return cleanup_old_renders(cfg, retention_days=max(1, retention_days))

    @app.get("/api/publish/status")
    def publish_platform_status(_user: str = Depends(require_user)) -> dict[str, Any]:
        return get_platform_overview()

    @app.post("/api/publish/tokens/{platform}")
    def save_platform_token(platform: PlatformName, body: PlatformTokenRequest, _user: str = Depends(require_user)) -> dict[str, Any]:
        vault = TokenVault()
        vault.set_platform(platform, body.model_dump())
        return vault.token_status(platform)

    @app.post("/api/jobs/{job_id}/approve-and-upload")
    def approve_and_upload(job_id: str, body: ApproveAndUploadRequest, _user: str = Depends(require_user)) -> dict[str, Any]:
        # 1. Approve first (still enforces Quality Gate!)
        approve_job(job_id, ApprovalRequest(note=body.note), _user)
        # 2. Publish only to requested platforms
        records = publish_job(
            job_id=job_id,
            cfg=cfg,
            store=store,
            platforms=body.platforms,
            contains_synthetic_media=body.contains_synthetic_media,
            youtube_privacy_status=body.youtube_privacy_status,
        )
        return {"job_id": job_id, "approval_status": "approved", "publish_records": records}

    @app.post("/api/jobs/{job_id}/retry-platform/{platform}")
    def retry_platform(job_id: str, platform: PlatformName, _user: str = Depends(require_user)) -> dict[str, Any]:
        try:
            records = retry_failed_platform(job_id=job_id, platform=platform, cfg=cfg, store=store)
        except PermissionError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="Job not found.")
        return {"job_id": job_id, "platform": platform, "publish_records": records}

    @app.post("/api/jobs/approve-all")
    def approve_all(_user: str = Depends(require_user)) -> dict[str, Any]:
        approved: list[str] = []
        blocked: list[dict[str, Any]] = []
        for j in store.list_jobs():
            video_file = Path(cfg.paths.output_dir) / j.job_id / "video.mp4"
            if not video_file.exists() or j.extra.get("approval_status") == "approved":
                continue
            if j.extra.get("quality_passed") is False:
                blocked.append({"job_id": j.job_id, "reasons": j.extra.get("quality_blocked_reasons", [])})
                continue
            j.extra["approval_status"] = "approved"
            j.extra["approved_at"] = datetime.now(timezone.utc).isoformat()
            store.save_state(j)
            approved.append(j.job_id)
        return {"approved": approved, "blocked": blocked}

    @app.get("/api/comfyui/status")
    def comfyui_status(_user: str = Depends(require_user)) -> dict[str, Any]:
        hw = detect_hardware()
        client = ComfyUIClient()
        available = client.is_available(hardware=hw)
        return {
            "available": available,
            "cuda_available": hw.gpu.cuda_available,
            "mode": "comfyui-gpu" if available else "motion-graphics-cpu-fallback",
        }

    @app.get("/api/analytics/summary")
    def analytics_summary(_user: str = Depends(require_user)) -> dict[str, Any]:
        return AnalyticsStore().summarize()

    @app.post("/api/analytics/metrics")
    def record_analytics_metric(body: PostMetric, _user: str = Depends(require_user)) -> dict[str, Any]:
        store_a = AnalyticsStore()
        store_a.record(body)
        return {"status": "recorded", "summary": store_a.summarize()}

    @app.post("/api/jobs/{job_id}/reject")
    def reject_job(job_id: str, body: ApprovalRequest, _user: str = Depends(require_user)) -> dict[str, Any]:
        try:
            state = store.load_state(job_id)
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="Job not found.")
        state.extra["approval_status"] = "rejected"
        state.extra["approval_note"] = body.note.strip()
        store.save_state(state)
        return {"job_id": job_id, "approval_status": "rejected"}

    @app.post("/api/jobs/generate")
    def trigger_generate(body: GenerateRequest, _user: str = Depends(require_user)) -> dict[str, Any]:
        job_id = new_job_id()
        store.create(
            job_id=job_id,
            language=body.language,
            niche=body.niche or cfg.channel.niche,
            template_id="dark-kinetic-a",
        )

        def _worker() -> None:
            try:
                run_pipeline(
                    cfg=cfg,
                    language=body.language,
                    niche=body.niche,
                    job_id=job_id,
                    topic_index=body.topic_index,
                    user_take=body.user_take,
                    custom_topic=body.custom_topic.strip() or None,
                    target_duration_sec=body.target_duration_sec,
                )
            except Exception:
                # Failure is persisted in state.json by run_pipeline()
                pass

        thread = threading.Thread(target=_worker, daemon=True, name=f"cf-job-{job_id}")
        thread.start()
        return {"job_id": job_id, "status": "queued"}

    @app.get("/api/jobs/{job_id}/media/{kind}")
    def get_media(job_id: str, kind: str, _user: str = Depends(require_user)) -> Response:
        out_dir = Path(cfg.paths.output_dir) / job_id
        mapping = {
            "video": (out_dir / "video.mp4", "video/mp4"),
            "cover": (out_dir / "cover.png", "image/png"),
            "srt": (out_dir / "subtitles.srt", "text/plain; charset=utf-8"),
            "ass": (out_dir / "subtitles.ass", "text/plain; charset=utf-8"),
            "metadata": (out_dir / "metadata.json", "application/json"),
        }
        entry = mapping.get(kind)
        if not entry:
            raise HTTPException(status_code=400, detail=f"Unsupported media kind: {kind}")
        file_path, media_type = entry
        if not file_path.exists():
            raise HTTPException(status_code=404, detail=f"{kind} not found for job {job_id}")
        return FileResponse(file_path, media_type=media_type, filename=f"{job_id}_{file_path.name}")

    @app.get("/api/export/daily-zip")
    def export_daily_zip(_user: str = Depends(require_user)) -> StreamingResponse:
        out_root = Path(cfg.paths.output_dir)
        buf = io.BytesIO()
        added = 0
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            if out_root.exists():
                for job_dir in sorted(out_root.iterdir()):
                    if not job_dir.is_dir():
                        continue
                    for name in ("video.mp4", "cover.png", "subtitles.srt", "subtitles.ass", "metadata.json"):
                        fp = job_dir / name
                        if fp.exists():
                            zf.write(fp, arcname=f"{job_dir.name}/{name}")
                            added += 1
            checklist = (
                "Publishing Checklist (Free AI Faceless Content Factory v1.1)\n"
                "1. Confirm video passed review & approval.\n"
                "2. Check source links inside metadata.json.\n"
                "3. Verify voice model license before commercial monetization.\n"
                "4. Set YouTube altered/synthetic content flag if applicable.\n"
            )
            zf.writestr("PUBLISHING_CHECKLIST.txt", checklist)

        if added == 0:
            raise HTTPException(status_code=404, detail="No rendered outputs available to export.")

        buf.seek(0)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
        return StreamingResponse(
            buf,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="content_factory_{stamp}.zip"'},
        )

    return app


# Module-level app instance for `uvicorn content_factory.api:app --host 127.0.0.1 --port 8000`
app = create_app()
