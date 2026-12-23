"""Local Text-to-Speech via OHF-Voice/Piper1-gpl.

Features:
- Uses installed `piper` CLI binary or Python `piper` (`PiperVoice`) API.
- Supports Hindi, English, and Hinglish (with Devanagari-converted text).
- Adjustable speaking speed (`length_scale`).
- Audio normalization (FFmpeg loudnorm or pure-Python WAV peak normalization fallback).
- Tracks voice model license metadata so commercial use can be verified.
- Never fakes TTS output when Piper or a voice model is missing.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np

from content_factory.config import TTSConfig
from content_factory.models import Language, VoiceAsset


class TTSUnavailableError(RuntimeError):
    """Raised when OHF-Voice/Piper1-gpl or the requested voice model is missing."""


def resolve_piper_bin() -> str | None:
    env_bin = os.environ.get("PIPER_BIN")
    if env_bin and Path(env_bin).exists():
        return env_bin
    return shutil.which(env_bin or "piper")


def resolve_voice_model(cfg: TTSConfig, language: Language) -> tuple[Path, str]:
    profile = cfg.voices.get(language.value) or cfg.voices.get("en")
    if not profile:
        raise TTSUnavailableError(f"No Piper voice configured for language '{language.value}'.")
    model_path = Path(cfg.models_dir) / profile.model
    return model_path, profile.license


def read_model_license(model_path: Path, fallback_license: str) -> str:
    meta_path = Path(f"{model_path}.json")
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(meta, dict):
                for key in ("license", "dataset", "copyright"):
                    if meta.get(key):
                        return f"{fallback_license} (meta.{key}={meta[key]})"
        except Exception:
            pass
    return fallback_license


def get_wav_info(wav_path: Path) -> tuple[float, int]:
    """Return (duration_sec, sample_rate) for a WAV file."""
    with wave.open(str(wav_path), "rb") as wf:
        frames = wf.getnframes()
        rate = wf.getframerate()
        return round(frames / float(rate), 3), int(rate)


def normalize_wav_peak(input_wav: Path, output_wav: Path, target_dbfs: float = -1.5) -> None:
    """Pure-Python WAV peak normalization using numpy (works even without FFmpeg)."""
    with wave.open(str(input_wav), "rb") as wf:
        params = wf.getparams()
        raw = wf.readframes(wf.getnframes())

    if params.sampwidth != 2:
        # Copy untouched if non-16-bit PCM
        output_wav.write_bytes(input_wav.read_bytes())
        return

    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
    peak = float(np.max(np.abs(samples))) if samples.size else 0.0
    if peak > 0:
        target_amp = 32767.0 * (10.0 ** (target_dbfs / 20.0))
        gain = min(target_amp / peak, 8.0)  # cap gain to avoid boosting pure noise floor
        samples = np.clip(samples * gain, -32767.0, 32767.0)

    with wave.open(str(output_wav), "wb") as out:
        out.setparams(params)
        out.writeframes(samples.astype(np.int16).tobytes())


def normalize_audio(input_wav: Path, output_wav: Path, target_lufs: float = -16.0) -> bool:
    """Normalize narration audio with FFmpeg loudnorm when available, else WAV peak normalization."""
    ffmpeg = shutil.which(os.environ.get("FFMPEG_BIN", "ffmpeg"))
    if ffmpeg:
        proc = subprocess.run(
            [
                ffmpeg,
                "-y",
                "-i",
                str(input_wav),
                "-af",
                f"loudnorm=I={target_lufs}:TP=-1.5:LRA=11",
                "-ar",
                "44100",
                "-ac",
                "1",
                str(output_wav),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0 and output_wav.exists() and output_wav.stat().st_size > 0:
            return True
    normalize_wav_peak(input_wav, output_wav)
    return True


def synthesize_voice(
    text: str,
    language: Language,
    output_dir: str | Path,
    cfg: TTSConfig,
    length_scale: float | None = None,
    stem: str = "narration",
) -> VoiceAsset:
    """Synthesize narration audio locally using OHF-Voice/Piper1-gpl."""
    cleaned = text.strip()
    if not cleaned:
        raise ValueError("Cannot synthesize empty narration text.")

    model_path, fallback_license = resolve_voice_model(cfg, language)
    if not model_path.exists():
        profile = cfg.voices.get(language.value) or cfg.voices.get("en")
        hint = f"\nDownload URL: {profile.download_url}" if profile and profile.download_url else ""
        raise TTSUnavailableError(
            f"Piper voice model not found at {model_path}.{hint}\n"
            f"Also download the matching .onnx.json config file into {cfg.models_dir}."
        )

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_wav = out_dir / f"{stem}_raw.wav"
    final_wav = out_dir / f"{stem}.wav"
    speed = length_scale if length_scale is not None else cfg.default_length_scale

    piper_bin = resolve_piper_bin()
    if piper_bin:
        cmd = [
            piper_bin,
            "--model",
            str(model_path),
            "--output_file",
            str(raw_wav),
            "--length_scale",
            str(speed),
        ]
        proc = subprocess.run(cmd, input=cleaned, text=True, encoding="utf-8", capture_output=True, check=False)
        if proc.returncode != 0 or not raw_wav.exists():
            raise TTSUnavailableError(f"Piper CLI failed (exit {proc.returncode}): {proc.stderr.strip()}")
    else:
        try:
            from piper import PiperVoice  # type: ignore[import-not-found]
        except ImportError as exc:
            raise TTSUnavailableError(
                "OHF-Voice/Piper1-gpl is not installed. Run: `pip install piper-tts` (or add `piper.exe` to PATH)."
            ) from exc

        voice = PiperVoice.load(str(model_path))
        with wave.open(str(raw_wav), "wb") as wf:
            voice.synthesize_wav(cleaned, wf)

    normalized = normalize_audio(raw_wav, final_wav, target_lufs=cfg.target_lufs)
    duration_sec, sample_rate = get_wav_info(final_wav)
    license_info = read_model_license(model_path, fallback_license)

    return VoiceAsset(
        audio_path=str(final_wav),
        raw_audio_path=str(raw_wav),
        engine="piper",
        model_name=model_path.name,
        model_license=license_info,
        language=language,
        length_scale=speed,
        duration_sec=duration_sec,
        sample_rate=sample_rate,
        normalized=normalized,
    )
