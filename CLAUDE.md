# YT Autopilot — notes for Claude

Owner: Prasad (complete beginner; reply in Roman Hinglish, very small steps). Channel: "Dhande Ki Baat".
Runs locally on his Windows laptop at `C:\yt-autopilot\yt-autopilot` (Asus VivoBook, Modern Standby: tasks cannot run while asleep).

- Scheduled tasks (schedule_windows.ps1): YTAutopilot-Night Tue+Fri 22:00 (`run_scheduled.bat nightly`), YTAutopilot-Evening daily 23:30 (`run_scheduled.bat daily`). run_scheduled.bat does `git pull --ff-only` + pip install first, so pushing to `main` deploys to the laptop.
- Never commit secrets: `.env`, `secrets/`, `data/*.db`, `work/`, `models/*.onnx` are git-ignored.
- Always run `python -m pytest -q` before pushing. A broken push breaks his next video run.
- Claude runs via Claude Code CLI on his Pro plan (`claude -p`), never an API key.
- On-screen text must be Latin script (Windows Pillow has no raqm); Devanagari only in narration and libass captions.
- Content rules: explanation only, no investment advice; data older than 60 days must be dated; titles/thumbnails must be true today.
