"""Stage A quality pilot: re-make an existing topic in the new style (v3 whiteboard) and put it next to the old video.

Runs only from the separate "Pilot video" workflow. It never saves state, never schedules or publishes:
the pilot video is uploaded as Private (for watching in the YouTube Studio app) and a comparison issue is
opened. Nothing here changes the normal Tue/Fri automation.
"""
from __future__ import annotations

import json
import os
import shutil
import time

from . import cloud
from . import youtube_client as ytc
from .llm import read_json, write_json
from .log import get_logger

log = get_logger("pilot")

V3_OVERRIDES = {  # whiteboard storytelling, 5-6 minutes (Prasad, 5 Dec 2026)
    "production.style": "v3",
    "production.target_minutes": [5, 6],
    "quality.min_scenes": 14, "quality.max_scenes": 28,
    "quality.min_words": 600, "quality.max_words": 900,
}

PILOT_OVERRIDES = {
    **V3_OVERRIDES,
    "quality.max_similarity": 1.0,  # same topic as the old video on purpose
}


def _pick_source(cfg, db, source_id: int | None) -> dict:
    vids = [v for v in db.list_videos(kind="long") if v.get("workdir")]
    if source_id:
        vids = [v for v in vids if v["id"] == source_id]
    for v in sorted(vids, key=lambda x: x["id"], reverse=True):
        if (cfg.path(v["workdir"]) / "topic.json").exists():
            return v
    if source_id:
        raise RuntimeError(f"video #{source_id} has no topic.json in state")
    return None  # new channel: the pilot researches its own first topic


def _reused_script(reuse_dir: str | None):
    """script.json from an earlier pilot run's artifact (saves Claude usage when only visuals changed)."""
    if not reuse_dir:
        return None
    from pathlib import Path
    found = sorted(Path(reuse_dir).rglob("script.json"))
    return found[-1] if found else None


def run(cfg, label: str = "v2", source_id: int | None = None, voice: str | None = None,
        upload: bool = True, reuse_dir: str | None = None, shorts: bool = False) -> dict:
    from .pipeline import Pipeline

    overrides = dict(PILOT_OVERRIDES)
    from .lang import is_en
    if is_en(cfg):  # English channels keep their own word/scene limits (channels/<id>.yaml)
        for k in ("quality.min_words", "quality.max_words"):
            overrides.pop(k, None)
    if voice:
        overrides["voice.voice"] = voice
    pcfg = cfg.with_overrides(overrides)
    p = Pipeline(pcfg)
    src = _pick_source(pcfg, p.db, source_id)
    vid = p.new_video()
    wd = pcfg.path(p.db.get_video(vid)["workdir"])
    names = ["script", "voice", "visuals", "render", "package"]
    if src:
        shutil.copy(pcfg.path(src["workdir"]) / "topic.json", wd / "topic.json")
        p.db.update_video(vid, status="researched", topic=src.get("topic"))
    else:
        names.insert(0, "research")
    reused = _reused_script(reuse_dir)
    if reused:
        shutil.copy(reused, wd / "script.json")
        names.remove("script")
        log.info("reusing script from earlier pilot: %s", reused)
    t0 = time.time()
    steps: dict[str, float] = {}
    for name in names:
        s = time.time()
        if name == "package":  # no Shorts for the pilot unless asked for
            from .agents import package
            package.run(pcfg, p.db, p.claude, vid)
            if shorts:  # 23 Dec (growth plan): a vertical Short test, previews only (never uploaded here)
                from .agents import editor
                editor.run_shorts(pcfg, p.db, vid)
        else:
            p._step(name, vid)
        steps[name] = round(time.time() - s, 1)
        log.info("pilot step %s done in %.0fs", name, steps[name])
    from .agents import inspector
    try:
        inspection = inspector.run(pcfg, p.db, vid)
    except Exception as e:
        inspection = {"ok": False, "problems": [f"inspector crashed: {e}"], "warnings": []}
    script = read_json(wd / "script.json")
    visuals = read_json(wd / "visuals.json")
    render = read_json(wd / "render.json")
    seo = read_json(wd / "seo.json")
    beats = [b for sc in visuals["scenes"] for b in sc.get("beats", [])]
    if not beats:  # whiteboard: count board elements instead of shots
        beats = [{"type": e.get("type")} for sc in script["scenes"] for e in (sc.get("beats") or sc.get("board") or [])]
    kinds: dict[str, int] = {}
    for b in beats:
        k = "image" if b.get("mode") == "image" else str(b.get("type"))
        kinds[k] = kinds.get(k, 0) + 1
    report = {
        "label": label, "source_video": src["id"] if src else None,
        "source_youtube": src.get("youtube_id") if src else None, "channel": pcfg.channel_id,
        "title": seo.get("title"), "seconds": render.get("seconds"), "scenes": len(script["scenes"]),
        "beats": len(beats), "avg_beat_seconds": round(render.get("seconds", 0) / max(1, len(beats)), 1),
        "beat_types": kinds, "images_found": sum(1 for b in beats if b.get("mode") == "image"),
        "credits": len(visuals.get("credits", [])), "step_seconds": steps,
        "pipeline_minutes": round((time.time() - t0) / 60, 1), "claude": p.claude.usage_summary(),
        "voice": pcfg.get("voice.voice"),
        "voice_engine": (read_json(wd / "voice.json").get("tts_report") or {}).get("engine")
        or pcfg.get("voice.engine", "kokoro"),
        "voice_report": read_json(wd / "voice.json").get("tts_report"),
        "script_reused": bool(reused), "inspection": inspection, "art": visuals.get("art"),
    }
    write_json(wd / "pilot_report.json", report)
    print(json.dumps({k: v for k, v in report.items() if k != "claude"}, ensure_ascii=False, indent=1))
    if upload:
        from .agents.publisher import _upload
        yt = ytc.youtube(pcfg)
        title = f"[PILOT {label}] {seo['title']}"[:100]
        desc = ("PILOT TEST VIDEO - not for publishing. Stage A quality comparison.\n\n" + seo["description"])
        yid = _upload(yt, pcfg, wd / "final.mp4", title, desc, seo.get("tags", [])[:10], None)
        from .agents.publisher import _extras
        from .lang import caption_language
        report["upload_notes"] = _extras(yt, wd, yid, wd / seo.get("thumbnail", "thumbnail.jpg"),
                                         wd / "captions_hi.srt", caption_language(pcfg))
        report["youtube_id"] = yid
        write_json(wd / "pilot_report.json", report)
        issue = cloud.gh("POST", "/issues", json={"title": f"Pilot {label}: {seo['title']}"[:250],
                                                  "body": pilot_body(report),
                                                  "labels": cloud.issue_labels(pcfg, "pilot")})
        report["issue"] = issue.get("number")
        log.info("pilot issue #%s opened", report["issue"])
    return report


