"""Niche Research, Trend Research and Content Strategy agents.

Trend Research: pulls recent high-performing videos for the seed keywords from the YouTube Data API
(free quota: search.list costs 100 units, we use ~3-5 searches per run out of 10,000/day) and computes an
"outlier score" (views relative to the channel's subscriber count).
Content Strategy: Claude (with web search) proposes candidate topics; a local scorer picks one,
rejecting anything too similar to past topics.
"""
from __future__ import annotations

import difflib
import json
from datetime import datetime, timedelta, timezone

from ..llm import read_json, write_json
from ..lang import is_en, lang, region
from ..log import get_logger

log = get_logger("research")

STRUCTURES = [
    "mystery-reveal: open with a surprising number, then explain step by step how it happened",
    "rise-and-fall timeline: founding, growth, the turning point, today",
    "follow-the-money: trace one rupee from customer to every party that takes a cut",
    "myth-vs-reality: 3-4 popular beliefs, each tested against data",
    "versus: two companies or models compared on 4-5 clear dimensions",
    "unit-economics breakdown: one order / one customer, cost by cost, until profit or loss",
    "what-if: a clear counterfactual question answered with data",
    "lessons: the 4-5 decisions that made or broke the business, each with evidence",
]


def trend_signals(cfg, db) -> list[dict]:
    """Top recent videos for seed keywords (empty list if YouTube is not connected)."""
    from .. import youtube_client as ytc
    if not ytc.is_authorized(cfg):
        log.info("YouTube not connected; trend research will use web search only")
        return []
    yt = ytc.youtube(cfg)
    after = (datetime.now(timezone.utc) - timedelta(days=120)).strftime("%Y-%m-%dT%H:%M:%SZ")
    keywords = list(cfg.get("channel.seed_keywords", []))
    # rotate keywords across runs to spread quota and coverage
    offset = int(db.kv_get("kw_offset", 0))
    picked = [keywords[(offset + i) % len(keywords)] for i in range(min(3, len(keywords)))] if keywords else []
    db.kv_set("kw_offset", offset + len(picked))
    ids: list[str] = []
    for kw in picked:
        try:
            res = yt.search().list(part="id", q=kw, type="video", order="viewCount", maxResults=15,
                                   regionCode=region(cfg), relevanceLanguage=lang(cfg), publishedAfter=after).execute()
            ids += [it["id"]["videoId"] for it in res.get("items", [])]
        except Exception as e:
            log.warning("search failed for %r: %s", kw, e)
    ids = list(dict.fromkeys(ids))[:50]
    if not ids:
        return []
    vids = yt.videos().list(part="snippet,statistics,contentDetails", id=",".join(ids)).execute().get("items", [])
    ch_ids = list({v["snippet"]["channelId"] for v in vids})
    subs: dict[str, int] = {}
    for i in range(0, len(ch_ids), 50):
        chs = yt.channels().list(part="statistics", id=",".join(ch_ids[i:i + 50])).execute().get("items", [])
        for c in chs:
            subs[c["id"]] = int(c["statistics"].get("subscriberCount", 0) or 0)
    out = []
    for v in vids:
        views = int(v["statistics"].get("viewCount", 0) or 0)
        s = subs.get(v["snippet"]["channelId"], 0)
        out.append({"title": v["snippet"]["title"], "channel": v["snippet"]["channelTitle"], "views": views,
                    "channel_subs": s, "outlier": round(views / max(s, 1000), 2),
                    "published": v["snippet"]["publishedAt"][:10], "duration": v["contentDetails"]["duration"]})
    out.sort(key=lambda r: r["outlier"], reverse=True)
    return out[:25]


def past_topics(db, cfg=None) -> list[str]:
    seeded = list(cfg.get("channel.past_topics", []) or []) if cfg is not None else []
    return seeded + [v["topic"] for v in db.list_videos(kind="long") if v.get("topic")]


