"""Hardware-aware detection & model recommendation (Windows + Linux).

Inspects RAM, GPU/VRAM, CPU cores, and disk space before downloading or selecting models,
so the pipeline never selects a model that the machine cannot run safely.
"""

from __future__ import annotations

import ctypes
import os
import platform
import shutil
import subprocess
from pathlib import Path

from content_factory.models import GPUInfo, HardwareProfile


def _detect_ram_windows() -> tuple[float, float] | None:
    if platform.system() != "Windows":
        return None
    try:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            gb = 1024**3
            return round(stat.ullTotalPhys / gb, 2), round(stat.ullAvailPhys / gb, 2)
    except Exception:
        return None
    return None


def _detect_ram_linux() -> tuple[float, float] | None:
    meminfo = Path("/proc/meminfo")
    if not meminfo.exists():
        return None
    try:
        values: dict[str, int] = {}
        for line in meminfo.read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) >= 2:
                values[parts[0].rstrip(":")] = int(parts[1])
        total_kb = values.get("MemTotal", 0)
        avail_kb = values.get("MemAvailable", values.get("MemFree", 0))
        if total_kb > 0:
            kb_to_gb = 1024**2
            return round(total_kb / kb_to_gb, 2), round(avail_kb / kb_to_gb, 2)
    except Exception:
        return None
    return None


def detect_ram_gb() -> tuple[float, float]:
    """Return (total_gb, available_gb). Returns (0.0, 0.0) if undetectable."""
    return _detect_ram_windows() or _detect_ram_linux() or (0.0, 0.0)


def detect_gpu() -> GPUInfo:
    """Detect NVIDIA GPU via nvidia-smi, falling back cleanly to CPU/unknown."""
    nvidia_smi = shutil.which("nvidia-smi")
    if nvidia_smi:
        try:
            proc = subprocess.run(
                [
                    nvidia_smi,
                    "--query-gpu=name,memory.total",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                first_line = proc.stdout.strip().splitlines()[0]
                parts = [p.strip() for p in first_line.split(",")]
                if len(parts) >= 2:
                    vram_mb = float(parts[1])
                    return GPUInfo(
                        vendor="nvidia",
                        name=parts[0],
                        vram_gb=round(vram_mb / 1024.0, 2),
                        cuda_available=True,
                    )
        except Exception:
            pass
    return GPUInfo(vendor="cpu", name="No NVIDIA GPU detected (CPU fallback)", vram_gb=0.0, cuda_available=False)


def recommend_models(ram_total_gb: float, gpu: GPUInfo, disk_free_gb: float) -> tuple[str, str, str, str, bool, list[str]]:
    """Choose safe quantized Qwen3 + faster-whisper settings for detected hardware.

    Returns: (ollama_model, whisper_model, whisper_device, whisper_compute_type, low_resource_mode, notes)
    """
    notes: list[str] = []
    vram = gpu.vram_gb if gpu.cuda_available else 0.0

    if vram >= 12.0 and disk_free_gb >= 15.0:
        ollama_model = "qwen3:14b"
        whisper_model = "medium"
        whisper_device = "cuda"
        whisper_compute_type = "float16"
        low_resource = False
        notes.append(f"NVIDIA GPU with {vram:.1f} GB VRAM detected: full-quality local mode enabled.")
    elif vram >= 7.5 and disk_free_gb >= 10.0:
        ollama_model = "qwen3:8b"
        whisper_model = "small"
        whisper_device = "cuda"
        whisper_compute_type = "float16"
        low_resource = False
        notes.append(f"NVIDIA GPU with {vram:.1f} GB VRAM detected: balanced 8B local mode enabled.")
    elif vram >= 4.0 and disk_free_gb >= 6.0:
        ollama_model = "qwen3:4b"
        whisper_model = "small"
        whisper_device = "cuda"
        whisper_compute_type = "int8_float16"
        low_resource = True
        notes.append(f"NVIDIA GPU with {vram:.1f} GB VRAM detected: quantized 4B low-VRAM mode enabled.")
    elif ram_total_gb >= 24.0 and disk_free_gb >= 10.0:
        ollama_model = "qwen3:8b"
        whisper_model = "small"
        whisper_device = "cpu"
        whisper_compute_type = "int8"
        low_resource = True
        notes.append("No usable NVIDIA GPU; using CPU with >=24 GB RAM (qwen3:8b + Whisper small int8).")
    elif ram_total_gb >= 12.0 and disk_free_gb >= 6.0:
        ollama_model = "qwen3:4b"
        whisper_model = "base"
        whisper_device = "cpu"
        whisper_compute_type = "int8"
        low_resource = True
        notes.append("CPU low-resource mode: qwen3:4b + Whisper base int8. Image generation skipped.")
    else:
        ollama_model = "qwen3:1.7b"
        whisper_model = "tiny"
        whisper_device = "cpu"
        whisper_compute_type = "int8"
        low_resource = True
        notes.append("Ultra-low-resource mode: qwen3:1.7b + Whisper tiny int8. Keep one model loaded at a time.")

    if disk_free_gb < 10.0:
        notes.append(f"Low disk warning: only {disk_free_gb:.1f} GB free. Clean old renders before downloading large models.")

    if not gpu.cuda_available:
        notes.append("No CUDA GPU detected: ComfyUI image generation will be skipped; using motion graphics & local assets.")

    return ollama_model, whisper_model, whisper_device, whisper_compute_type, low_resource, notes


def detect_hardware(target_path: Path | None = None) -> HardwareProfile:
    """Detect current system hardware and return recommended model settings."""
    check_path = target_path or Path.cwd()
    du = shutil.disk_usage(check_path)
    disk_total_gb = round(du.total / (1024**3), 2)
    disk_free_gb = round(du.free / (1024**3), 2)
    ram_total_gb, ram_available_gb = detect_ram_gb()
    gpu = detect_gpu()
    ollama_model, whisper_model, whisper_device, whisper_compute_type, low_resource, notes = recommend_models(
        ram_total_gb, gpu, disk_free_gb
    )

    return HardwareProfile(
        os_name=f"{platform.system()} {platform.release()}",
        cpu_cores=os.cpu_count() or 1,
        ram_total_gb=ram_total_gb,
        ram_available_gb=ram_available_gb,
        disk_free_gb=disk_free_gb,
        disk_total_gb=disk_total_gb,
        gpu=gpu,
        low_resource_mode=low_resource,
        recommended_ollama_model=ollama_model,
        recommended_whisper_model=whisper_model,
        recommended_whisper_device=whisper_device,
        recommended_whisper_compute_type=whisper_compute_type,
        notes=notes,
    )
