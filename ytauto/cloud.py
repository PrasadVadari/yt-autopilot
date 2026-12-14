"""Cloud mode: runs inside GitHub Actions so the laptop is not needed.

Flow
  1. produce  : make the video, then upload it (and its Shorts) to YouTube as PRIVATE and open a GitHub issue
                "Review #N" that links to it. Prasad watches on the YouTube Studio app.
  2. decide   : Prasad comments `approve` or `reject` on that issue (GitHub mobile app). Approve schedules the
                private uploads with publishAt; reject deletes them.
  3. daily    : analytics + a pinned "Channel status" issue = the mobile dashboard.
State (SQLite DB + small JSON files) lives on the `state` branch, saved after every run.
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests

from .lang import caption_language
from .llm import read_json
from .log import get_logger
from . import youtube_client as ytc

log = get_logger("cloud")
API = "https://api.github.com"


# ------------------------------------------------------------------ GitHub REST helpers
def _repo() -> str:
    r = os.environ.get("GITHUB_REPOSITORY")
    if not r:
        raise RuntimeError("GITHUB_REPOSITORY not set (cloud commands run inside GitHub Actions)")
    return r


def gh(method: str, path: str, **kw):
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise RuntimeError("GITHUB_TOKEN not set")
    r = requests.request(method, f"{API}/repos/{_repo()}{path}", timeout=30,
                         headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                  "X-GitHub-Api-Version": "2022-11-28"}, **kw)
    if r.status_code >= 400:
        raise RuntimeError(f"GitHub API {method} {path} failed: {r.status_code} {r.text[:300]}")
    return r.json() if r.text else {}


def owner() -> str:
    return os.environ.get("GITHUB_REPOSITORY_OWNER") or _repo().split("/")[0]


def ist(cfg, iso: str | None) -> str:
    if not iso:
        return "—"
    try:
        dt = datetime.fromisoformat(str(iso))
        return dt.astimezone(ZoneInfo(cfg.get("publishing.timezone", "Asia/Kolkata"))).strftime("%a %d %b, %I:%M %p")
    except Exception:
        return str(iso)


# ------------------------------------------------------------------ review upload
GLOBAL_PAUSE_LABEL = "paused-all"


def channel_label(cfg) -> str | None:
    """Issues of the first channel carry no channel label (as in v1); every other channel's issues carry ch:<id>."""
    from .config import DEFAULT_CHANNEL
    return None if cfg.channel_id == DEFAULT_CHANNEL else f"ch:{cfg.channel_id}"


def issue_labels(cfg, kind: str) -> list[str]:
    lab = channel_label(cfg)
    return [kind] + ([lab] if lab else [])


CHANNEL_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


def channel_from_labels(labels) -> str | None:
    for lab in labels or []:
        lab = str(lab).strip()
        if lab.startswith("ch:") and CHANNEL_ID.match(lab[3:]):
            return lab[3:]
    return None


DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


NIGHT_START, NIGHT_END = (21, 30), (6, 0)  # India time: videos are made only at night (office rule)
MAX_CHANNELS_PER_NIGHT = 2  # YouTube API: 1 long + 1 Short ~4,050 of 10,000 units a day


def in_night_window(now: datetime | None = None) -> bool:
    t = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("Asia/Kolkata"))
    hm = (t.hour, t.minute)
    return hm >= NIGHT_START or hm < NIGHT_END