def _similar(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio()


def propose_topics(cfg, claude, signals: list[dict], history: list[str], learnings: dict) -> list[dict]:
    if is_en(cfg):
        language_line = "English narration (American English)"
        task1 = (f"1. Use web search to check what is currently in the news or being searched in {region(cfg)} about this\n"
                 "   niche (last 30 days), and which evergreen questions people ask.")
    else:
        language_line = "Hinglish narration (Hindi in Devanagari, common English business words kept)"
        task1 = ("1. Use web search to check what is currently in the news or being searched in India in business, companies,\n"
                 "   startups, the economy, prices and consumer money (last 30 days), and which evergreen questions people ask.")
    prompt = f"""You are the Trend Research and Content Strategy agent for a faceless YouTube channel.

CHANNEL: {cfg.get('channel.name')}
NICHE: {cfg.get('channel.niche')}
AUDIENCE: {cfg.get('channel.audience')}
LANGUAGE: {language_line}
NEVER COVER: {json.dumps(cfg.get('channel.banned_topics', []), ensure_ascii=False)}
TODAY: {datetime.now().strftime('%Y-%m-%d')}

RECENT HIGH-PERFORMING COMPETITOR VIDEOS (outlier = views / channel subscribers):
{json.dumps(signals[:25], ensure_ascii=False, indent=1) if signals else '(none available - rely on web search)'}

TOPICS ALREADY MADE (do not repeat or closely overlap):
{json.dumps(history[-60:], ensure_ascii=False)}

LEARNINGS FROM OUR OWN ANALYTICS:
{json.dumps(learnings, ensure_ascii=False) if learnings else '(no data yet)'}

WHAT WINS IN THIS NICHE (real YouTube data from our research; follow these patterns, beat them with a better angle and better facts, never copy a video):
{chr(10).join('- ' + x for x in cfg.get('channel.winning_angles', []) or []) or '(not measured yet)'}

TASK:
{task1}
2. Propose 8 specific video topics. Each must be answerable with real, citable public data (annual reports,
   government statistics, reputable news). Prefer topics where competitor demand is proven but our angle is
   different. Explanation only — no investment advice, no stock recommendations.

Reply with ONLY this JSON:
{{"candidates": [{{"topic": "short specific topic in English", "angle": "our unique angle in one sentence",
"why_now": "why people want this now", "demand": 1-5, "competition_gap": 1-5, "data_availability": 1-5,
"evergreen": 1-5, "advertiser_value": 1-5, "risk_notes": "accuracy/legal/policy risks or 'none'",
"key_sources": ["url", "url"]}}]}}"""
    res = claude.ask("topics", prompt, tools=["WebSearch", "WebFetch"], max_turns=40)
    return res.get("candidates", []) if isinstance(res, dict) else []


def next_queued_topic(cfg, history: list[str]) -> dict | None:
    """channel.topic_queue: topics picked by hand from YouTube outlier research (13 Dec: "ek sahi topic par ek
    zabardast video"). The first one not made yet is used; it then counts as a past topic."""
    for q in cfg.get("channel.topic_queue", []) or []:
        if not isinstance(q, dict) or not str(q.get("topic", "")).strip():
            continue
        if any(_similar(str(q["topic"]), h) > 0.93 for h in history):  # queued topics share formats on purpose
            continue
        angle = str(q.get("angle", ""))
        if q.get("proof"):
            angle += f" PROOF THIS FORMAT WORKS: {q['proof']}."
        if q.get("must_check"):
            angle += " VERIFY WITH CURRENT SOURCES BEFORE USING (use the newest figures; drop any you cannot " \
                     "confirm): " + "; ".join(map(str, q["must_check"]))
        return {"topic": str(q["topic"]).strip(), "angle": angle,
                "why_now": str(q.get("why_now", "")), "key_sources": list(q.get("key_sources") or []),
                "proof": str(q.get("proof", "")), "must_check": list(q.get("must_check") or []),
                "risk_notes": "none"}
    return None


def choose_topic(candidates: list[dict], history: list[str], learnings: dict) -> dict:
    weights = {"demand": 0.3, "competition_gap": 0.2, "data_availability": 0.2, "evergreen": 0.15,
               "advertiser_value": 0.15}
    best, best_score = None, -1.0
    for c in candidates:
        topic = str(c.get("topic", "")).strip()
        if not topic:
            continue
        if any(_similar(topic, h) > 0.6 for h in history):
            log.info("skip (too similar to past topic): %s", topic)
            continue
        if str(c.get("risk_notes", "none")).lower() not in ("", "none") and "legal" in str(c.get("risk_notes")).lower():
            continue
        score = sum(float(c.get(k, 3) or 3) * w for k, w in weights.items())
        for good in learnings.get("do_more", []) if learnings else []:
            if any(word in topic.lower() for word in str(good).lower().split() if len(word) > 4):
                score += 0.15
        if score > best_score:
            best, best_score = c, score
    if not best:
        raise RuntimeError("No usable topic candidates (all duplicates or risky)")
    best["score"] = round(best_score, 2)
    return best


def pick_structure(db, cfg=None) -> str:
    """Rotate narrative structures so videos never share one template. A channel can have its own list
    (channel.structures), so two channels of the same owner never tell stories the same way."""
    structures = list((cfg.get("channel.structures") if cfg is not None else None) or STRUCTURES)
    used = [v["meta"].get("structure") for v in db.list_videos(kind="long", limit=8)]
    for s in structures:
        if s not in used[:4]:
            return s
    return structures[len(used) % len(structures)]


def run(cfg, db, claude, vid: int) -> dict:
    v = db.get_video(vid)
    out_path = cfg.path(v["workdir"]) / "topic.json"
    if out_path.exists():
        return read_json(out_path)
    learnings = read_json(cfg.data_dir / "learnings.json", {}) or {}
    history = past_topics(db, cfg)
    signals = trend_signals(cfg, db)
    write_json(cfg.path(v["workdir"]) / "trend_signals.json", signals)
    queued = next_queued_topic(cfg, history)
    if queued:
        candidates = [queued]
        chosen = dict(queued, score="queued")
        log.info("Topic from the channel's topic_queue (picked from YouTube outlier data)")
    else:
        candidates = propose_topics(cfg, claude, signals, history, learnings)
        chosen = choose_topic(candidates, history, learnings)
    chosen["structure"] = pick_structure(db, cfg)
    write_json(out_path, {"chosen": chosen, "candidates": candidates})
    db.update_video(vid, topic=chosen["topic"])
    db.merge_meta(vid, structure=chosen["structure"])
    log.info("Topic chosen: %s (score %s)", chosen["topic"], chosen.get("score"))
    return read_json(out_path)


def niche_review(cfg, db, claude) -> dict:
    """Niche Research agent (monthly): re-checks the niche and suggests keyword updates. Never auto-edits config."""
    metrics = db.video_metrics_map()
    perf = [{"topic": v["topic"], "title": v["title"], **metrics.get(v["youtube_id"] or "", {})}
            for v in db.list_videos(kind="long", status=["scheduled", "published"])]
    prompt = f"""You are the Niche Research agent. Our niche: {cfg.get('channel.niche')}.
Current seed keywords: {cfg.get('channel.seed_keywords')}
Our video performance: {json.dumps(perf, ensure_ascii=False)[:8000]}
Use web search to assess: demand trend for this niche in India, new sub-topics gaining interest, competitor
saturation, and advertiser value. Reply ONLY JSON: {{"verdict": "keep|adjust|pivot", "reasoning": "...",
"new_seed_keywords": ["..."], "subniches_to_test": ["..."], "warnings": ["..."]}}"""
    res = claude.ask("niche_review", prompt, tools=["WebSearch", "WebFetch"], max_turns=30)
    write_json(cfg.data_dir / "niche_review.json", {"at": datetime.now().isoformat(), **res})
    return res
