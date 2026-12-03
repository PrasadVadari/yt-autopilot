"""YT Autopilot — command line.

  python run.py check         check that everything is installed and connected
  python run.py voice-test    make Hindi voice samples (choose the best one in config.yaml)
  python run.py demo          full test video without Claude (nothing is uploaded)
  python run.py auth          connect your YouTube channel (one time, opens browser)
  python run.py produce       make new video(s) now
  python run.py resume        continue failed / interrupted videos
  python run.py publish       upload + schedule everything you approved
  python run.py analytics     refresh YouTube stats
  python run.py optimize      learn from analytics now (normally weekly, automatic)
  python run.py niche-review  monthly niche check (writes data/niche_review.json)
  python run.py dashboard     open the dashboard at http://127.0.0.1:8050
  python run.py nightly       what the scheduled night task runs
  python run.py daily         what the scheduled evening task runs
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import webbrowser

from ytauto.config import load_config
from ytauto.log import setup_logging


def cmd_check(cfg) -> int:
    from ytauto import youtube_client as ytc
    ok = True

    def line(good: bool, msg: str, fix: str = "") -> None:
        nonlocal ok
        ok &= good
        print(("  [OK]   " if good else "  [FIX]  ") + msg + ("" if good else f"\n         -> {fix}"))

    print("YT Autopilot system check\n")
    line(sys.version_info >= (3, 10), f"Python {sys.version.split()[0]}", "install Python 3.11 or 3.12")
    line(shutil.which("ffmpeg") is not None, "ffmpeg", "run setup_windows.ps1 again, then reopen PowerShell")
    line(shutil.which(cfg.get("claude.binary", "claude")) is not None, "Claude Code CLI",
         "install Claude Code and run 'claude' once to log in with your Pro plan")
    line("ANTHROPIC_API_KEY" not in os.environ, "No ANTHROPIC_API_KEY set (good: no paid API billing)",
         "remove the ANTHROPIC_API_KEY environment variable (Settings > System > Environment variables)")
    line(cfg.path(cfg.get("voice.model_path")).exists(), "Kokoro voice model", "run setup_windows.ps1 again")
    for f in ("Poppins-Bold.ttf", "NotoSansDevanagari-Bold.ttf"):
        line((cfg.fonts_dir / f).exists(), f"font {f}", "re-extract the project zip")
    has_stock = bool(os.environ.get(cfg.get("stock.pexels_api_key_env", "PEXELS_API_KEY"))) or \
        bool(os.environ.get(cfg.get("stock.pixabay_api_key_env", "PIXABAY_API_KEY")))
    if has_stock:
        line(True, "Stock footage key (Pexels or Pixabay) in .env")
    else:
        print("  [info] no stock footage key (optional): stock scenes become text cards; add PIXABAY_API_KEY to .env later")
    line(shutil.which("git") is not None, "Git (auto-updates from GitHub)", "install Git: winget install -e --id Git.Git")
    line((cfg.secrets_dir / "client_secret.json").exists(), "Google OAuth client file (secrets/client_secret.json)",
         "follow guide step 'YouTube API setup'")
    line(ytc.is_authorized(cfg), "YouTube connected", "run: python run.py auth")
    music = list(cfg.music_dir.glob("*.mp3"))
    print(f"  [info] background music tracks: {len(music)} (optional; add YouTube Audio Library mp3s to assets/music)")
    free = shutil.disk_usage(cfg.root).free / 1e9
    line(free > 10, f"free disk {free:.0f} GB", "free some disk space (need ~10 GB working space)")
    print("\nAll good!" if ok else "\nFix the [FIX] items above, then run this check again.")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="YT Autopilot")
    ap.add_argument("command", choices=["check", "voice-test", "demo", "auth", "produce", "resume", "publish",
                                        "analytics", "optimize", "niche-review", "dashboard", "nightly", "daily"])
    ap.add_argument("--count", type=int, default=None)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    setup_logging()
    cfg = load_config()

    if args.command == "check":
        return cmd_check(cfg)
    if args.command == "voice-test":
        from ytauto.agents.voice import voice_test
        files = voice_test(cfg, cfg.root / "output" / "voice_test")
        print("\nListen to these files and set the best voice/speed in config.yaml (voice.voice, voice.speed):")
        for f in files:
            print("  ", f)
        return 0
    if args.command == "auth":
        from ytauto.youtube_client import authorize_interactive
        authorize_interactive(cfg)
        print("YouTube connected.")
        return 0

    from ytauto.pipeline import Pipeline
    if args.command == "demo":
        from ytauto import mock_llm
        demo_cfg = cfg.with_overrides(mock_llm.DEMO_OVERRIDES)
        p = Pipeline(demo_cfg, mock_handler=mock_llm.handler)
        vid = p.new_video()
        ok = p.advance(vid)
        v = p.db.get_video(vid)
        print(f"\nDemo video #{vid}: {v['status']}  {v.get('error') or ''}")
        if ok:
            print(f"Open the dashboard to watch it: python run.py dashboard  (then reject the demo there)")
        return 0 if ok else 1

    from ytauto.llm import UsageLimitError
    p = Pipeline(cfg)
    try:
        if args.command == "produce":
            print("made:", p.produce(args.count))
        elif args.command == "resume":
            p.resume_failed()
        elif args.command == "publish":
            p.publish()
        elif args.command == "analytics":
            p.analytics()
        elif args.command == "optimize":
            p.optimize(force=True)
        elif args.command == "niche-review":
            from ytauto.agents.research import niche_review
            print(niche_review(cfg, p.db, p.claude))
        elif args.command == "nightly":
            p.nightly()
        elif args.command == "daily":
            p.daily()
        elif args.command == "dashboard":
            from ytauto.dashboard import serve
            url = f"http://{cfg.get('dashboard.host')}:{cfg.get('dashboard.port')}"
            print("Dashboard:", url, "(press Ctrl+C to stop)")
            if not args.no_browser:
                webbrowser.open(url)
            serve(cfg, p)
    except UsageLimitError as e:
        print("Claude Pro usage limit reached. The system will continue automatically on the next run.\n", e)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
