"""Command-line interface for Free AI Faceless Content Factory (Phase 1)."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import click

from content_factory.config import load_config
from content_factory.discovery import discover_topics
from content_factory.hardware import detect_hardware
from content_factory.models import Language, StageName
from content_factory.ollama_client import OllamaClient, OllamaUnavailableError
from content_factory.pipeline import run_pipeline
from content_factory.state import JobStore
from content_factory.tts import resolve_piper_bin, resolve_voice_model


@click.group()
@click.option("--config", "config_path", type=click.Path(dir_okay=False), default=None, help="Path to YAML config.")
@click.pass_context
def cli(ctx: click.Context, config_path: str | None) -> None:
    """Free AI Faceless Content Factory v1.1 — zero paid APIs."""
    ctx.ensure_object(dict)
    ctx.obj["cfg"] = load_config(config_path)


@cli.command()
def hardware() -> None:
    """Detect RAM, GPU/VRAM, CPU, disk space and show recommended local models."""
    hw = detect_hardware()
    click.echo(json.dumps(hw.model_dump(), indent=2))


@cli.command()
@click.pass_context
def doctor(ctx: click.Context) -> None:
    """Check Phase 1 local dependencies (Ollama, Piper, faster-whisper, FFmpeg)."""
    cfg = ctx.obj["cfg"]
    hw = detect_hardware()
    click.echo(f"OS: {hw.os_name} | CPU cores: {hw.cpu_cores} | RAM: {hw.ram_total_gb:.1f} GB | Disk free: {hw.disk_free_gb:.1f} GB")
    click.echo(f"GPU: {hw.gpu.name} ({hw.gpu.vram_gb:.1f} GB VRAM) | Low-resource mode: {hw.low_resource_mode}")
    click.echo(f"Recommended Ollama model: {hw.recommended_ollama_model}")
    click.echo(f"Recommended Whisper: {hw.recommended_whisper_model} ({hw.recommended_whisper_device}/{hw.recommended_whisper_compute_type})")
    click.echo("")

    checks: list[tuple[str, bool, str]] = []

    from content_factory.renderer import FFmpegUnavailableError, resolve_ffmpeg, resolve_ffprobe

    try:
        ffmpeg = resolve_ffmpeg()
        checks.append(("FFmpeg", True, ffmpeg))
    except FFmpegUnavailableError as exc:
        checks.append(("FFmpeg", False, str(exc)))

    ffprobe = resolve_ffprobe()
    checks.append(("FFprobe", bool(ffprobe), ffprobe or "Missing (included with FFmpeg)"))

    ollama = OllamaClient(cfg.ollama)
    try:
        models = ollama.list_models()
        checks.append(("Ollama", True, f"Running ({len(models)} models: {', '.join(models[:4]) or 'none'})"))
    except OllamaUnavailableError as exc:
        checks.append(("Ollama", False, str(exc)))

    piper_bin = resolve_piper_bin()
    piper_py = False
    if not piper_bin:
        try:
            import piper  # noqa: F401
            piper_py = True
        except ImportError:
            pass
    checks.append(("Piper TTS", bool(piper_bin or piper_py), piper_bin or ("Python package installed" if piper_py else "Missing -> pip install piper-tts")))

    for lang_key in ("en", "hi"):
        try:
            model_path, _lic = resolve_voice_model(cfg.tts, Language(lang_key))
            checks.append((f"Piper voice ({lang_key})", model_path.exists(), str(model_path)))
        except Exception as exc:
            checks.append((f"Piper voice ({lang_key})", False, str(exc)))

    try:
        import faster_whisper  # noqa: F401
        checks.append(("faster-whisper", True, "Installed"))
    except ImportError:
        checks.append(("faster-whisper", False, "Missing -> pip install faster-whisper"))

    all_ok = True
    for name, ok, info in checks:
        tag = "[OK]     " if ok else "[MISSING]"
        click.echo(f"{tag} {name}: {info}")
        if not ok:
            all_ok = False

    if not all_ok:
        click.echo("\nRun scripts\\setup_windows.ps1 or see README.md for Windows setup steps.")
        sys.exit(1)


@cli.command()
@click.option("--niche", default=None, help="Filter/rank for niche (e.g. general, tech, science, news).")
@click.option("--limit", default=10, show_default=True, type=int)
@click.pass_context
def discover(ctx: click.Context, niche: str | None, limit: int) -> None:
    """Discover and rank trending topics from free public RSS feeds."""
    cfg = ctx.obj["cfg"]
    chosen_niche = niche or cfg.channel.niche
    topics, errors = discover_topics(cfg.discovery, niche=chosen_niche, limit=limit)
    if errors:
        click.echo(f"Feed warnings ({len(errors)}): " + "; ".join(errors[:3]), err=True)
    for i, t in enumerate(topics, start=1):
        flag = f" [REVIEW: {','.join(t.sensitivity_flags)}]" if t.needs_manual_review else ""
        click.echo(f"{i:2d}. [{t.total_score:.3f}] ({t.category}, {len(t.sources)} src) {t.title}{flag}")
        click.echo(f"    {t.sources[0].url}")


@cli.command()
@click.option("--language", type=click.Choice(["en", "hi", "hinglish"]), default="en", show_default=True)
@click.option("--niche", default=None, help="Override configured niche for this run.")
@click.option("--topic-index", default=0, show_default=True, type=int, help="Rank index of topic to produce (0 = top).")
@click.option("--user-take", default="", help="Optional personal commentary woven into the script.")
@click.option("--job-id", default=None, help="Optional explicit job ID (or existing ID to resume).")
@click.option(
    "--stop-after",
    type=click.Choice([s.value for s in StageName]),
    default=None,
    help="Stop after a specific pipeline stage.",
)
@click.pass_context
def run(
    ctx: click.Context,
    language: str,
    niche: str | None,
    topic_index: int,
    user_take: str,
    job_id: str | None,
    stop_after: str | None,
) -> None:
    """Run the full Phase 1 pipeline: RSS -> Ollama -> Piper -> Whisper -> FFmpeg MP4."""
    cfg = ctx.obj["cfg"]
    stop_stage = StageName(stop_after) if stop_after else None
    try:
        state, result = run_pipeline(
            cfg=cfg,
            language=Language(language),
            niche=niche,
            job_id=job_id,
            topic_index=topic_index,
            user_take=user_take,
            stop_after=stop_stage,
        )
    except Exception as exc:
        click.echo(f"Pipeline stopped with error: {exc}", err=True)
        sys.exit(1)

    click.echo(f"Job ID: {state.job_id}")
    click.echo(f"Topic:  {state.topic_title or '(pending)'}")
    if result:
        click.echo(f"Video:  {result.video_path} ({result.width}x{result.height}, {result.duration_sec}s, {result.file_size_bytes} bytes)")
        click.echo(f"Cover:  {result.cover_path}")
        click.echo(f"SRT:    {result.srt_path}")
        click.echo(f"ASS:    {result.ass_path}")
        click.echo(f"Meta:   {result.metadata_path}")


@cli.command()
@click.argument("job_id")
@click.option("--stop-after", type=click.Choice([s.value for s in StageName]), default=None)
@click.pass_context
def resume(ctx: click.Context, job_id: str, stop_after: str | None) -> None:
    """Resume a previously started job from its last successful stage."""
    cfg = ctx.obj["cfg"]
    stop_stage = StageName(stop_after) if stop_after else None
    try:
        state, result = run_pipeline(cfg=cfg, job_id=job_id, stop_after=stop_stage)
    except Exception as exc:
        click.echo(f"Resume failed: {exc}", err=True)
        sys.exit(1)
    click.echo(f"Resumed job {state.job_id} — topic: {state.topic_title}")
    if result:
        click.echo(f"Rendered video: {result.video_path}")


@cli.command()
@click.pass_context
def status(ctx: click.Context) -> None:
    """List saved jobs and their stage completion status."""
    cfg = ctx.obj["cfg"]
    store = JobStore(cfg.paths.runs_dir)
    jobs = store.list_jobs()
    if not jobs:
        click.echo("No jobs yet. Run `python -m content_factory run` to start one.")
        return
    for job in jobs[:20]:
        summary = " ".join(f"{k}:{v.status.value[0].upper()}" for k, v in job.stages.items())
        click.echo(f"{job.job_id} [{job.language.value}] {job.topic_title or '(untitled)'}  |  {summary}")


@cli.command()
@click.option("--host", default="127.0.0.1", show_default=True, help="Bind host (keep localhost for security).")
@click.option("--port", default=8000, show_default=True, type=int)
def serve(host: str, port: int) -> None:
    """Start the localhost FastAPI dashboard backend."""
    import uvicorn

    from content_factory.auth import AuthStore

    auth = AuthStore()
    click.echo(f"Dashboard API starting at http://{host}:{port}")
    click.echo(f"Login username: {auth.username()}")
    if hint := auth.initial_password_hint():
        click.echo(f"First-run generated password (saved in data/secrets/dashboard_auth.json): {hint}")
    uvicorn.run("content_factory.api:app", host=host, port=port, reload=False)


@cli.command()
@click.argument("job_id")
@click.option("--allow-short", is_flag=True, help="Allow short smoke-test durations (<35s).")
@click.pass_context
def quality(ctx: click.Context, job_id: str, allow_short: bool) -> None:
    """Run Quality Gate checks on a job and print pass/block/review reasons."""
    from content_factory.quality_gate import run_quality_gate

    cfg = ctx.obj["cfg"]
    report = run_quality_gate(job_id, cfg, allow_short_smoke=allow_short)
    click.echo(f"Quality Gate for {job_id}: {'PASS' if report.passed else 'BLOCKED'}")
    for c in report.checks:
        tag = "OK    " if c.passed else c.severity.upper().ljust(6)
        click.echo(f"  [{tag}] {c.code}: {c.message}")
    if not report.passed:
        sys.exit(1)


@cli.command()
@click.option("--hour", default=6, show_default=True, type=int)
@click.option("--minute", default=0, show_default=True, type=int)
@click.option("--retention-days", default=14, show_default=True, type=int)
@click.option("--skip-catchup", is_flag=True, help="Do not run missed daily batch at startup.")
@click.pass_context
def scheduler(ctx: click.Context, hour: int, minute: int, retention_days: int, skip_catchup: bool) -> None:
    """Start APScheduler daily automation with missed-job catch-up at startup."""
    from content_factory.scheduler import build_scheduler, check_and_run_missed_job

    cfg = ctx.obj["cfg"]
    if not skip_catchup:
        caught = check_and_run_missed_job(cfg, scheduled_hour=hour, scheduled_minute=minute)
        if caught:
            click.echo(f"Ran missed daily batch for {caught['date']}: {caught['status']}")
    sched = build_scheduler(cfg, daily_hour=hour, daily_minute=minute, retention_days=retention_days)
    click.echo(f"APScheduler running — daily batch at {hour:02d}:{minute:02d}, cleanup retention {retention_days}d.")
    sched.start()


@cli.command()
@click.option("--days", default=14, show_default=True, type=int)
@click.pass_context
def cleanup(ctx: click.Context, days: int) -> None:
    """Delete old run/render directories older than --days."""
    from content_factory.scheduler import cleanup_old_renders

    cfg = ctx.obj["cfg"]
    res = cleanup_old_renders(cfg, retention_days=days)
    click.echo(f"Cleaned up {res['removed_count']} directory(ies) older than {days} days.")


@cli.command()
def analytics() -> None:
    """Show analytics comparison & learning-loop ranking suggestions."""
    from content_factory.analytics import AnalyticsStore

    summary = AnalyticsStore().summarize()
    click.echo(json.dumps(summary, indent=2))
