"""FFmpeg 1080x1920 (9:16) H.264/AAC 30 FPS video renderer.

Features:
- Automatic scene timing matched to voiceover duration.
- Subtle Ken Burns zoom motion per scene so videos feel dynamic.
- Crossfade/concat transitions between scenes.
- Burned-in animated ASS subtitles (plus exported SRT & ASS).
- Optional licensed local background music mixed beneath narration.
- Optional channel logo overlay in top-right safe area.
- Exports finished MP4, cover.png, subtitles.srt, subtitles.ass, and metadata.json.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from content_factory.config import ChannelConfig, VideoConfig
from content_factory.models import RenderResult, SubtitleAsset, VideoScript, VisualBundle, VoiceAsset


class FFmpegUnavailableError(RuntimeError):
    """Raised when FFmpeg/FFprobe is missing or fails to render."""


def _find_bundled_binary(exe_name: str) -> str | None:
    root = Path.cwd()
    for base in (root / "tools" / "ffmpeg", Path(__file__).resolve().parents[2] / "tools" / "ffmpeg"):
        if base.exists():
            matches = sorted(base.rglob(exe_name))
            if matches:
                return str(matches[0])
    return None


def resolve_ffmpeg() -> str:
    env_bin = os.environ.get("FFMPEG_BIN")
    found = env_bin if (env_bin and Path(env_bin).exists()) else shutil.which(env_bin or "ffmpeg")
    if not found:
        found = _find_bundled_binary("ffmpeg.exe") or _find_bundled_binary("ffmpeg")
    if not found:
        raise FFmpegUnavailableError(
            "FFmpeg is not installed or not on PATH. On Windows, run: `winget install Gyan.FFmpeg` and restart your terminal."
        )
    return found


def resolve_ffprobe() -> str | None:
    env_bin = os.environ.get("FFPROBE_BIN")
    found = env_bin if (env_bin and Path(env_bin).exists()) else shutil.which(env_bin or "ffprobe")
    if not found:
        found = _find_bundled_binary("ffprobe.exe") or _find_bundled_binary("ffprobe")
    return found


def compute_scene_durations(script: VideoScript, total_audio_sec: float) -> list[float]:
    """Scale each scene's display duration so the visual track matches the exact voiceover length."""
    if not script.scenes:
        return [max(1.0, total_audio_sec)]
    weights = [max(1.0, float(len(s.narration.split()))) for s in script.scenes]
    total_weight = sum(weights)
    durations = [round((w / total_weight) * total_audio_sec, 3) for w in weights]
    # Adjust last scene to match exact sum
    diff = round(total_audio_sec - sum(durations), 3)
    durations[-1] = max(0.5, round(durations[-1] + diff, 3))
    return durations


def _ffmpeg_escape_filter_path(path: Path) -> str:
    """Escape Windows backslashes and drive colons for FFmpeg `subtitles`/`ass` filter args."""
    posix = path.resolve().as_posix()
    return posix.replace(":", r"\:").replace("'", r"\'")


def _find_background_music(music_dir: str | Path) -> Path | None:
    folder = Path(music_dir)
    if not folder.exists():
        return None
    for ext in ("*.mp3", "*.wav", "*.m4a", "*.ogg"):
        matches = sorted(folder.glob(ext))
        if matches:
            return matches[0]
    return None


def probe_duration(video_path: Path) -> float:
    ffprobe = resolve_ffprobe()
    if not ffprobe:
        return 0.0
    proc = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 0:
        try:
            return round(float(proc.stdout.strip()), 3)
        except ValueError:
            return 0.0
    return 0.0


