# YT Autopilot — notes for Claude

Owner: Prasad (complete beginner; reply in Roman Hinglish, very small steps). Channel: "Dhande Ki Baat".
Two modes:
- **Cloud (preferred, from 4 Dec 2026):** GitHub Actions. `.github/workflows/produce.yml` (Tue+Fri 16:30 UTC = 22:00 IST) makes the video, uploads Private, opens a "Review #N" issue; `decide.yml` applies `approve`/`reject` comments; `daily.yml` (18:00 UTC) updates the "📊 Channel status" issue (mobile dashboard). State (SQLite + JSON) lives on the `state` branch via `scripts/state.sh`. Secrets: CLAUDE_CODE_OAUTH_TOKEN, YOUTUBE_TOKEN_JSON, GOOGLE_CLIENT_SECRET_JSON, optional PIXABAY_API_KEY. Guide: CLOUD_SETUP_HI.md. Demo test: dispatch produce.yml with demo=true.
- **Laptop (fallback):** `C:\yt-autopilot\yt-autopilot` (Asus VivoBook, Modern Standby: tasks cannot run while asleep).

- Scheduled tasks (schedule_windows.ps1): YTAutopilot-Night Tue+Fri 22:00 (`run_scheduled.bat nightly`), YTAutopilot-Evening daily 23:30 (`run_scheduled.bat daily`). run_scheduled.bat does `git pull --ff-only` + pip install first, so pushing to `main` deploys to the laptop.
- Never commit secrets: `.env`, `secrets/`, `data/*.db`, `work/`, `models/*.onnx` are git-ignored.
- Always run `python -m pytest -q` before pushing. A broken push breaks his next video run.
- Claude runs via Claude Code CLI on his Pro plan (`claude -p`), never an API key.
- On-screen text must be Latin script (Windows Pillow has no raqm); Devanagari only in narration and libass captions.
- Content rules: explanation only, no investment advice; data older than 60 days must be dated; titles/thumbnails must be true today.
