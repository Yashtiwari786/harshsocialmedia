"""Automated local subtitle generation via faster-whisper + SRT/ASS export.

Supports animated Shorts/Reels ASS caption styles and Hindi/English/Hinglish.
Never fakes transcription when faster-whisper is missing.
"""

from __future__ import annotations

from pathlib import Path

from content_factory.config import WhisperConfig
from content_factory.models import HardwareProfile, Language, SubtitleAsset, SubtitleSegment


class SubtitlesUnavailableError(RuntimeError):
    """Raised when faster-whisper is not installed or fails to load."""


def _fmt_srt_time(seconds: float) -> str:
    ms = max(0, int(round(seconds * 1000)))
    hrs, rem = divmod(ms, 3_600_000)
    mins, rem = divmod(rem, 60_000)
    secs, millis = divmod(rem, 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{millis:03d}"


def _fmt_ass_time(seconds: float) -> str:
    cs = max(0, int(round(seconds * 100)))
    hrs, rem = divmod(cs, 360_000)
    mins, rem = divmod(rem, 6_000)
    secs, centis = divmod(rem, 100)
    return f"{hrs:d}:{mins:02d}:{secs:02d}.{centis:02d}"


def _escape_ass_text(text: str) -> str:
    return text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")


def write_srt(segments: list[SubtitleSegment], out_path: Path) -> Path:
    lines: list[str] = []
    for i, seg in enumerate(segments, start=1):
        lines.append(str(i))
        lines.append(f"{_fmt_srt_time(seg.start_sec)} --> {_fmt_srt_time(seg.end_sec)}")
        lines.append(seg.text.strip())
        lines.append("")
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


def write_ass(
    segments: list[SubtitleSegment],
    out_path: Path,
    width: int = 1080,
    height: int = 1920,
    style_name: str = "bold-highlight",
    font_name: str = "Arial",
) -> Path:
    """Export animated vertical-video ASS subtitles safe inside 9:16 mobile margins."""
    if style_name == "clean-pill":
        style_line = (
            f"Style: Default,{font_name},62,&H00FFFFFF,&H0000D7FF,&H00121212,&H99000000,"
            "-1,0,0,0,100,100,0,0,3,8,0,2,90,90,340,1"
        )
    elif style_name == "minimal-bottom":
        style_line = (
            f"Style: Default,{font_name},56,&H00FFFFFF,&H00FFFFFF,&H00000000,&H66000000,"
            "-1,0,0,0,100,100,0,0,1,4,2,2,100,100,260,1"
        )
    else:  # bold-highlight
        style_line = (
            f"Style: Default,{font_name},70,&H00FFFFFF,&H0000E5FF,&H00000000,&H80000000,"
            "-1,0,0,0,100,100,1,0,1,6,3,2,85,85,360,1"
        )

    header = "\n".join(
        [
            "[Script Info]",
            "Title: Free AI Faceless Content Factory",
            "ScriptType: v4.00+",
            f"PlayResX: {width}",
            f"PlayResY: {height}",
            "WrapStyle: 0",
            "ScaledBorderAndShadow: yes",
            "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
            "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
            "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
            style_line,
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ]
    )

    events: list[str] = []
    for seg in segments:
        txt = _escape_ass_text(seg.text.strip().upper() if style_name == "bold-highlight" else seg.text.strip())
        # Gentle pop-in animation for vertical Shorts/Reels readability
        anim = r"{\fscx92\fscy92\t(0,110,\fscx100\fscy100)}" if style_name == "bold-highlight" else ""
        events.append(f"Dialogue: 0,{_fmt_ass_time(seg.start_sec)},{_fmt_ass_time(seg.end_sec)},Default,,0,0,0,,{anim}{txt}")

    out_path.write_text(header + "\n" + "\n".join(events) + "\n", encoding="utf-8")
    return out_path


def _chunk_words_to_segments(words: list[tuple[float, float, str]], max_words: int = 4) -> list[SubtitleSegment]:
    segments: list[SubtitleSegment] = []
    buf: list[tuple[float, float, str]] = []
    for w in words:
        buf.append(w)
        if len(buf) >= max_words or w[2].endswith((".", "!", "?", "।")):
            segments.append(
                SubtitleSegment(
                    index=len(segments) + 1,
                    start_sec=round(buf[0][0], 3),
                    end_sec=round(max(buf[-1][1], buf[0][0] + 0.25), 3),
                    text=" ".join(x[2].strip() for x in buf).strip(),
                )
            )
            buf = []
    if buf:
        segments.append(
            SubtitleSegment(
                index=len(segments) + 1,
                start_sec=round(buf[0][0], 3),
                end_sec=round(max(buf[-1][1], buf[0][0] + 0.25), 3),
                text=" ".join(x[2].strip() for x in buf).strip(),
            )
        )
    return segments


def _load_audio_for_whisper(audio_path: str | Path, target_sr: int = 16000):
    """Load PCM WAV as mono float32 numpy array at 16kHz to avoid PyAV API mismatches."""
    import wave

    import numpy as np

    path = Path(audio_path)
    if path.suffix.lower() != ".wav":
        return str(path)

    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())

    if sampwidth != 2:
        return str(path)

    audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    if sr != target_sr and audio.size > 0:
        new_len = max(1, int(round(audio.size * target_sr / float(sr))))
        x_old = np.linspace(0.0, 1.0, audio.size, endpoint=False)
        x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
        audio = np.interp(x_new, x_old, audio).astype(np.float32)
    return audio