def render_video(
    job_id: str,
    script: VideoScript,
    voice: VoiceAsset,
    subtitles: SubtitleAsset,
    visuals: VisualBundle,
    output_dir: str | Path,
    video_cfg: VideoConfig,
    channel_cfg: ChannelConfig,
) -> RenderResult:
    """Render a vertical 1080x1920 MP4 with FFmpeg and write companion publishing files."""
    ffmpeg = resolve_ffmpeg()
    out_dir = Path(output_dir) / job_id
    out_dir.mkdir(parents=True, exist_ok=True)

    durations = compute_scene_durations(script, voice.duration_sec)
    tmp_dir = out_dir / "_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    # 1. Build one animated clip per scene (alternating Ken Burns camera motion for kinetic feel)
    scene_clips: list[Path] = []
    for idx, (asset, dur) in enumerate(zip(visuals.scenes, durations)):
        clip_path = tmp_dir / f"clip_{asset.scene_index:02d}.mp4"
        frames = max(1, int(round(dur * video_cfg.fps)))
        move = idx % 4
        if move == 0:  # Slow zoom in
            zp = f"zoompan=z='min(zoom+0.0014,1.15)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={video_cfg.width}x{video_cfg.height}:fps={video_cfg.fps}"
        elif move == 1:  # Slow zoom out
            zp = f"zoompan=z='if(eq(on,1),1.15,max(zoom-0.0014,1.0))':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={video_cfg.width}x{video_cfg.height}:fps={video_cfg.fps}"
        elif move == 2:  # Gentle pan right while zoomed
            zp = f"zoompan=z='1.12':x='(iw-iw/zoom)*on/{frames}':y='ih/2-(ih/zoom/2)':d={frames}:s={video_cfg.width}x{video_cfg.height}:fps={video_cfg.fps}"
        else:  # Gentle pan left while zoomed
            zp = f"zoompan=z='1.12':x='(iw-iw/zoom)*(1-on/{frames})':y='ih/2-(ih/zoom/2)':d={frames}:s={video_cfg.width}x{video_cfg.height}:fps={video_cfg.fps}"

        fade_in_out = f"fade=t=in:st=0:d=0.25,fade=t=out:st={max(0.1, dur - 0.25):.3f}:d=0.25,"
        zoom_filter = (
            f"scale={video_cfg.width}:{video_cfg.height}:force_original_aspect_ratio=increase,"
            f"crop={video_cfg.width}:{video_cfg.height},"
            f"{zp},"
            f"{fade_in_out}"
            "format=yuv420p"
        )
        cmd = [
            ffmpeg,
            "-y",
            "-loop",
            "1",
            "-i",
            asset.image_path,
            "-vf",
            zoom_filter,
            "-t",
            f"{dur:.3f}",
            "-r",
            str(video_cfg.fps),
            "-c:v",
            video_cfg.video_codec,
            "-preset",
            "veryfast",
            "-crf",
            str(video_cfg.crf),
            "-an",
            str(clip_path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0 or not clip_path.exists():
            raise FFmpegUnavailableError(f"FFmpeg scene clip render failed: {proc.stderr[-600:]}")
        scene_clips.append(clip_path)

    # 2. Concatenate scene clips
    concat_list = tmp_dir / "concat.txt"
    concat_list.write_text(
        "\n".join(f"file '{p.resolve().as_posix()}'" for p in scene_clips) + "\n",
        encoding="utf-8",
    )
    visual_track = tmp_dir / "visual_track.mp4"
    proc = subprocess.run(
        [
            ffmpeg,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_list),
            "-c",
            "copy",
            str(visual_track),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0 or not visual_track.exists():
        raise FFmpegUnavailableError(f"FFmpeg concat failed: {proc.stderr[-600:]}")

    # 3. Mux voiceover + optional music + optional logo + burned-in ASS subtitles
    final_mp4 = out_dir / "video.mp4"
    cover_out = out_dir / "cover.png"
    srt_out = out_dir / "subtitles.srt"
    ass_out = out_dir / "subtitles.ass"
    metadata_out = out_dir / "metadata.json"

    shutil.copy2(visuals.cover_path, cover_out)
    shutil.copy2(subtitles.srt_path, srt_out)
    shutil.copy2(subtitles.ass_path, ass_out)

    cmd = [ffmpeg, "-y", "-i", str(visual_track), "-i", voice.audio_path]
    next_input_idx = 2

    music_file = _find_background_music(channel_cfg.music_dir)
    music_idx: int | None = None
    if music_file:
        cmd.extend(["-stream_loop", "-1", "-i", str(music_file)])
        music_idx = next_input_idx
        next_input_idx += 1

    logo_file = Path(channel_cfg.logo_path)
    logo_idx: int | None = None
    if logo_file.exists():
        cmd.extend(["-i", str(logo_file)])
        logo_idx = next_input_idx
        next_input_idx += 1

    ass_escaped = _ffmpeg_escape_filter_path(ass_out)
    filter_parts: list[str] = []

    total_dur = max(1.0, float(voice.duration_sec))
    base_label = "[0:v]"
    if logo_idx is not None:
        filter_parts.append(f"[{logo_idx}:v]scale=130:-1[logo]")
        filter_parts.append("[0:v][logo]overlay=W-w-48:48[vlogo]")
        base_label = "[vlogo]"

    # Smooth animated cyan progress bar sliding across top edge synced to video duration
    filter_parts.append(f"color=c=0x00E5FF:s={video_cfg.width}x14:r={video_cfg.fps}:d={total_dur:.3f}[bar]")
    filter_parts.append(
        f"{base_label}[bar]overlay=x='-w+w*min(1,t/{total_dur:.3f})':y=0:shortest=1[vprog]"
    )
    filter_parts.append(f"[vprog]ass='{ass_escaped}'[vout]")

    if music_idx is not None:
        vol = video_cfg.background_music_volume
        filter_parts.append(f"[{music_idx}:a]volume={vol:.3f}[bgm]")
        filter_parts.append("[1:a][bgm]amix=inputs=2:duration=first:dropout_transition=2[aout]")
    else:
        filter_parts.append("[1:a]anull[aout]")

    cmd.extend(
        [
            "-filter_complex",
            ";".join(filter_parts),
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-c:v",
            video_cfg.video_codec,
            "-preset",
            video_cfg.preset,
            "-crf",
            str(video_cfg.crf),
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(video_cfg.fps),
            "-c:a",
            video_cfg.audio_codec,
            "-b:a",
            video_cfg.audio_bitrate,
            "-movflags",
            "+faststart",
            "-shortest",
            str(final_mp4),
        ]
    )

    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0 or not final_mp4.exists():
        raise FFmpegUnavailableError(f"FFmpeg final render failed: {proc.stderr[-800:]}")

    shutil.rmtree(tmp_dir, ignore_errors=True)

    duration = probe_duration(final_mp4) or voice.duration_sec
    metadata = {
        "job_id": job_id,
        "title": script.title,
        "language": script.language.value,
        "template_id": script.template_id,
        "description": script.description,
        "hashtags": script.hashtags,
        "engagement_question": script.engagement_question,
        "hook_options": script.hook_options,
        "citations": script.citations,
        "voice_model": voice.model_name,
        "voice_license": voice.model_license,
        "video": str(final_mp4),
        "cover": str(cover_out),
        "srt": str(srt_out),
        "ass": str(ass_out),
        "duration_sec": duration,
        "width": video_cfg.width,
        "height": video_cfg.height,
        "fps": video_cfg.fps,
    }
    metadata_out.write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")

    return RenderResult(
        video_path=str(final_mp4),
        cover_path=str(cover_out),
        srt_path=str(srt_out),
        ass_path=str(ass_out),
        metadata_path=str(metadata_out),
        width=video_cfg.width,
        height=video_cfg.height,
        fps=video_cfg.fps,
        duration_sec=duration,
        file_size_bytes=final_mp4.stat().st_size,
    )