def week_start(now: datetime | None = None) -> datetime:
    """Monday 06:00 India time of the current production week (the weekly cap counts from here)."""
    t = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("Asia/Kolkata")) - timedelta(hours=6)
    monday = (t - timedelta(days=t.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return monday + timedelta(hours=6)


def production_day(now: datetime | None = None) -> str:
    """The production night a run belongs to. Tries run 22:00-02:00 India time, so 6 hours are taken off:
    a 01:00 Wednesday try still counts as Tuesday night."""
    now = now or datetime.now(timezone.utc)
    return DAYS[(now.astimezone(ZoneInfo("Asia/Kolkata")) - timedelta(hours=6)).weekday()]


def plan_channels(channels: list[dict], requested: str = "", now: datetime | None = None,
                  paused_all: bool = False, mode: str = "produce") -> list[str]:
    """Which channels make a video in this run. A manual run names one channel; a scheduled run takes every
    active channel whose production night is today. `pause all` stops every channel.
    mode "all" (daily update): every active channel, paused or not (dashboards and uploads keep working)."""
    if mode == "all":
        return [c["id"] for c in channels if c.get("active")]
    if paused_all:
        return []
    ids = {c["id"] for c in channels}
    if requested:
        return [requested] if requested in ids else []
    now = now or datetime.now(timezone.utc)
    if not in_night_window(now):
        return []  # GitHub can start a 22:00 run 10+ hours late; never make videos in office hours
    day = production_day(now)
    yesterday = production_day(now - timedelta(days=1))
    active = [c for c in channels if c.get("active")]
    tonight = [c["id"] for c in active if day in (c.get("days") or ["Tue", "Fri"])]
    # a night GitHub skipped (its run came after 06:00) is made up tonight; the 30-hour guard in the precheck
    # stops a second video for a night that did run
    missed = [c["id"] for c in active if yesterday in (c.get("days") or ["Tue", "Fri"]) and c["id"] not in tonight]
    return (tonight + missed)[:MAX_CHANNELS_PER_NIGHT]


def upload_for_review(cfg, db, vid: int) -> int | None:
    """Uploads a finished video + Shorts as Private and opens the review issue. Returns the issue number."""
    from .agents.publisher import _extras, _upload

    v = db.get_video(vid)
    if v["status"] != "awaiting_review":
        return None
    wd = cfg.path(v["workdir"])
    seo = read_json(wd / "seo.json")
    if not (wd / "inspection.json").exists():
        from .agents import inspector
        try:
            inspector.run(cfg, db, vid)
        except Exception as e:  # an inspector crash must never pass a video
            from .llm import write_json
            write_json(wd / "inspection.json", {"ok": False, "problems": [f"inspector crashed: {e}"], "warnings": []})
    yt = ytc.youtube(cfg)
    if not v.get("youtube_id"):
        yid = _upload(yt, cfg, wd / "final.mp4", seo["title"], seo["description"], seo["tags"], None)
        for n in _extras(yt, wd, yid, wd / seo["thumbnail"], wd / "captions_hi.srt", caption_language(cfg)):
            db.event("WARNING", n, vid, "review-upload")
        db.update_video(vid, youtube_id=yid)
        db.event("INFO", f"uploaded private for review: {yid}", vid, "review-upload")
    yid = db.get_video(vid)["youtube_id"]
    for sh in sorted(db.list_videos(kind="short", parent_id=vid), key=lambda x: x["id"]):
        if sh.get("youtube_id") or sh["status"] != "awaiting_review":
            continue
        sm = sh["meta"]
        title = (sm.get("title") or sm.get("hook_text") or seo["title"])[:90]
        if "#shorts" not in title.lower():
            title = f"{title} #Shorts"
        from .lang import ai_disclosure, full_video_line
        desc = f"{sm.get('hook_text', '')}\n\n{full_video_line(cfg, yid)}\n\n{ai_disclosure(cfg)}\n#Shorts"
        syid = _upload(yt, cfg, wd / sm["file"], title, desc, seo["tags"][:10], None)
        for n in _extras(yt, wd, syid, None, (wd / sm["file"]).parent / "captions.srt", caption_language(cfg)):
            db.event("WARNING", n, sh["id"], "upload")
        db.update_video(sh["id"], youtube_id=syid, title=title)
    v = db.get_video(vid)
    if v["meta"].get("issue"):
        return v["meta"]["issue"]
    insp = read_json(wd / "inspection.json", {}) or {}
    if insp.get("ok") and not cfg.get("publishing.require_review", True):
        # review switched off for this channel and the inspector passed: schedule it now, no notification
        lines = schedule_approved(cfg, db, vid, "auto: inspector passed")
        db.merge_meta(vid, auto_published=True)
        db.event("INFO", "auto-scheduled (inspector passed, review off): " + " | ".join(lines), vid, "review")
        return None
    issue = gh("POST", "/issues", json={"title": f"Review #{vid}: {seo['title']}"[:250],
                                        "body": review_body(cfg, db, vid), "labels": issue_labels(cfg, "review")})
    db.merge_meta(vid, issue=issue["number"])
    db.event("INFO", f"review issue #{issue['number']} opened", vid, "review-upload")
    return issue["number"]


def review_body(cfg, db, vid: int) -> str:
    v = db.get_video(vid)
    wd = cfg.path(v["workdir"])
    script = read_json(wd / "script.json", {}) or {}
    render = read_json(wd / "render.json", {}) or {}
    seo = read_json(wd / "seo.json", {}) or {}
    shorts = sorted(db.list_videos(kind="short", parent_id=vid), key=lambda x: x["id"])
    insp = read_json(wd / "inspection.json", {}) or {}
    from .agents.inspector import summary_md
    lines = [
        f"@{owner()} naya video review ke liye taiyaar hai.",
        "",
        summary_md(insp),
        "",
        f"**Title:** {seo.get('title', '')}",
        f"**Length:** {round((render.get('seconds') or 0) / 60, 1)} min",
        "",
        "### Dekhein (YouTube Studio app mein, abhi Private hai)",
        f"- Long video: https://studio.youtube.com/video/{v.get('youtube_id')}/edit · https://youtu.be/{v.get('youtube_id')}",
    ]
    for i, sh in enumerate(shorts, 1):
        if sh.get("youtube_id"):
            lines.append(f"- Short {i}: https://youtu.be/{sh['youtube_id']} ({sh.get('title', '')})")
    lines += ["", "### Check karein (~15 min)",
              "1. Video 1.5x par dekhein: awaaz aur visuals theek?",
              "2. Neeche ke sources mein 2–3 bade numbers milayein, aur unki **date** dekhein.",
              "3. Title aaj ke din sach hai?",
              "", "### Faisla",
              "Is issue par comment karein: **`approve`** (schedule ho jayega) ya **`reject`** (video delete ho jayega).",
              "", f"### Summary\n{script.get('summary', '')}", "", "### Sources"]
    for s in (script.get("sources") or [])[:15]:
        lines.append(f"- [{s.get('title', '')}]({s.get('url', '')}) — {s.get('used_for', '')}")
    return "\n".join(lines)[:60000]


# ------------------------------------------------------------------ decision
DECISION = re.compile(r"^\s*(approve|approved|ok|reject|rejected)\b", re.I)


def parse_decision(comment: str) -> tuple[str | None, str]:
    m = DECISION.search(comment or "")
    if not m:
        return None, ""
    word = m.group(1).lower()
    note = (comment or "")[m.end():].strip()
    return ("approve" if word in ("approve", "approved", "ok") else "reject"), note


CONTROL = re.compile(r"^\s*(pause|resume|start|stop)\b\s*(all|automation|videos?|channel|this)?\s*$", re.I | re.M)


def parse_control(comment: str) -> str | None:
    """Mobile commands on a status issue: "pause all" / "resume all" (every channel) or
    "pause" / "resume" / "pause channel" (only this channel). Also "stop" / "start"."""
    m = CONTROL.search(comment or "")
    if not m:
        return None
    return "pause" if m.group(1).lower() in ("pause", "stop") else "resume"


def control_scope(comment: str) -> str:
    m = CONTROL.search(comment or "")
    word = (m.group(2) or "").lower() if m else ""
    return "all" if word in ("all", "automation") else "channel"


def globally_paused(fail_safe: bool = True) -> bool:
    """`pause all` puts the paused-all label on a status issue; it stops every channel until `resume all`.
    If GitHub cannot answer, production treats it as paused (fail_safe) - a missed video is better than
    using Claude when he asked us to stop."""
    try:
        return bool(gh("GET", f"/issues?labels={GLOBAL_PAUSE_LABEL}&state=open&per_page=1"))
    except Exception as e:
        log.warning("global pause check failed: %s", e)
        return fail_safe


def is_paused(db, check_global: bool = False, fail_safe: bool = True) -> bool:
    return bool(db.kv_get("paused", False)) or (check_global and globally_paused(fail_safe))


def apply_control(cfg, db, issue_number: int, comment: str) -> str:
    cmd = parse_control(comment)
    if not cmd:
        return "ignored"
    scope = control_scope(comment)
    if scope == "channel":
        db.kv_set("paused", cmd == "pause")
    elif cmd == "resume":
        db.kv_set("paused", False)  # v1 kept `pause all` in this channel's switch; clear it too
    db.event("INFO", f"{'all channels' if scope == 'all' else 'channel'} {'paused' if cmd == 'pause' else 'resumed'} "
                     f"from mobile", None, "control")
    if scope == "all":
        try:
            if cmd == "pause":
                gh("POST", f"/issues/{issue_number}/labels", json={"labels": [GLOBAL_PAUSE_LABEL]})
            else:
                for it in gh("GET", f"/issues?labels={GLOBAL_PAUSE_LABEL}&state=open&per_page=20") or []:
                    gh("DELETE", f"/issues/{it['number']}/labels/{GLOBAL_PAUSE_LABEL}")
        except Exception as e:
            log.warning("global pause label change failed: %s", e)
    who = "Sabhi channels" if scope == "all" else f"Channel **{cfg.get('channel.name', cfg.channel_id)}**"
    undo = "resume all" if scope == "all" else "resume"
    msg = (f"⏸ **{who} paused.** Koi naya video nahi banega (Claude ka use bhi nahi hoga) jab tak aap "
           f"`{undo}` nahi likhte. Pehle se scheduled videos apne time par public honge."
           if cmd == "pause" else
           f"▶️ **{who} resumed.** Agle scheduled din se video phir se banenge.")
    try:
        gh("POST", f"/issues/{issue_number}/comments", json={"body": msg})
    except Exception as e:
        log.warning("could not reply on #%s: %s", issue_number, e)
    return cmd


def videos_this_week(db, now: datetime | None = None) -> int:
    """Long videos made in this production week (Mon-Sun). A rolling 7 days blocked a whole week after the
    5 Dec double video, so the cap now resets every Monday."""
    cutoff = week_start(now)
    n = 0
    for v in db.list_videos(kind="long"):
        try:
            t = datetime.fromisoformat(str(v.get("created_at")).replace("Z", "+00:00"))
        except ValueError:
            continue
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        if t >= cutoff and v.get("status") not in NOT_MADE:
            n += 1
    return n


def schedule_approved(cfg, db, vid: int, note: str = "", yt=None) -> list[str]:
    """Gives the video and its Shorts their public times (same rules for a human approve and auto-publish)."""
    from .agents.publisher import next_long_slot, schedule_existing, short_slots
    yt = yt or ytc.youtube(cfg)
    v = db.get_video(vid)
    shorts = sorted(db.list_videos(kind="short", parent_id=vid), key=lambda x: x["id"])
    mine = {x.get("youtube_id") for x in [v, *shorts]}
    extra = foreign_slots(yt, db, exclude=mine)
    slot = next_long_slot(cfg, db, extra=extra)
    schedule_existing(yt, cfg, v["youtube_id"], slot)
    db.update_video(vid, status="scheduled", publish_at=slot.replace(microsecond=0).isoformat(), review_note=note)
    lines = [f"✅ Approved. Long video public hoga: **{ist(cfg, slot.isoformat())}**"]
    live = [s for s in shorts if s.get("youtube_id")]
    for sh, sslot in zip(live, short_slots(cfg, db, slot, len(live), extra=extra)):
        schedule_existing(yt, cfg, sh["youtube_id"], sslot)
        db.update_video(sh["id"], status="scheduled", publish_at=sslot.replace(microsecond=0).isoformat())
        lines.append(f"- Short: {sh.get('title', '')} → **{ist(cfg, sslot.isoformat())}**")
    return lines


def apply_decision(cfg, db, issue_number: int, comment: str) -> str:
    from .agents.publisher import delete_video, next_long_slot, schedule_existing, short_slots

    decision, note = parse_decision(comment)
    if not decision:
        return "ignored"
    vids = [v for v in db.list_videos(kind="long") if v["meta"].get("issue") == issue_number]
    if not vids:
        gh("POST", f"/issues/{issue_number}/comments", json={"body": "⚠️ Is issue ka video database mein nahi mila."})
        return "not-found"
    v = vids[0]
    vid = v["id"]
    if v["status"] != "awaiting_review":
        gh("POST", f"/issues/{issue_number}/comments", json={"body": f"Yeh video pehle se **{v['status']}** hai."})
        return "already"
    yt = ytc.youtube(cfg)
    shorts = sorted(db.list_videos(kind="short", parent_id=vid), key=lambda x: x["id"])
    if decision == "approve":
        lines = schedule_approved(cfg, db, vid, note, yt)
        db.event("INFO", f"approved via issue #{issue_number}", vid, "review")
    else:
        for x in [v, *shorts]:
            if x.get("youtube_id"):
                try:
                    delete_video(yt, x["youtube_id"])
                except Exception as e:
                    db.event("WARNING", f"delete failed: {e}", x["id"], "review")
            db.update_video(x["id"], status="rejected", review_note=note)
        lines = ["❌ Rejected. Private uploads YouTube se delete kar diye gaye."]
        if note:
            lines.append(f"Note: {note}")
        db.event("INFO", f"rejected via issue #{issue_number}: {note}", vid, "review")
    gh("POST", f"/issues/{issue_number}/comments", json={"body": "\n".join(lines)})
    gh("PATCH", f"/issues/{issue_number}", json={"state": "closed"})
    return decision


# a cloud run keeps no media, so these half-made videos are abandoned by cloud-produce: they do not count
INTERRUPTED = ("voiced", "visuals_ready", "rendered", "packaged")
NOT_MADE = ("failed",) + INTERRUPTED


def produce_blocker(cfg, db, force: bool = False) -> str | None:
    """Why tonight's run must NOT make a video (None = go). Same rules for the precheck and cloud-produce."""
    if is_paused(db, check_global=True):
        return "automation paused from mobile (comment `resume` / `resume all` on the status issue)"
    if force:
        return None
    night = (datetime.now(timezone.utc).astimezone(ZoneInfo("Asia/Kolkata")) - timedelta(hours=6)).date().isoformat()
    if night in [str(x) for x in (cfg.get("limits.skip_nights", []) or [])]:
        return f"night {night} is kept free on purpose (limits.skip_nights: remakes or art budget)"
    cap = int(cfg.get("limits.max_long_videos_per_week", 2))
    if videos_this_week(db) >= cap:
        return f"weekly limit reached ({cap} long videos in 7 days) - protects Claude usage for office work"
    hours = float(cfg.get("limits.min_hours_between_videos", 30))
    recent = recent_long_video(db, hours=hours)
    if recent:
        # GitHub can start a scheduled run hours late (5 Dec: a 5-hour-late run made an extra video); 13 Dec:
        # channels that make a video every night use 18 h (still stops retries and late runs of the same night)
        return f"video #{recent['id']} was already made at {recent['created_at']} (guard {hours:g} h)"
    return None


def recent_long_video(db, hours: float = 30):
    """The newest long video created within `hours`, if any (guards against late or duplicate cron runs)."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    for v in sorted(db.list_videos(kind="long"), key=lambda x: x["id"], reverse=True):
        ts = v.get("created_at")
        if not ts:
            continue
        try:
            t = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        except ValueError:
            continue
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        if t >= cutoff and v.get("status") not in NOT_MADE:
            return v
    return None


def foreign_slots(yt, db, exclude=()) -> set[str]:
    """Publish times already taken on YouTube by videos this database does not manage."""
    try:
        sched = ytc.channel_scheduled_times(yt)
    except Exception as e:
        log.warning("could not read channel schedule: %s", e)
        return set()
    known = {v.get("youtube_id") for v in db.list_videos() if v.get("youtube_id")} - set(exclude)
    return {iso for yid, iso in sched.items() if yid not in known and yid not in exclude}


def fix_slot_clashes(cfg, db, yt=None) -> list[str]:
    """Moves our scheduled (not yet public) videos off slots that another channel video already uses.
    A clashing long video gets the next free long slot and its Shorts follow it."""
    from .agents.publisher import next_long_slot, schedule_existing, short_slots
    yt = yt or ytc.youtube(cfg)
    try:
        sched = ytc.channel_scheduled_times(yt)
    except Exception as e:
        log.warning("could not read channel schedule: %s", e)
        return []
    ours = {v.get("youtube_id") for v in db.list_videos() if v.get("youtube_id")}
    foreign = {iso for yid, iso in sched.items() if yid not in ours}
    now = datetime.now(timezone.utc).isoformat()
    msgs: list[str] = []
    for v in db.list_videos(kind="long", status="scheduled"):
        if not v.get("publish_at") or v["publish_at"] <= now:
            continue
        shorts = sorted([s for s in db.list_videos(kind="short", parent_id=v["id"])
                         if s.get("youtube_id") and s["status"] == "scheduled" and (s.get("publish_at") or "") > now],
                        key=lambda x: x["id"])
        if v["publish_at"] not in foreign and not any(s["publish_at"] in foreign for s in shorts):
            continue
        for x in [v, *shorts]:  # free our own slots before choosing new ones
            db.update_video(x["id"], status="awaiting_review")
        slot = next_long_slot(cfg, db, extra=foreign)
        schedule_existing(yt, cfg, v["youtube_id"], slot)
        db.update_video(v["id"], status="scheduled", publish_at=slot.replace(microsecond=0).isoformat())
        lines = [f"🔁 Slot clash theek kiya. Long video ab public hoga: **{ist(cfg, slot.isoformat())}**"]
        for sh, sslot in zip(shorts, short_slots(cfg, db, slot, len(shorts), extra=foreign)):
            schedule_existing(yt, cfg, sh["youtube_id"], sslot)
            db.update_video(sh["id"], status="scheduled", publish_at=sslot.replace(microsecond=0).isoformat())
            lines.append(f"- Short: {sh.get('title', '')} → **{ist(cfg, sslot.isoformat())}**")
        db.event("INFO", "rescheduled to avoid slot clash", v["id"], "schedule")
        issue = v["meta"].get("issue")
        if issue:
            try:
                gh("POST", f"/issues/{issue}/comments", json={"body": "\n".join(lines)})
            except Exception as e:
                log.warning("could not comment on #%s: %s", issue, e)
        msgs.append("\n".join(lines))
    return msgs


# ------------------------------------------------------------------ mobile dashboard
def status_markdown(cfg, db) -> str:
    from .agents.analytics import summary
    s = summary(cfg, db)
    metrics = db.video_metrics_map()
    rev = s["revenue_28d_inr"] if s["revenue_28d_inr"] is not None else s["estimated_revenue_28d_inr"]
    rev_label = "Revenue (actual)" if s["revenue_28d_inr"] is not None else "Estimated revenue if monetized"
    subs, hours = s["subscribers"] or 0, s["watch_hours_long_365d"] or 0
    now = datetime.now(timezone.utc).isoformat()
    paused = is_paused(db, check_global=True, fail_safe=False)
    try:
        wf_on = gh("GET", "/actions/workflows/produce.yml").get("state") == "active"
    except Exception:
        wf_on = True
    if not wf_on:
        state_line = "> ⏸ **Video banana abhi band hai** (naya whiteboard style tayyar ho raha hai)."
    elif paused:
        state_line = "> ⏸ **Automation PAUSED** — comment `resume all` here to start again."
    else:
        state_line = "> ▶️ Automation on. Comment `pause all` here to stop new videos (e.g. when you need Claude for office)."
    out = [f"_Updated: {ist(cfg, now)} (India time)_", "", state_line, "",
           "| | |", "|---|---|",
           f"| Subscribers | **{subs}** / 1,000 ({min(100, subs / 10):.0f}%) |",
           f"| Long-form watch hours (365 days) | **{hours}** / 8,000 ({min(100, hours / 80):.1f}%) |",
           f"| Views, last 28 days | **{s['views_28d']}** |",
           f"| {rev_label}, 28 days | **₹{rev:,.0f}** |",
           "| Claude use, last 7 days (this channel) | {calls} calls · {minutes} min · {output_tokens:,} output tokens |"
           .format(**claude_usage_week(db)), "",
           "### Videos", "| # | Type | Title | Status | Public (IST) | Views | Avg watched | Still watching at 30 s |",
           "|---|---|---|---|---|---|---|---|"]
    for v in db.list_videos(limit=20):
        m = metrics.get(v.get("youtube_id") or "", {})
        title = (v.get("title") or v.get("topic") or "-").replace("|", "/")[:70]
        issue = v["meta"].get("issue")
        st = v["status"] + (f" ([#{issue}](../issues/{issue}))" if issue and v["status"] == "awaiting_review" else "")
        ret = db.kv_get(f"retention:{v.get('youtube_id')}", {}) or {} if v.get("youtube_id") else {}
        pct = f"{round(m['avg_view_pct'])}%" if m and m.get("avg_view_pct") is not None else ""
        r30 = f"{round(ret['r30'] * 100)}%" if ret.get("r30") is not None else ""
        out.append(f"| {v['id']} | {v['kind']} | {title} | {st} | {ist(cfg, v.get('publish_at')) if v.get('publish_at') else ''} "
                   f"| {m.get('views', '') if m else ''} | {pct} | {r30} |")
    errs = [e for e in db.events(limit=200) if e["level"] in ("ERROR", "WARNING")][:6]
    out += ["", "### Recent errors / warnings"]
    out += [f"- {ist(cfg, e['ts'])} · {e.get('step') or ''}: {e['message'][:200]}" for e in errs] or ["- none ✅"]
    out += ["", "CTR / impressions are not in the API: check them in the YouTube Studio app."]
    return "\n".join(out)


def update_status_issue(cfg, db) -> None:
    body = status_markdown(cfg, db)
    lab = channel_label(cfg)
    found = gh("GET", f"/issues?labels=status{',' + lab if lab else ''}&state=open&per_page=30") or []
    # the first channel's dashboard is the status issue without any ch: label
    mine = [it for it in found
            if channel_from_labels([(x.get("name") if isinstance(x, dict) else x) for x in it.get("labels", [])]) == (lab[3:] if lab else None)]
    if mine:
        gh("PATCH", f"/issues/{mine[0]['number']}", json={"body": body})
    else:
        title = "📊 Channel status (dashboard)" if not lab else f"📊 {cfg.get('channel.name', cfg.channel_id)} — status (dashboard)"
        gh("POST", "/issues", json={"title": title, "body": body, "labels": issue_labels(cfg, "status")})


def record_claude_usage(db, entries: list[dict]) -> None:
    """Keeps every Claude call of this channel (task, seconds, tokens) in the database, last 400 calls."""
    if not entries:
        return
    log_ = db.kv_get("claude_usage_log", []) or []
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    log_ += [{"ts": now, "task": e.get("task"), "seconds": e.get("seconds"), "out": e.get("output_tokens"),
              "in": e.get("input_tokens"), "cache": e.get("cache_read_tokens")} for e in entries]
    db.kv_set("claude_usage_log", log_[-400:])


def claude_usage_week(db, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    cut = now - timedelta(days=7)
    rows = []
    for e in db.kv_get("claude_usage_log", []) or []:
        try:
            if datetime.fromisoformat(e["ts"]) >= cut:
                rows.append(e)
        except (KeyError, ValueError):
            continue
    return {"calls": len(rows), "minutes": round(sum(float(e.get("seconds") or 0) for e in rows) / 60, 1),
            "output_tokens": int(sum(int(e.get("out") or 0) for e in rows))}


def check_reminders(cfg, db, now: datetime | None = None) -> list[str]:
    """Alarm 30 days before a login (token) expires; at most once a week per reminder."""
    from datetime import date
    now = now or datetime.now(timezone.utc)
    out = []
    for r in cfg.get("reminders", []) or []:
        try:
            exp = date.fromisoformat(str(r["expires"]))
        except (KeyError, ValueError):
            continue
        left = (exp - now.date()).days
        if left > 30:
            continue
        key = f"reminder_sent:{r['name']}:{r['expires']}"
        last = db.kv_get(key)
        if last and (now - datetime.fromisoformat(last)).days < 7:
            continue
        when = f"{left} din me khatam hoga ({exp.isoformat()})" if left >= 0 else f"{-left} din pehle khatam ho chuka ({exp.isoformat()})"
        raise_alarm(cfg, f"Login renew karna hai: {r['name']}",
                    f"**{r['name']}** {when}.\n\nKya karna hai: {r.get('how', '')}\n\n"
                    "Renew karne ke baad `config.yaml` me `reminders` ki date badal do (ya Claude ko bolo).")
        db.kv_set(key, now.replace(microsecond=0).isoformat())
        out.append(r["name"])
    return out


def explain_error(err) -> str:
    """What went wrong and what to do, in plain words for the phone."""
    t = f"{type(err).__name__}: {err}".lower()
    if ("oauth" in t or "401" in t or "authentication" in t or "invalid api key" in t) and "claude" in t:
        return ("Claude ka login (CLAUDE_CODE_OAUTH_TOKEN) kaam nahi kar raha. Laptop par `claude setup-token` "
                "chalakar naya token GitHub secret me update karna hoga.")
    if "invalid_grant" in t or "refresherror" in t or "token has been expired or revoked" in t:
        return ("YouTube login toot gaya (token expire ya permission hata di gayi). Laptop par is channel ka "
                "`run.py auth` dobara karke GitHub secret update karna hoga.")
    if "quotaexceeded" in t or "quota" in t and "youtube" in t:
        return "YouTube ki roz ki API limit khatam. Kal apne aap dobara koshish hogi, kuch karne ki zaroorat nahi."
    if "usagelimit" in t or "usage limit" in t or "rate limit" in t:
        return "Claude ki usage limit khatam. Agli koshish ya agli raat video apne aap banega."
    if "uploadlimitexceeded" in t:
        return "YouTube ne aaj ke uploads rok diye (daily upload limit). Kal apne aap dobara koshish hogi."
    return "Anjaan galti. Claude se ye issue dikhakar theek karwa lein."


def raise_alarm(cfg, title: str, body: str) -> int | None:
    """⚠️ issue on the phone (with @mention) when something breaks. Same problem again = a comment on the open
    issue, so the phone is not flooded. Never raises."""
    try:
        lab = channel_label(cfg)
        name = cfg.get("channel.name", cfg.channel_id)
        full_title = f"⚠️ {name}: {title}"[:250]
        found = gh("GET", f"/issues?labels=problem{',' + lab if lab else ''}&state=open&per_page=30") or []
        same = [i for i in found if i.get("title") == full_title]
        run = os.environ.get("GITHUB_SERVER_URL", "https://github.com") + "/" + os.environ.get("GITHUB_REPOSITORY", "") \
            + "/actions/runs/" + os.environ.get("GITHUB_RUN_ID", "") if os.environ.get("GITHUB_RUN_ID") else ""
        text = body + (f"\n\nRun: {run}" if run else "")
        try:  # tells the workflow's own failure step that the phone already got a clear message
            open("/tmp/ytauto_alarm_sent", "w").close()
        except OSError:
            pass
        if same:
            gh("POST", f"/issues/{same[0]['number']}/comments", json={"body": "Phir hua:\n\n" + text})
            return same[0]["number"]
        issue = gh("POST", "/issues", json={"title": full_title, "labels": issue_labels(cfg, "problem"),
                                            "body": f"@{owner()} {text}\n\nTheek hone ke baad ye issue band kar dein."})
        return issue.get("number")
    except Exception as e:
        log.error("could not raise alarm: %s", e)
        return None


def report_failure(cfg, db, where: str, err: Exception) -> None:
    """Puts a clear error on the status issue and raises a ⚠️ issue on the phone."""
    db.event("ERROR", f"{where}: {err}", None, where)
    raise_alarm(cfg, f"{where} fail hua", f"**Kya hua:** {explain_error(err)}\n\n**Technical:** `{str(err)[:400]}`")
    try:
        update_status_issue(cfg, db)
    except Exception as e:  # never hide the original error
        log.error("could not update status issue: %s", e)


def check_missed_nights(cfg, db, channel: dict | None = None, now: datetime | None = None) -> list[str]:
    """After a production night has ended (06:00 IST), alarm if that night made no long video for this channel
    (not paused, weekly cap not reached). The next night tries to make it up; this only tells Prasad."""
    now = now or datetime.now(timezone.utc)
    days = (channel or {}).get("days") or cfg.get("production.days") or ["Tue", "Fri"]
    if not cfg.get("active", True) or is_paused(db, check_global=True, fail_safe=True):
        return []
    ist = ZoneInfo("Asia/Kolkata")
    out = []
    for back in (1, 2):
        night = (now.astimezone(ist) - timedelta(hours=6) - timedelta(days=back)).date()
        if DAYS[night.weekday()] not in days:
            continue
        since = str((channel or {}).get("active_since") or cfg.get("active_since", "") or "")
        if since and night.isoformat() < since:
            continue  # the channel was not switched on yet
        start = datetime(night.year, night.month, night.day, 21, 30, tzinfo=ist)
        end = start + timedelta(hours=8, minutes=30)
        if now < end:
            continue
        key = f"missed_alarm:{night.isoformat()}"
        if db.kv_get(key):
            continue
        made = False
        for v in db.list_videos(kind="long"):
            try:
                t = datetime.fromisoformat(str(v.get("created_at")).replace("Z", "+00:00"))
            except ValueError:
                continue
            if t.tzinfo is None:
                t = t.replace(tzinfo=timezone.utc)
            if start <= t <= end + timedelta(days=1) and v.get("status") not in NOT_MADE:
                made = True
        db.kv_set(key, True)
        if not made and videos_this_week(db, now) < int(cfg.get("limits.max_long_videos_per_week", 2)):
            msg = (f"{DAYS[night.weekday()]} {night.isoformat()} ki raat video nahi bana. Agli raat bharpai ki koshish "
                   "hogi. Do raat lagatar aisa ho to GitHub par 'Make video' ke runs dekhein ya Claude se check karwayein.")
            raise_alarm(cfg, f"{night.isoformat()} ki raat video nahi bana", msg)
            out.append(msg)
    return out


def pending_review_uploads(db) -> list[int]:
    return [v["id"] for v in db.list_videos(kind="long", status="awaiting_review") if not v["meta"].get("issue")]
