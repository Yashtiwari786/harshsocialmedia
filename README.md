# Free AI Faceless Content Factory — v1.1

Fully self-hosted, **zero-paid-API** AI faceless content automation platform for **YouTube Shorts**, **Instagram Reels**, and **Facebook Reels**.

## All 5 Phases Complete

1. **CLI Pipeline (`discover → research → script → voice → subtitles → visuals → render`)**
   - Free Google Trends RSS, Google News RSS, BBC/Hindu/NASA public RSS feeds with ranking & sensitivity flags
   - Local **Ollama** (`qwen3:4b` auto-selected for detected RAM/VRAM) with source-backed fact verification & `keep_alive: 0` model unloading
   - **EN / HI / Hinglish** short-form script generator (3 hook options, template rotation, `--user-take`, Hinglish→Devanagari dictionary)
   - Local **OHF-Voice/Piper1-gpl** TTS with loudness normalization & license tracking
   - Local **faster-whisper** subtitles (`SRT` + animated vertical `ASS`)
   - **FFmpeg** 1080×1920 H.264/AAC 30 FPS renderer with Ken Burns motion, optional logo & music
2. **Dark-Themed Dashboard (`Next.js 15 + TypeScript + Tailwind CSS` + `FastAPI`)**
   - Localhost-bound (`127.0.0.1`) with PBKDF2-SHA256 + HMAC `HttpOnly` login
   - **Today** screen: stats, hardware profile, **Generate Now**, **Approve All**, **Daily ZIP**
   - Video modal: 9:16 MP4 preview, cover poster, script/hook editor, "Add my take", verified citations, sensitivity warnings, SRT/ASS/MP4 downloads
3. **Quality Gate & APScheduler Daily Automation**
   - Blocks approval on missing fact URLs, `< 2` independent news sources, ≥ 70% 30-day script similarity, missing licenses, silent/clipped audio, overflowing subtitles, or wrong resolution/duration
   - APScheduler daily batch with retries, duplicate prevention, missed-job catch-up at startup, and old-render cleanup
4. **Official Publishing (`YouTube`, `Facebook Page Reels`, `Instagram Reels`)**
   - **Fernet-encrypted OAuth vault** (`data/secrets/oauth_tokens.enc`, gitignored) with token expiry warnings
   - YouTube `containsSyntheticMedia` flag + unaudited-private warning
   - Facebook Pages only + 3–90s duration validation + 3-step resumable upload
   - Instagram Professional resumable upload (**no public URL needed**) + publishing quota check
   - One-Click **Approve & Upload**, duplicate-post protection via stored post IDs, and **retry only failed platform**
5. **ComfyUI GPU Visuals & Analytics Learning Loop**
   - Local ComfyUI client (`127.0.0.1:8188`) that automatically skips on CPU-only machines and falls back to motion graphics
   - Analytics tracker comparing topic category, hook style, duration bucket, and posting hour with approval-gated ranking suggestions

## Quick Start (Windows)

```powershell
# Terminal 1 — FastAPI backend (prints generated first-run login password)
$env:PYTHONPATH="src"
python -m content_factory serve --host 127.0.0.1 --port 8000

# Terminal 2 — Next.js dashboard
cd dashboard
npm run start
```
Open **http://127.0.0.1:3000** in your browser.

## Docker Compose (Optional)

```bash
docker compose up --build -d
```

## CLI Reference

```powershell
$env:PYTHONPATH="src"
python -m content_factory hardware
python -m content_factory doctor
python -m content_factory discover --limit 10
python -m content_factory run --language en
python -m content_factory run --language hi
python -m content_factory run --language hinglish --user-take "Your perspective"
python -m content_factory resume <job_id>
python -m content_factory quality <job_id>
python -m content_factory scheduler --hour 6 --minute 0
python -m content_factory cleanup --days 14
python -m content_factory analytics
```

## Tests

```powershell
$env:PYTHONPATH="src"
python -m pytest -v   # 26 passed
```
