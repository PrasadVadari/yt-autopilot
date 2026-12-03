# YT Autopilot

Zero-extra-cost faceless YouTube pipeline for a Hinglish business-explainer channel.
Claude Pro (via the official Claude Code CLI) + free local tools. **Setup guide (Hindi): `SETUP_GUIDE_HI.md`**

## Architecture
```
Task Scheduler ──> run.py nightly ──> Pipeline (checkpointed, resumable)
                                      ├─ research.py   Trend (YouTube API) + Strategy (Claude + web search)
                                      ├─ script.py     Script (Claude + web) -> Critic (Claude) -> quality.py gates
                                      ├─ voice.py      Kokoro-82M ONNX, Hindi, offline CPU
                                      ├─ visuals.py    Pillow-drawn animated charts/stats/timelines + Pexels/Pixabay
                                      ├─ editor.py     FFmpeg: scenes, concat, ducked music, -14 LUFS, SRT, chapters, Shorts
                                      └─ package.py    Thumbnail + SEO (Claude)
                                      ==> awaiting_review ──(dashboard Approve)──> publisher.py (YouTube Data API)
               run.py daily  ──> publish approved + analytics.py (YouTube Analytics API) ──> optimize (Claude, weekly)
```

## Folder structure
```
run.py                 CLI (check, voice-test, demo, auth, produce, resume, publish, analytics, optimize, nightly, daily, dashboard)
config.yaml            all settings
ytauto/                code (config, db, llm, media, pipeline, dashboard, youtube_client, hindi_numbers, agents/*)
assets/fonts           Poppins + Noto Sans Devanagari (OFL)
assets/music           your YouTube Audio Library tracks
models/                Kokoro model (downloaded by setup)
secrets/               client_secret.json, token.json (never share)
work/video_NNNN/       per-video checkpoints: topic, script, audio, visuals, final.mp4, shorts, seo, thumbnail
data/ytauto.db         SQLite: videos, events (errors), metrics
logs/ytauto.log        rotating log
tests/                 pytest suite (python -m pytest -q)
```

## Safety / cost rules built in
- `ANTHROPIC_API_KEY` is stripped from Claude's environment, so it always uses the Pro subscription, never paid API.
- Claude runs in an empty temp folder with only WebSearch/WebFetch allowed.
- Nothing uploads without your approval (`publishing.require_review`).
- Quality gates: source count, no on-screen Devanagari (rendering-safe), no advice phrases, ≤45% stock footage,
  similarity check against earlier scripts, rotating narrative structures.
