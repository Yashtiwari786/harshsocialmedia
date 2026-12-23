# Free AI Faceless Content Factory — Windows Phase 1 Setup Script
# Zero paid APIs. Installs/checks local free tools only.

$ErrorActionPreference = "Continue"

Write-Host "=== Free AI Faceless Content Factory (Phase 1 Setup) ===" -ForegroundColor Cyan

# 1. Check FFmpeg
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Host "[MISSING] FFmpeg not found. Install with:" -ForegroundColor Yellow
    Write-Host "    winget install --id Gyan.FFmpeg -e"
} else {
    Write-Host "[OK] FFmpeg found: $((Get-Command ffmpeg).Source)" -ForegroundColor Green
}

# 2. Check Ollama
if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
    Write-Host "[MISSING] Ollama not found. Install with:" -ForegroundColor Yellow
    Write-Host "    winget install --id Ollama.Ollama -e"
    Write-Host "    Then pull a model matching your hardware (run 'python -m content_factory hardware'):"
    Write-Host "    ollama pull qwen3:4b   # or qwen3:1.7b for low RAM, qwen3:8b for >=8GB VRAM"
} else {
    Write-Host "[OK] Ollama found: $((Get-Command ollama).Source)" -ForegroundColor Green
}

# 3. Create Piper models directory
$piperDir = "data\models\piper"
New-Item -ItemType Directory -Force -Path $piperDir | Out-Null
New-Item -ItemType Directory -Force -Path "assets\music" | Out-Null
New-Item -ItemType Directory -Force -Path "assets\branding" | Out-Null
New-Item -ItemType Directory -Force -Path "assets\stock" | Out-Null

# 4. Python virtual environment note
Write-Host "`nInstalling Python dependencies (Phase 1)..." -ForegroundColor Cyan
Write-Host "Tip: If any wheel (ctranslate2/onnxruntime) fails on Python 3.14, create a Python 3.12 venv:"
Write-Host "    py -3.12 -m venv .venv && .\.venv\Scripts\Activate.ps1"
Write-Host "    pip install -r requirements.txt"

# 5. Download default English & Hindi Piper voice models if missing
$voices = @(
    @{
        File = "en_US-lessac-medium.onnx"
        Url  = "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/en_US-lessac-medium.onnx"
    },
    @{
        File = "en_US-lessac-medium.onnx.json"
        Url  = "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/en_US-lessac-medium.onnx.json"
    },
    @{
        File = "hi_IN-rohan-medium.onnx"
        Url  = "https://huggingface.co/rhasspy/piper-voices/resolve/main/hi/hi_IN/rohan/medium/hi_IN-rohan-medium.onnx"
    },
    @{
        File = "hi_IN-rohan-medium.onnx.json"
        Url  = "https://huggingface.co/rhasspy/piper-voices/resolve/main/hi/hi_IN/rohan/medium/hi_IN-rohan-medium.onnx.json"
    }
)

Write-Host "`nPiper voice model download commands (run once):" -ForegroundColor Cyan
foreach ($v in $voices) {
    $dest = Join-Path $piperDir $v.File
    if (Test-Path $dest) {
        Write-Host "[OK] $dest already exists." -ForegroundColor Green
    } else {
        Write-Host "    Invoke-WebRequest -Uri '$($v.Url)' -OutFile '$dest'"
    }
}

Write-Host "`nAfter installing FFmpeg, Ollama, Piper, and faster-whisper, run:" -ForegroundColor Cyan
Write-Host "    python -m content_factory doctor"
Write-Host "    python -m content_factory discover --limit 10"
Write-Host "    python -m content_factory run --language en"
