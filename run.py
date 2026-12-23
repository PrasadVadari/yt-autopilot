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

  Cloud (GitHub Actions) commands:
  python run.py cloud-produce   make a video, upload Private, open a review issue
  python run.py cloud-decide    apply an approve/reject comment (ISSUE_NUMBER, COMMENT_BODY env vars)
  python run.py cloud-daily     analytics + refresh the status issue
  python run.py cloud-demo      demo video in the cloud without Claude or YouTube (setup test)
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


def _pilot_reuse_dir():
    """PILOT_REUSE_RAW "repo:<folder>" = a script kept in the repo; otherwise the downloaded earlier pilot."""
    raw = os.environ.get("PILOT_REUSE_RAW", "").strip()
    if raw.startswith("repo:"):
        return raw[5:].strip() or None
    return os.environ.get("PILOT_REUSE_DIR", "").strip() or None


def main() -> int:
    ap = argparse.ArgumentParser(description="YT Autopilot")
    ap.add_argument("command", choices=["check", "voice-test", "demo", "auth", "produce", "resume", "publish",
                                        "analytics", "optimize", "niche-review", "dashboard", "nightly", "daily",
                                        "cloud-produce", "cloud-decide", "cloud-daily", "cloud-demo", "cloud-pilot",
                                        "cloud-plan", "cloud-onboard", "cloud-precheck",
                                        "cloud-reschedule", "cloud-ai-label-off", "cloud-remake"])
    ap.add_argument("--count", type=int, default=None)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    setup_logging()
    # a comment on a channel's issue carries a ch:<id> label; that picks the channel for cloud-decide
    if not os.environ.get("YT_CHANNEL"):
        from ytauto.cloud import channel_from_labels
        ch = channel_from_labels(os.environ.get("ISSUE_LABELS", "").split(","))
        if ch:
            os.environ["YT_CHANNEL"] = ch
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

    if args.command == "cloud-plan":
        return cmd_cloud_plan(cfg)
    if args.command == "cloud-onboard":
        return cmd_cloud_onboard(cfg)
    if args.command == "cloud-precheck":
        return cmd_cloud_precheck(cfg)
    if args.command == "cloud-reschedule":
        return cmd_cloud_reschedule(cfg)
    if args.command == "cloud-ai-label-off":
        return cmd_cloud_ai_label_off(cfg)
    if args.command == "cloud-remake":
        return cmd_cloud_remake(cfg)
    from ytauto.pipeline import Pipeline
    if args.command.startswith("cloud-"):
        return cloud_main(cfg, args.command)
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


def _forced() -> bool:
    return os.environ.get("FORCE_PRODUCE", "").lower() in ("1", "true", "yes")


def cmd_cloud_precheck(cfg) -> int:
    """Cheap check before the heavy setup (FFmpeg, voice model, Claude Code): will cloud-produce make a video?
    Saves GitHub minutes on the 2nd/3rd nightly tries, which normally just skip. Changes nothing."""
    from ytauto import cloud
    from ytauto.db import DB
    blocker = cloud.produce_blocker(cfg, DB(cfg.data_dir / "ytauto.db"), force=_forced())
    if not blocker and str(cfg.get("production.visual", "board")) == "cinema":
        # 15 Dec: two videos were made at 00:10 while Cloudflare was used up -> no AI pictures at all. A cinema
        # video is only made when pictures can be drawn; the next try (or night) makes it instead.
        from ytauto import aiart
        blocker = aiart.window_blocker()
        if not blocker:
            ok, msg = aiart.probe()
            if not ok:
                blocker = msg
    print("precheck:", f"skip ({blocker})" if blocker else "go")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"go={'false' if blocker else 'true'}\n")
            f.write(f"engine={cfg.get('voice.engine', 'kokoro')}\n")
    return 0


def _same_time(a, b) -> bool:
    from datetime import datetime
    try:
        return bool(a) and datetime.fromisoformat(str(a)) == datetime.fromisoformat(str(b))
    except ValueError:
        return False