def generate_subtitles(
    audio_path: str | Path,
    output_dir: str | Path,
    cfg: WhisperConfig,
    hardware: HardwareProfile,
    language: Language = Language.EN,
    style_name: str = "bold-highlight",
    width: int = 1080,
    height: int = 1920,
) -> SubtitleAsset:
    """Transcribe audio locally with faster-whisper and emit SRT + animated ASS."""
    try:
        from faster_whisper import WhisperModel  # type: ignore[import-not-found]
    except ImportError as exc:
        raise SubtitlesUnavailableError(
            "faster-whisper is not installed. Run: `pip install faster-whisper`."
        ) from exc

    model_size = hardware.recommended_whisper_model if cfg.model_size == "auto" else cfg.model_size
    device = hardware.recommended_whisper_device if cfg.device == "auto" else cfg.device
    compute_type = hardware.recommended_whisper_compute_type if cfg.compute_type == "auto" else cfg.compute_type
    whisper_lang = "hi" if language in (Language.HI, Language.HINGLISH) else "en"

    model = WhisperModel(model_size, device=device, compute_type=compute_type)
    audio_input = _load_audio_for_whisper(audio_path)
    raw_segments, _info = model.transcribe(
        audio_input,
        language=whisper_lang,
        beam_size=cfg.beam_size,
        word_timestamps=cfg.word_timestamps,
    )

    words: list[tuple[float, float, str]] = []
    fallback_segs: list[SubtitleSegment] = []
    for idx, seg in enumerate(raw_segments, start=1):
        if cfg.word_timestamps and getattr(seg, "words", None):
            for w in seg.words:
                if w.word and w.word.strip():
                    words.append((float(w.start), float(w.end), w.word.strip()))
        elif seg.text and seg.text.strip():
            fallback_segs.append(
                SubtitleSegment(
                    index=idx,
                    start_sec=round(float(seg.start), 3),
                    end_sec=round(float(seg.end), 3),
                    text=seg.text.strip(),
                )
            )

    segments = _chunk_words_to_segments(words, max_words=4) if words else fallback_segs
    if not segments:
        raise RuntimeError(f"faster-whisper returned zero subtitle segments for {audio_path}.")

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    srt_path = write_srt(segments, out_dir / "subtitles.srt")
    # Devanagari renders best with Nirmala UI on Windows if present; Arial handles Latin fallback.
    font_name = "Nirmala UI" if language == Language.HI else "Arial"
    ass_path = write_ass(
        segments,
        out_dir / "subtitles.ass",
        width=width,
        height=height,
        style_name=style_name,
        font_name=font_name,
    )

    return SubtitleAsset(
        srt_path=str(srt_path),
        ass_path=str(ass_path),
        language=whisper_lang,
        model_used=f"{model_size}/{device}/{compute_type}",
        segments=segments,
    )
