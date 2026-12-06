"""Analytics agent (YouTube Analytics API, free) + Optimization agent (Claude turns data into learnings).

Note: impressions and click-through rate (CTR) are NOT available in the public Analytics API; check them in
YouTube Studio. Revenue is pulled only after you are in YPP (set analytics.monetized: true); before that the
dashboard shows an estimate = views x assumed RPM.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

from ..llm import read_json, write_json
from ..log import get_logger
from .. import youtube_client as ytc

log = get_logger("analytics")


def refresh(cfg, db) -> dict:
    yt = ytc.youtube(cfg)
    ya = ytc.analytics(cfg)
    ch = yt.channels().list(part="statistics,snippet", mine=True).execute().get("items", [])
    if not ch:
        raise RuntimeError("No YouTube channel found on this Google account")
    st = ch[0]["statistics"]
    db.add_channel_snapshot(int(st.get("subscriberCount", 0)), int(st.get("viewCount", 0)), int(st.get("videoCount", 0)))
    end = date.today().isoformat()
    start = (date.today() - timedelta(days=365)).isoformat()
    monetized = bool(cfg.get("analytics.monetized", False))
    metrics = "views,estimatedMinutesWatched,subscribersGained,subscribersLost"
    if monetized:
        metrics += ",estimatedRevenue"
    q = dict(ids="channel==MINE", startDate=start, endDate=end, metrics=metrics, dimensions="day", sort="day")
    if monetized:
        q["currency"] = "INR"
    rep = ya.reports().query(**q).execute()
    cols = [h["name"] for h in rep.get("columnHeaders", [])]
    rows = []
    for r in rep.get("rows", []) or []:
        d = dict(zip(cols, r))
        rows.append({"day": d["day"], "views": d.get("views"), "minutes_watched": d.get("estimatedMinutesWatched"),
                     "subs_gained": d.get("subscribersGained"), "subs_lost": d.get("subscribersLost"),
                     "revenue_inr": d.get("estimatedRevenue")})
    db.upsert_channel_daily(rows)
    vm = "views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,subscribersGained,likes,comments"
    if monetized:
        vm += ",estimatedRevenue"
    q2 = dict(ids="channel==MINE", startDate=start, endDate=end, metrics=vm, dimensions="video", sort="-views",
              maxResults=200)
    if monetized:
        q2["currency"] = "INR"
    rep2 = ya.reports().query(**q2).execute()
    cols2 = [h["name"] for h in rep2.get("columnHeaders", [])]
    vrows = []
    for r in rep2.get("rows", []) or []:
        d = dict(zip(cols2, r))
        vrows.append({"youtube_id": d["video"], "views": d.get("views"), "minutes_watched": d.get("estimatedMinutesWatched"),
                      "avg_view_sec": d.get("averageViewDuration"), "avg_view_pct": d.get("averageViewPercentage"),
                      "subs_gained": d.get("subscribersGained"), "likes": d.get("likes"), "comments": d.get("comments"),
                      "revenue_inr": d.get("estimatedRevenue")})
    db.upsert_video_metrics(vrows)
    db.kv_set("analytics_refreshed_at", datetime.now(timezone.utc).isoformat())
    try:
        refresh_retention(cfg, db, ya, start, end)
    except Exception as e:  # retention is a bonus; never break the daily update
        log.warning("retention refresh failed: %s", e)
    log.info("analytics refreshed: %d days, %d videos", len(rows), len(vrows))
    return {"days": len(rows), "videos": len(vrows)}


def retention_at(curve: list[tuple[float, float]], ratio: float) -> float | None:
    """Share of viewers still watching at a point of the video (curve = [(elapsed ratio, audienceWatchRatio)])."""
    if not curve:
        return None
    best = min(curve, key=lambda p: abs(p[0] - ratio))
    return round(float(best[1]), 3)


def refresh_retention(cfg, db, ya, start: str, end: str, limit: int = 20) -> int:
    """How many viewers are still there after 30 seconds - the number that tells if a hook works."""
    done = 0
    metrics = db.video_metrics_map()
    for v in db.list_videos(kind="long", status=["scheduled", "published"])[:limit]:
        yid = v.get("youtube_id")
        secs = (read_json(cfg.path(v["workdir"]) / "render.json", {}) or {}).get("seconds") or 0
        m = metrics.get(yid or "") or {}
        if not secs and m.get("avg_view_sec") and m.get("avg_view_pct"):
            secs = float(m["avg_view_sec"]) / (float(m["avg_view_pct"]) / 100)  # length from YouTube's own numbers
        if not yid or not secs:
            continue
        rep = ya.reports().query(ids="channel==MINE", startDate=start, endDate=end, metrics="audienceWatchRatio",
                                 dimensions="elapsedVideoTimeRatio", filters=f"video=={yid}").execute()
        curve = [(float(r[0]), float(r[1])) for r in rep.get("rows", []) or []]
        if not curve:
            continue
        db.kv_set(f"retention:{yid}", {"r30": retention_at(curve, 30 / secs), "r50pct": retention_at(curve, 0.5),
                                       "end": retention_at(curve, 0.98), "points": len(curve)})
        done += 1
    log.info("retention curves: %d videos", done)
    return done


def summary(cfg, db) -> dict:
    """Numbers for the dashboard (works with or without YouTube connected)."""
    snap = db.latest_snapshot() or {}
    metrics = db.video_metrics_map()
    longs = {v["youtube_id"] for v in db.list_videos(kind="long") if v.get("youtube_id")}
    shorts = {v["youtube_id"] for v in db.list_videos(kind="short") if v.get("youtube_id")}
    long_minutes = sum((m.get("minutes_watched") or 0) for k, m in metrics.items() if k in longs)
    daily = db.channel_daily(28)
    views_28 = sum((d.get("views") or 0) for d in daily)
    real_rev = sum((d.get("revenue_inr") or 0) for d in daily)
    long_views = sum((m.get("views") or 0) for k, m in metrics.items() if k in longs)
    short_views = sum((m.get("views") or 0) for k, m in metrics.items() if k in shorts)
    total_v = (long_views + short_views) or 1
    est = views_28 * (long_views / total_v) / 1000 * float(cfg.get("analytics.assumed_rpm_inr", 100)) + \
          views_28 * (short_views / total_v) / 1000 * float(cfg.get("analytics.assumed_shorts_rpm_inr", 10))
    return {
        "subscribers": snap.get("subscribers", 0),
        "total_views": snap.get("total_views", 0),
        "watch_hours_long_365d": round(long_minutes / 60, 1),
        "views_28d": views_28,
        "revenue_28d_inr": round(real_rev, 0) if cfg.get("analytics.monetized") else None,
        "estimated_revenue_28d_inr": round(est, 0),
        "refreshed_at": db.kv_get("analytics_refreshed_at"),
    }


def optimize(cfg, db, claude, force: bool = False) -> dict | None:
    last = db.kv_get("optimized_at")
    every = int(cfg.get("analytics.optimize_every_days", 7))
    if not force and last and datetime.fromisoformat(last) > datetime.now(timezone.utc) - timedelta(days=every):
        return None
    metrics = db.video_metrics_map()
    rows = []
    for v in db.list_videos(kind="long", status=["scheduled", "published"]):
        m = metrics.get(v.get("youtube_id") or "")
        if not m or not v.get("publish_at"):
            continue
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(v["publish_at"])).days
        if age < 5:
            continue
        seo = read_json(cfg.path(v["workdir"]) / "seo.json", {}) or {}
        render = read_json(cfg.path(v["workdir"]) / "render.json", {}) or {}
        ret = db.kv_get(f"retention:{v.get('youtube_id')}", {}) or {}
        rows.append({"topic": v["topic"], "title": seo.get("title"), "structure": v["meta"].get("structure"),
                     "minutes": round((render.get("seconds") or 0) / 60, 1), "age_days": age,
                     "still_watching_at_30s": ret.get("r30"), "still_watching_at_half": ret.get("r50pct"), **m})
    if len(rows) < 3:
        log.info("optimizer: need >= 3 published videos older than 5 days (have %d)", len(rows))
        return None
    kind = ("an English YouTube channel for a US audience" if str(cfg.get("channel.language", "hi")).startswith("en")
            else "a Hinglish YouTube channel for India")
    prompt = f"""You are the Optimization agent for "{cfg.get('channel.name')}", {kind} ({cfg.get('channel.niche')}).
still_watching_at_30s = share of viewers who are still watching 30 seconds in (the hook); still_watching_at_half =
at the middle. Our primary KPI is monthly income, which depends on long-form views, watch time (average view percentage) and
subscribers. Here is per-video performance (views, minutes watched, avg view %, subs gained, age in days):
{json.dumps(rows, ensure_ascii=False)}
Previous learnings: {json.dumps(read_json(cfg.data_dir / 'learnings.json', {}) or {}, ensure_ascii=False)}

Find patterns that are supported by the data (say how confident you are; with few videos be cautious).
Reply ONLY JSON: {{"insights": ["..."], "do_more": ["topic types / angles"], "avoid": ["..."],
"title_patterns": ["patterns that worked"], "best_structures": ["..."], "hook_advice": "...",
"ideal_length_minutes": number, "confidence": "low|medium|high"}}"""
    res = claude.ask("optimize", prompt, max_turns=5)
    res["updated_at"] = datetime.now(timezone.utc).isoformat()
    res["based_on_videos"] = len(rows)
    write_json(cfg.data_dir / "learnings.json", res)
    db.kv_set("optimized_at", res["updated_at"])
    log.info("learnings updated from %d videos", len(rows))
    return res
