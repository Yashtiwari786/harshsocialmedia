"""Per-job stage persistence so every run can resume from the last successful stage."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

from content_factory.models import JobState, Language, StageName, StageRecord, StageStatus

T = TypeVar("T", bound=BaseModel)

# Single-process GPU/model mutex to guarantee only one heavy model runs at a time.
GPU_STAGE_LOCK = threading.Lock()


class JobStore:
    """Stores job state and JSON artifacts under `data/runs/<job_id>/`."""

    def __init__(self, runs_dir: str | Path) -> None:
        self.runs_dir = Path(runs_dir)
        self.runs_dir.mkdir(parents=True, exist_ok=True)

    def job_dir(self, job_id: str) -> Path:
        path = self.runs_dir / job_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def state_path(self, job_id: str) -> Path:
        return self.job_dir(job_id) / "state.json"

    def artifact_path(self, job_id: str, stage: StageName) -> Path:
        return self.job_dir(job_id) / f"{stage.value}.json"

    def create(self, job_id: str, language: Language, niche: str, template_id: str) -> JobState:
        state = JobState(
            job_id=job_id,
            language=language,
            niche=niche,
            template_id=template_id,
        )
        self.save_state(state)
        return state

    def load_state(self, job_id: str) -> JobState:
        path = self.state_path(job_id)
        if not path.exists():
            raise FileNotFoundError(f"Job state not found: {path}")
        return JobState.model_validate_json(path.read_text(encoding="utf-8"))

    def save_state(self, state: JobState) -> None:
        state.updated_at = datetime.now(timezone.utc)
        path = self.state_path(state.job_id)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(state.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(path)

    def mark_running(self, state: JobState, stage: StageName) -> None:
        rec = state.stages[stage.value]
        rec.status = StageStatus.RUNNING
        rec.started_at = datetime.now(timezone.utc)
        rec.error = None
        self.save_state(state)

    def mark_completed(self, state: JobState, stage: StageName, artifact_model: BaseModel) -> Path:
        out_path = self.artifact_path(state.job_id, stage)
        tmp = out_path.with_suffix(".json.tmp")
        tmp.write_text(artifact_model.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(out_path)

        rec = state.stages[stage.value]
        rec.status = StageStatus.COMPLETED
        rec.artifact_path = str(out_path)
        rec.finished_at = datetime.now(timezone.utc)
        rec.error = None
        self.save_state(state)
        return out_path

    def mark_failed(self, state: JobState, stage: StageName, error: str) -> None:
        rec = state.stages[stage.value]
        rec.status = StageStatus.FAILED
        rec.finished_at = datetime.now(timezone.utc)
        rec.error = error
        self.save_state(state)

    def reset_stages(self, state: JobState, stages: tuple[StageName, ...]) -> None:
        """Forget finished stages and their artifacts so the pipeline rebuilds them."""
        for stage in stages:
            self.artifact_path(state.job_id, stage).unlink(missing_ok=True)
            state.stages[stage.value] = StageRecord()
        self.save_state(state)

    def is_completed(self, state: JobState, stage: StageName) -> bool:
        rec = state.stages.get(stage.value)
        return bool(
            rec
            and rec.status == StageStatus.COMPLETED
            and rec.artifact_path
            and Path(rec.artifact_path).exists()
        )

    def load_artifact(self, job_id: str, stage: StageName, model_cls: type[T]) -> T:
        path = self.artifact_path(job_id, stage)
        if not path.exists():
            raise FileNotFoundError(f"Artifact for stage '{stage.value}' not found: {path}")
        return model_cls.model_validate_json(path.read_text(encoding="utf-8"))

    def list_jobs(self) -> list[JobState]:
        jobs: list[JobState] = []
        for state_file in sorted(self.runs_dir.glob("*/state.json"), reverse=True):
            try:
                jobs.append(JobState.model_validate_json(state_file.read_text(encoding="utf-8")))
            except Exception:
                continue
        return jobs