def pilot_body(r: dict) -> str:
    from .agents.inspector import summary_md
    c = r.get("claude") or {}
    old = r.get("source_youtube")
    tok_in = int(c.get("input_tokens", 0) + c.get("cache_read_tokens", 0) + c.get("cache_write_tokens", 0))
    lines = [
        f"@{cloud.owner()} pilot video ({r['label']}) taiyaar hai. Yeh **sirf test** hai: na schedule hoga, na publish.",
        "",
        "## Dono videos dekhein (YouTube Studio app)",
        f"- **Purana style (v1):** https://youtu.be/{old}" if old else "- Purana style (v1): pichhla video",
        f"- **Naya style ({r['label']}):** https://studio.youtube.com/video/{r.get('youtube_id')}/edit · https://youtu.be/{r.get('youtube_id')}",
        "",
        "## Kya check karein",
        "1. Pehle 30 second: kya aap aage dekhna chahenge?",
        "2. Kya screen par wahi dikh raha hai jo bola ja raha hai?",
        f"3. Awaaz ({r.get('voice_engine', 'kokoro')}) kaisi lagi? Beech me rukti ya ajeeb aawaz to nahi?",
        "4. Screen par captions nahi hain; YouTube ka CC button dabane par dikhne chahiye (upload hone ke kuch der baad).",
        "",
        summary_md(r.get("inspection") or {}),
        "",
        "Is issue par comment karke batayein: kya pasand aaya, kya nahi.",
        "",
        "## Numbers (capacity planning)",
        f"- Length: {round((r.get('seconds') or 0) / 60, 1)} min, {r['scenes']} scenes, {r['beats']} shots "
        f"(average {r['avg_beat_seconds']} s per shot; pehle ~16 s tha)",
        f"- Shot types: {r['beat_types']} · photos mile: {r['images_found']}",
        f"- Pipeline time: {r['pipeline_minutes']} min · steps (sec): {r['step_seconds']}",
        ("- Script pichhle pilot se liya (Claude use nahi hua)" if r.get("script_reused") else
         f"- Claude: {c.get('calls', 0)} calls, {c.get('seconds', 0)} s, input ~{tok_in:,} tokens "
        f"(cache incl.), output {int(c.get('output_tokens', 0)):,} tokens"),
    ]
    return "\n".join(lines)