def cmd_cloud_reschedule(cfg) -> int:
    """Moves an already scheduled long video and its Shorts to a new public time, given in India time.
    Env: VIDEO_ID (number from the dashboard), PUBLISH_AT_IST ("2026-12-06 18:30")."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from ytauto import cloud
    from ytauto import youtube_client as ytc
    from ytauto.agents.publisher import schedule_existing
    from ytauto.db import DB
    _write_cloud_secrets(cfg)
    db = DB(cfg.data_dir / "ytauto.db")
    vid = int(os.environ["VIDEO_ID"])
    when = datetime.strptime(os.environ["PUBLISH_AT_IST"].strip(), "%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo("Asia/Kolkata"))
    v = db.get_video(vid)
    if not v or v["status"] != "scheduled" or not v.get("youtube_id"):
        raise SystemExit(f"video {vid} is not a scheduled video")
    iso = when.astimezone(ZoneInfo("UTC")).replace(microsecond=0).isoformat()
    left = (when - datetime.now(ZoneInfo("Asia/Kolkata"))).total_seconds()
    already = _same_time(v.get("publish_at"), iso)
    # 20 Dec (Prasad): a Short goes public together with its long video. If the long video already has this
    # time, only its Shorts are moved, so a few minutes of notice are enough.
    if left < (3 * 60 if already else 15 * 60):
        raise SystemExit("new time must be at least 15 minutes from now")
    yt = ytc.youtube(cfg)
    if not already:
        schedule_existing(yt, cfg, v["youtube_id"], when)
        db.update_video(vid, publish_at=iso)
        db.event("INFO", f"rescheduled to {when.isoformat()} by Prasad", vid, "review")
    print(f"video {vid} ({v['youtube_id']}) now public at {when.isoformat()}")
    for sh in db.list_videos(kind="short", parent_id=vid, status="scheduled"):
        if not sh.get("youtube_id") or _same_time(sh.get("publish_at"), iso):
            continue
        schedule_existing(yt, cfg, sh["youtube_id"], when)
        db.update_video(sh["id"], publish_at=iso)
        db.event("INFO", f"short moved with its long video to {when.isoformat()}", sh["id"], "review")
        print(f"short {sh['id']} ({sh['youtube_id']}) now public at {when.isoformat()}")
    try:
        cloud.update_status_issue(cfg, db)
    except Exception as e:
        print("dashboard not updated:", e)
    return 0


def cmd_cloud_ai_label_off(cfg) -> int:
    """Turns the 'altered or synthetic content' disclosure off on this channel's uploaded videos. Our videos are
    drawn animation with a narrator who is not a real person, which YouTube does not require to be disclosed.
    Keeps every other status field (private / scheduled time / public) exactly as it is."""
    from ytauto import youtube_client as ytc
    from ytauto.agents.package import OLD_DISCLOSURES
    from ytauto.db import DB
    _write_cloud_secrets(cfg)
    db = DB(cfg.data_dir / "ytauto.db")
    yt = ytc.youtube(cfg)
    ids = [v["youtube_id"] for v in db.list_videos() if v.get("youtube_id")]
    keep = ("privacyStatus", "publishAt", "selfDeclaredMadeForKids", "embeddable", "license", "publicStatsViewable")
    changed = 0
    for i in range(0, len(ids), 50):
        for item in yt.videos().list(part="status", id=",".join(ids[i:i + 50])).execute().get("items", []):
            st = item["status"]
            if st.get("containsSyntheticMedia") is False:  # the API often leaves this field out: then set it
                continue
            body = {k: st[k] for k in keep if k in st}
            body["containsSyntheticMedia"] = False
            yt.videos().update(part="status", body={"id": item["id"], "status": body}).execute()
            changed += 1
            print("AI label off:", item["id"], st.get("privacyStatus"), st.get("publishAt", ""))
        # drop the old "AI voice" sentence from descriptions (YouTube may add the label because of it)
        for item in yt.videos().list(part="snippet", id=",".join(ids[i:i + 50])).execute().get("items", []):
            sn = item["snippet"]
            desc = sn.get("description", "")
            new = desc
            for old in OLD_DISCLOSURES:
                new = new.replace(old, "")
            if new == desc:
                continue
            body = {k: sn[k] for k in ("title", "categoryId", "tags", "defaultLanguage", "defaultAudioLanguage") if k in sn}
            body["description"] = new
            yt.videos().update(part="snippet", body={"id": item["id"], "snippet": body}).execute()
            print("description cleaned:", item["id"])
    print(f"{changed} videos changed")
    return 0


def cmd_cloud_remake(cfg) -> int:
    """Makes a video waiting for review again from its saved script, voice text and SEO (after an engine fix):
    deletes the old private uploads, closes the old review, then voice -> visuals -> render -> Shorts -> new
    thumbnail -> upload -> new review with a fresh inspection. No Claude call (the script and SEO are reused).
    Env: VIDEO_ID; optional THUMB_TEXT, THUMB_HIGHLIGHT, THUMB_PHOTO (photo search), THUMB_FACE."""
    from ytauto import cloud
    from ytauto import whiteboard as wb
    from ytauto import youtube_client as ytc
    from ytauto.agents import package
    from ytauto.agents.publisher import delete_video
    from ytauto.llm import read_json, write_json
    from ytauto.pipeline import Pipeline
    _write_cloud_secrets(cfg)
    p = Pipeline(cfg)
    db = p.db
    vid = int(os.environ["VIDEO_ID"])
    v = db.get_video(vid)
    retry = v and v["status"] == "failed" and v["meta"].get("remake")
    if not v or v["kind"] != "long" or not (v["status"] == "awaiting_review" or retry):
        raise SystemExit(f"video {vid} is not a long video waiting for review")
    wd = cfg.path(v["workdir"])
    seo = read_json(wd / "seo.json")
    script = read_json(wd / "script.json")
    if not seo or not script:
        raise SystemExit("saved script / seo missing: cannot remake without Claude")
    shorts = db.list_videos(kind="short", parent_id=vid)
    # remember the old uploads; they are deleted only after the new video is ready
    old = v["meta"].get("remake") or {"issue": v["meta"].get("issue"),
                                       "youtube_ids": [x["youtube_id"] for x in [v, *shorts] if x.get("youtube_id")]}
    meta = dict(v["meta"])
    meta.pop("issue", None)
    meta["remake"] = old
    db.update_video(vid, status="scripted", step=None, attempts=0, error=None, youtube_id=None, meta=meta)
    for x in shorts:
        m = dict(x["meta"])
        m.pop("issue", None)
        db.update_video(x["id"], status="packaged", youtube_id=None, meta=m)
    # the media files are not kept between cloud runs: drop the step outputs so every media step really runs again
    for f in ("inspection.json", "voice.json", "visuals.json", "render.json", "shorts.json", "thumbnail.jpg"):
        (wd / f).unlink(missing_ok=True)
    # 14 Dec: the title Prasad asked for (TITLE input), or the topic's own name for hand-picked topics
    new_title = os.environ.get("TITLE", "").strip() or package.queued_title(wd)
    if new_title and new_title != seo.get("title"):
        seo["title_options"] = [new_title] + [t for t in seo.get("title_options", []) if t != new_title]
        seo["title"] = new_title
        db.update_video(vid, title=new_title)
    if os.environ.get("THUMB_TEXT") and "/" in os.environ["THUMB_TEXT"]:
        # 14 Dec: new words for the cinema thumbnail, lines split by "/" ("THEY WANT YOU / TO SKIP THE GYM")
        parts = [x.strip() for x in os.environ["THUMB_TEXT"].split("/") if x.strip()][:3]
        styles = ["plain", "box_red", "outline_yellow"]
        tidea = dict(script.get("thumbnail_idea") or {})
        tidea["lines"] = [{"text": t, "style": styles[i]} for i, t in enumerate(parts)]
        tidea.pop("arrow", None)
        tidea.pop("sticker", None)
        script["thumbnail_idea"] = tidea
        write_json(wd / "script.json", script)
        (wd / "art" / "thumb_v2.jpg").unlink(missing_ok=True)
    # new thumbnail first, so the package step keeps the saved SEO and does not ask Claude again
    wb.apply_theme(cfg.get("look.theme"))
    text = os.environ.get("THUMB_TEXT") or seo.get("thumbnail_text") or seo["title"]
    hl = os.environ.get("THUMB_HIGHLIGHT") or seo.get("thumbnail_highlight") or ""
    thumb = None
    if os.environ.get("THUMB_PHOTO"):
        from ytauto.thumb_photo import make_photo_thumbnail
        used = set(db.kv_get("thumb_photos_used", []) or [])
        res = make_photo_thumbnail(cfg, wd, text, hl, script, os.environ["THUMB_PHOTO"],
                                   os.environ.get("THUMB_FACE", "surprised"), used, seed=vid + 1)
        if res:
            thumb, credits = res
            db.kv_set("thumb_photos_used", sorted(used)[-500:])
            seo["thumbnail_photos"] = credits
    if thumb is None and str(cfg.get("production.visual", "board")) == "cinema":
        from ytauto.thumb_cinema import make_thumbnail_v2
        try:
            thumb = make_thumbnail_v2(cfg, wd, script)   # host acting in the scene + styled words (Cloudflare)
        except Exception as e:
            print("cinema thumbnail failed (using the simple one):", e)
    if thumb is None:
        thumb = package.make_bold_thumbnail(cfg, wd, text, hl, script)
    seo["thumbnail"] = thumb.name
    write_json(wd / "seo.json", seo)
    if not p.advance(vid):
        v = db.get_video(vid)
        cloud.raise_alarm(cfg, f"remake of video #{vid} failed (old video kept)",
                          f"**Step:** {v.get('step')}\n\n`{str(v.get('error'))[:400]}`")
        return 1
    yt = ytc.youtube(cfg)
    for yid in old.get("youtube_ids") or []:
        try:
            delete_video(yt, yid)
        except Exception as e:
            print("delete failed (continuing):", e)
    if old.get("issue"):
        cloud.gh("POST", f"/issues/{old['issue']}/comments",
                 json={"body": "🔁 Yeh video engine fix ke saath dobara bani (wahi script). Purani private upload delete; nayi review alag issue me hai."})
        cloud.gh("PATCH", f"/issues/{old['issue']}", json={"state": "closed"})
    meta = db.get_video(vid)["meta"]
    meta.pop("remake", None)
    db.update_video(vid, meta=meta)
    print("review issue:", cloud.upload_for_review(cfg, db, vid))
    return 0


def cmd_cloud_plan(cfg) -> int:
    """Prints (and writes to GITHUB_OUTPUT) the JSON list of channels that make a video in this run."""
    import json as _json
    from ytauto import cloud
    from ytauto.config import list_channels
    requested = os.environ.get("PLAN_CHANNEL", "").strip()
    chans = list_channels(cfg.root)
    mode = os.environ.get("PLAN_MODE", "produce").strip() or "produce"
    due = cloud.plan_channels(chans, requested=requested, mode=mode,
                              paused_all=mode == "produce" and bool(os.environ.get("GITHUB_TOKEN")) and cloud.globally_paused())
    print("channels:", ", ".join(f"{c['id']}({'on' if c['active'] else 'off'} {'/'.join(c['days'] or [])})" for c in chans))
    print("production night:", cloud.production_day(), "-> due:", due or "none")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"channels={_json.dumps(due)}\n")
            f.write(f"any={'true' if due else 'false'}\n")
    return 0


def cmd_cloud_onboard(cfg) -> int:
    """New-channel issue form -> channels/<id>.yaml (off); `activate` / `deactivate` comments switch it.
    The workflow commits the file afterwards."""
    import re as _re
    from ytauto import cloud, onboard
    from ytauto.config import channel_files
    num = int(os.environ["ISSUE_NUMBER"])
    comment = os.environ.get("COMMENT_BODY", "")

    def reply(msg: str) -> None:
        cloud.gh("POST", f"/issues/{num}/comments", json={"body": msg})

    if not comment:  # issue opened
        form = onboard.parse_form(os.environ.get("ISSUE_BODY", ""))
        problems = onboard.validate(form, set(channel_files(cfg.root)))
        if problems:
            reply("❌ Channel nahi bana. Issue ko edit karke theek karein, phir naya issue kholein:\n- " + "\n- ".join(problems))
            return 0
        cid = form["id"].strip().lower()
        from ytauto.config import load_config as _lc
        others = [_lc(channel=c) for c in channel_files(cfg.root)]
        onboard.write_channel(cfg.root, onboard.channel_yaml(
            form, {o.get("look.theme", "paper") for o in others}, {o.get("voice.voice", "") for o in others}), cid, num)
        cloud.gh("POST", f"/issues/{num}/labels", json={"labels": [f"ch:{cid}"]})
        reply(onboard.next_steps(cid, form["name"].strip()))
        print("created channel", cid)
        return 0
    m = _re.match(r"^\s*(activate|deactivate)\b", comment, _re.I)
    labels = [x.strip() for x in os.environ.get("ISSUE_LABELS", "").split(",")]
    cid = cloud.channel_from_labels(labels)
    if not m or not cid or cid not in channel_files(cfg.root):
        print("ignored comment")
        return 0
    on = m.group(1).lower() == "activate"
    onboard.set_active(cfg.root, cid, on)
    reply(f"▶️ Channel `{cid}` **ON** — apni production raat par video banega (review ke baad hi upload)." if on else
          f"⏸ Channel `{cid}` **OFF** — naya video nahi banega. Wapas chalu karne ke liye `activate` likhein.")
    print(("activated " if on else "deactivated ") + cid)
    return 0


def _write_cloud_secrets(cfg) -> None:
    """GitHub secrets arrive as environment variables; write them where the code expects files."""
    # ALL_SECRETS (toJSON(secrets)) lets each channel pick its own token secret by name.
    import json as _json
    try:
        allsec = _json.loads(os.environ.get("ALL_SECRETS", "") or "{}")
    except ValueError:
        allsec = {}
    token_name = cfg.get("auth.youtube_token_secret", "YOUTUBE_TOKEN_JSON")
    client_name = cfg.get("auth.client_secret_secret", "GOOGLE_CLIENT_SECRET_JSON")
    cfg.secrets_dir.mkdir(parents=True, exist_ok=True)
    for env, name in ((client_name, "client_secret.json"), (token_name, "token.json")):
        val = (allsec.get(env) or os.environ.get(env, "")).strip()
        if val:
            (cfg.secrets_dir / name).write_text(val, encoding="utf-8")


def cloud_main(cfg, command: str) -> int:
    from ytauto import cloud
    from ytauto.llm import UsageLimitError
    from ytauto.pipeline import Pipeline

    if command == "cloud-demo":
        from ytauto import mock_llm
        p = Pipeline(cfg.with_overrides(mock_llm.DEMO_OVERRIDES), mock_handler=mock_llm.handler)
        vid = p.new_video()
        ok = p.advance(vid)
        v = p.db.get_video(vid)
        print(f"CLOUD DEMO video #{vid}: {v['status']} {v.get('error') or ''}")
        return 0 if ok else 1

    _write_cloud_secrets(cfg)
    if command == "cloud-pilot":
        from ytauto import pilot
        src = os.environ.get("PILOT_SOURCE", "").strip()
        visual = os.environ.get("PILOT_VISUAL", "").strip()
        if visual:
            cfg = cfg.with_overrides({"production.visual": visual})
        rep = pilot.run(cfg, label=os.environ.get("PILOT_LABEL", "v3-whiteboard") or "v3-whiteboard", source_id=int(src) if src else None,
                        voice=os.environ.get("PILOT_VOICE", "").strip() or None,
                        upload=os.environ.get("PILOT_UPLOAD", "true").strip().lower() != "false",
                        reuse_dir=_pilot_reuse_dir(),
                        shorts=os.environ.get("PILOT_SHORTS", "false").strip().lower() == "true")
        print("pilot issue:", rep.get("issue"), "youtube:", rep.get("youtube_id"))
        return 0
    p = Pipeline(cfg)
    if command == "cloud-decide":
        labels = [x.strip() for x in os.environ.get("ISSUE_LABELS", "").split(",") if x.strip()]
        if "status" in labels:  # mobile commands on the dashboard issue
            result = cloud.apply_control(cfg, p.db, int(os.environ["ISSUE_NUMBER"]), os.environ.get("COMMENT_BODY", ""))
        else:
            result = cloud.apply_decision(cfg, p.db, int(os.environ["ISSUE_NUMBER"]), os.environ.get("COMMENT_BODY", ""))
        print("decision:", result)
        try:
            cloud.update_status_issue(cfg, p.db)
        except Exception as e:
            print("status issue update failed:", e)
        return 0

    rc = 0
    try:
        from ytauto.agents import publisher
        publisher.mark_published(p.db)
        p.analytics()
        if command == "cloud-produce":
            # Cloud runs keep only JSON between runs (no audio/video files), so a video that failed after the
            # script step cannot be resumed: it is abandoned and a fresh video is made instead.
            for v in p.db.list_videos(kind="long", status="failed"):
                if v.get("step") not in ("research", "script") and v.get("attempts", 0) < 3:
                    p.db.update_video(v["id"], attempts=3)
            for v in p.db.list_videos(kind="long", status=list(cloud.INTERRUPTED)):
                p.db.update_video(v["id"], status="failed", attempts=3, error="interrupted cloud run (media not kept)")
            blocker = cloud.produce_blocker(cfg, p.db, force=_forced())
            if blocker:
                print("skip:", blocker)
                p.db.event("INFO", f"produce skipped: {blocker}", None, "produce")
                return 0
            try:
                p.optimize()
                # a video stopped by the Claude limit (research/script) is finished first; then no second video
                # is started in the same run (one long video per channel per night)
                resumable = [v["id"] for v in p.db.list_videos(kind="long", status="failed")
                             if v.get("step") in ("research", "script") and v.get("attempts", 0) < 3]
                p.resume_failed()
                before = {v["id"] for v in p.db.list_videos(kind="long")}
                if resumable and any(p.db.get_video(i)["status"] not in ("failed",) for i in resumable):
                    made = [i for i in resumable if p.db.get_video(i)["status"] == "awaiting_review"]
                    print("resumed:", made)
                else:
                    made = p.produce()
                print("made:", made)
                new = [v for v in p.db.list_videos(kind="long") if v["id"] not in before]
                waiting = len(p.db.list_videos(kind="long", status="awaiting_review"))
                if not new and waiting >= 4:
                    cloud.raise_alarm(cfg, "review ruka hua hai, naya video nahi bana",
                                      f"{waiting} video aapke review (approve/reject) ka intezaar kar rahe hain. "
                                      "Jab tak review nahi hote, naya video nahi banega.")
                for v in new:
                    if v["id"] not in made:
                        cloud.raise_alarm(cfg, f"video #{v['id']} nahi ban paaya",
                                          f"**Step:** {v.get('step') or v.get('status')}\n\n**Kya hua:** "
                                          f"{cloud.explain_error(v.get('error') or '')}\n\n**Technical:** "
                                          f"`{str(v.get('error') or '')[:400]}`")
                        rc = 1
            except UsageLimitError as e:
                cloud.report_failure(cfg, p.db, "produce", e)
                rc = 1
            finally:
                cloud.record_claude_usage(p.db, getattr(p.claude, "usage", []))
            for vid in cloud.pending_review_uploads(p.db):
                try:
                    print("review issue:", cloud.upload_for_review(cfg, p.db, vid))
                except Exception as e:
                    p.db.update_video(vid, status="failed", step="review-upload", attempts=3, error=str(e)[:2000])
                    cloud.report_failure(cfg, p.db, "review-upload", e)
                    rc = 1
        if command in ("cloud-daily", "cloud-produce"):
            try:
                for m in cloud.fix_slot_clashes(cfg, p.db):
                    print(m)
            except Exception as e:
                cloud.report_failure(cfg, p.db, "slot-check", e)
        if command == "cloud-daily":
            publisher.post_pinned_comments(cfg, p.db)
            from ytauto.config import list_channels
            me = next((c for c in list_channels(cfg.root) if c["id"] == cfg.channel_id), None)
            for m in cloud.check_missed_nights(cfg, p.db, me):
                print("missed night:", m)
            if cfg.channel_id == "dhande":  # logins are shared; remind from one channel only
                for m in cloud.check_reminders(cfg, p.db):
                    print("reminder:", m)
    except Exception as e:
        cloud.report_failure(cfg, p.db, command, e)
        rc = 1
    finally:
        try:
            cloud.update_status_issue(cfg, p.db)
        except Exception as e:
            print("status issue update failed:", e)
    return rc


if __name__ == "__main__":
    sys.exit(main())
