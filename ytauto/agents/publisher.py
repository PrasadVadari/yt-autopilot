"""Publishing agent: uploads approved videos through the official YouTube Data API (free quota) and schedules them
with publishAt. Also sets the custom thumbnail, uploads Hindi captions and marks AI (synthetic) content.
Shorts are uploaded after their long video, on the following days, linking back to it."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from ..lang import ai_disclosure, caption_language, full_video_line
from ..llm import read_json
from ..log import get_logger
from .. import youtube_client as ytc

log = get_logger("publisher")
DAYS = {"Mon": 0, "Tue": 1, "Wed": 2, "Thu": 3, "Fri": 4, "Sat": 5, "Sun": 6}


def _used_slots(db, extra=None) -> set[str]:
    used = {v["publish_at"] for v in db.list_videos(status=["scheduled", "published"]) if v.get("publish_at")}
    return used | set(extra or ())


def next_long_slot(cfg, db, now: datetime | None = None, extra=None) -> datetime:
    tz = ZoneInfo(cfg.get("publishing.timezone", "Asia/Kolkata"))
    now = (now or datetime.now(timezone.utc)).astimezone(tz)
    hh, mm = map(int, str(cfg.get("publishing.long_video_time", "18:30")).split(":"))
    days = {DAYS[d] for d in cfg.get("publishing.long_video_days", ["Wed", "Sat"])}
    used = _used_slots(db, extra)
    # 23 Dec (growth plan): a new channel's small test audience is split when two long videos go public close
    # together (20 Dec: two long videos + two Shorts in the same minute). Keep this many days between them.
    gap = float(cfg.get("publishing.min_days_between_long", 0) or 0)
    taken = [datetime.fromisoformat(v["publish_at"]) for v in db.list_videos(kind="long", status=["scheduled", "published"])
             if v.get("publish_at")]
    for i in range(0, 120):
        day = now + timedelta(days=i)
        cand = day.replace(hour=hh, minute=mm, second=0, microsecond=0)
        iso = cand.astimezone(timezone.utc).replace(microsecond=0).isoformat()
        too_close = gap and any(abs((cand - t).total_seconds()) < gap * 86400 - 3600 for t in taken)
        if cand.weekday() in days and cand > now + timedelta(hours=2) and iso not in used and not too_close:
            return cand.astimezone(timezone.utc)
    raise RuntimeError("no free publishing slot in the next 120 days")


def short_slots(cfg, db, after: datetime, count: int, extra=None) -> list[datetime]:
    tz = ZoneInfo(cfg.get("publishing.timezone", "Asia/Kolkata"))
    hh, mm = map(int, str(cfg.get("publishing.shorts_time", "13:00")).split(":"))
    used = _used_slots(db, extra)
    base = after.astimezone(tz)
    out: list[datetime] = []
    # 20 Dec (Prasad): the first Short goes public at the same moment as its long video.
    if count and cfg.get("publishing.shorts_with_long", True):
        out.append(after.astimezone(timezone.utc))
    i = 1
    while len(out) < count and i < 60:
        cand = (base + timedelta(days=i)).replace(hour=hh, minute=mm, second=0, microsecond=0)
        iso = cand.astimezone(timezone.utc).replace(microsecond=0).isoformat()
        if iso not in used:
            out.append(cand.astimezone(timezone.utc))
        i += 1
    return out


def _status_body(cfg, publish_at: datetime | None) -> dict:
    st = {"privacyStatus": "private",
          "selfDeclaredMadeForKids": bool(cfg.get("publishing.made_for_kids", False)),
          "containsSyntheticMedia": bool(cfg.get("publishing.contains_synthetic_media", True)),
          "embeddable": True, "license": "youtube", "publicStatsViewable": True}
    if publish_at is not None:
        st["publishAt"] = publish_at.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return st


def schedule_existing(yt, cfg, youtube_id: str, publish_at: datetime) -> None:
    """Turns an already-uploaded private video into a scheduled one (used by cloud review)."""
    yt.videos().update(part="status", body={"id": youtube_id, "status": _status_body(cfg, publish_at)}).execute()


def delete_video(yt, youtube_id: str) -> None:
    yt.videos().delete(id=youtube_id).execute()


def _upload(yt, cfg, path: Path, title: str, description: str, tags: list[str], publish_at: datetime | None) -> str:
    """publish_at=None uploads as plain Private (for review on the YouTube app)."""
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload

    body = {
        "snippet": {"title": title[:100], "description": description[:4900], "tags": tags,
                    "categoryId": str(cfg.get("publishing.category_id", "27")),
                    "defaultLanguage": caption_language(cfg), "defaultAudioLanguage": caption_language(cfg)},
        "status": _status_body(cfg, publish_at),
    }
    media = MediaFileUpload(str(path), chunksize=8 * 1024 * 1024, resumable=True, mimetype="video/mp4")
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    response, retries = None, 0
    while response is None:
        try:
            status, response = req.next_chunk()
            if status:
                log.info("upload %s: %d%%", path.name, int(status.progress() * 100))
        except HttpError as e:
            if e.resp.status in (500, 502, 503, 504) and retries < 8:
                retries += 1
                time.sleep(min(300, 2 ** retries))
                continue
            raise
        except (ConnectionError, TimeoutError, OSError):
            if retries < 8:
                retries += 1
                time.sleep(min(300, 2 ** retries))
                continue
            raise
    return response["id"]


def _extras(yt, wd: Path, youtube_id: str, thumb: Path | None, captions: Path | None,
            cap_lang: str = "hi") -> list[str]:
    from googleapiclient.http import MediaFileUpload
    notes = []
    if thumb and thumb.exists():
        try:
            yt.thumbnails().set(videoId=youtube_id, media_body=MediaFileUpload(str(thumb), mimetype="image/jpeg")).execute()
        except Exception as e:
            notes.append(f"thumbnail not set ({e}); verify your channel phone number to enable custom thumbnails")
    if captions and captions.exists():
        try:
            yt.captions().insert(part="snippet", body={"snippet": {"videoId": youtube_id, "language": cap_lang,
                                                                   "name": "English" if cap_lang == "en" else "Hindi",
                                                                   "isDraft": False}},
                                 media_body=MediaFileUpload(str(captions), mimetype="application/octet-stream")).execute()
        except Exception as e:
            notes.append(f"captions not uploaded ({e})")
    return notes


def publish_video(cfg, db, vid: int) -> str:
    v = db.get_video(vid)
    if v["status"] != "approved":
        raise RuntimeError(f"video {vid} is {v['status']}, not approved")
    wd = cfg.path(v["workdir"])
    seo = read_json(wd / "seo.json")
    yt = ytc.youtube(cfg)
    slot = next_long_slot(cfg, db)
    yid = _upload(yt, cfg, wd / "final.mp4", seo["title"], seo["description"], seo["tags"], slot)
    notes = _extras(yt, wd, yid, wd / seo["thumbnail"], wd / "captions_hi.srt", caption_language(cfg))
    db.update_video(vid, status="scheduled", youtube_id=yid,
                    publish_at=slot.replace(microsecond=0).isoformat(), error=None)
    db.event("INFO", f"uploaded long video {yid}, goes public {slot.isoformat()}", vid, "publish")
    for n in notes:
        db.event("WARNING", n, vid, "publish")
    upload_shorts(cfg, db, yt, vid)
    return yid


def upload_shorts(cfg, db, yt, parent_id: int) -> None:
    """Uploads the approved Shorts of a long video that is already on YouTube (also used to finish Shorts
    whose upload was interrupted, e.g. the dashboard window was closed)."""
    parent = db.get_video(parent_id)
    yid = parent.get("youtube_id")
    if not yid or not parent.get("publish_at"):
        return
    wd = cfg.path(parent["workdir"])
    seo = read_json(wd / "seo.json", {}) or {}
    shorts = sorted(db.list_videos(kind="short", parent_id=parent_id, status="approved"), key=lambda x: x["id"])
    if not shorts:
        return
    slots = short_slots(cfg, db, datetime.fromisoformat(parent["publish_at"]), len(shorts))
    for sh, sslot in zip(shorts, slots):
        try:
            sm = sh["meta"]
            title = (sm.get("title") or sm.get("hook_text") or seo.get("title", ""))[:90]
            if "#shorts" not in title.lower():
                title = f"{title} #Shorts"
            desc = f"{sm.get('hook_text', '')}\n\n{full_video_line(cfg, yid)}\n\n{ai_disclosure(cfg)}\n#Shorts"
            syid = _upload(yt, cfg, wd / sm["file"], title, desc, (seo.get("tags") or [])[:10], sslot)
            for n in _extras(yt, wd, syid, None, (wd / sm["file"]).parent / "captions.srt", caption_language(cfg)):
                db.event("WARNING", n, sh["id"], "upload")
            db.update_video(sh["id"], status="scheduled", youtube_id=syid,
                            publish_at=sslot.replace(microsecond=0).isoformat(), title=title, error=None)
            db.event("INFO", f"uploaded short {syid}, public {sslot.isoformat()}", sh["id"], "publish")
        except Exception as e:
            db.update_video(sh["id"], status="failed", step="publish", error=str(e)[:2000])
            db.event("ERROR", f"short upload failed: {e}", sh["id"], "publish")
            if ytc.is_quota_error(e):
                break


def publish_approved(cfg, db) -> list[str]:
    done = []
    for v in sorted(db.list_videos(kind="long", status="approved"), key=lambda x: x["id"]):
        try:
            done.append(publish_video(cfg, db, v["id"]))
        except ytc.NotAuthorized as e:
            db.event("ERROR", str(e), v["id"], "publish")
            break
        except Exception as e:
            db.event("ERROR", f"upload failed: {e}", v["id"], "publish")
            log.error("upload failed for %s: %s", v["id"], e)
            if ytc.is_quota_error(e):
                log.warning("YouTube daily quota reached; will retry next run")
                break
    # finish Shorts whose parent is already on YouTube (interrupted upload or earlier failure)
    yt = None
    for sh in db.list_videos(kind="short", status=["approved", "failed"]):
        if sh["status"] == "failed" and sh.get("step") != "publish":
            continue
        parent = db.get_video(sh["parent_id"]) if sh.get("parent_id") else None
        if not parent or not parent.get("youtube_id") or parent["status"] not in ("scheduled", "published"):
            continue
        if sh["status"] == "failed":
            db.update_video(sh["id"], status="approved")
        try:
            yt = yt or ytc.youtube(cfg)
            upload_shorts(cfg, db, yt, parent["id"])
        except Exception as e:
            db.event("ERROR", f"short upload retry failed: {e}", sh["id"], "publish")
            break
    return done


def mark_published(db) -> None:
    now = datetime.now(timezone.utc)
    for v in db.list_videos(status="scheduled"):
        try:
            if v.get("publish_at") and datetime.fromisoformat(v["publish_at"]) <= now:
                db.update_video(v["id"], status="published")
        except ValueError:
            pass


def post_pinned_comments(cfg, db) -> None:
    """Posts the suggested discussion question on newly public long videos (pin it manually in Studio)."""
    yt = None
    for v in db.list_videos(kind="long", status="published"):
        if v["meta"].get("comment_posted") or not v.get("youtube_id"):
            continue
        seo = read_json(cfg.path(v["workdir"]) / "seo.json", {}) or {}
        text = seo.get("pinned_comment")
        if not text:
            continue
        try:
            yt = yt or ytc.youtube(cfg)
            yt.commentThreads().insert(part="snippet", body={"snippet": {"videoId": v["youtube_id"],
                                       "topLevelComment": {"snippet": {"textOriginal": text}}}}).execute()
            db.merge_meta(v["id"], comment_posted=True)
        except Exception as e:
            db.event("WARNING", f"comment not posted: {e}", v["id"], "publish")
