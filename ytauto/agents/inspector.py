"""Auto-inspector: checks a finished video the way a careful viewer would, before anything goes public.
Writes inspection.json: {"ok": bool, "problems": [...], "warnings": [...], "checks": {...}}.
Problems block auto-publishing (the video waits for Prasad); warnings are only reported.
Prasad (6 Dec 2026): review will later be switched off; then a video that passes is scheduled by itself and he is
notified only when something is wrong."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

from ..llm import read_json, write_json
from ..log import get_logger

log = get_logger("inspector")


def _media_seconds(path: Path) -> float:
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                             capture_output=True, text=True, timeout=60).stdout.strip()
        return float(out or 0)
    except Exception:
        return 0.0


def _has_audio(path: Path) -> bool:
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_type",
                              "-of", "csv=p=0", str(path)], capture_output=True, text=True, timeout=60).stdout
        return "audio" in out
    except Exception:
        return False


def check_board(cfg, script: dict, voice: dict) -> list[str]:
    from .. import whiteboard
    cast = {str(c.get("id")): c for c in script.get("cast") or []}
    vmap = {s["id"]: s for s in voice.get("scenes", [])}
    out = []
    for sc in script.get("scenes", []):
        if "board" not in sc:
            continue
        board = sc.get("board") or []
        if not board:
            out.append(f"scene {sc['id']}: empty board")
            continue
        sv = vmap.get(sc["id"]) or {"duration": 6.0}
        try:
            b = whiteboard.Board(cfg.fonts_dir, cast, board, whiteboard.sentence_times(sv), float(sv["duration"]))
            out += [f"scene {sc['id']}: {p}" for p in b.inspect()]
        except Exception as e:
            out.append(f"scene {sc['id']}: board could not be drawn ({e})")
    return out


def check_narration(wav: Path, max_gap: float = 2.2) -> tuple[list[str], dict]:
    """Long silences inside the narration (a voice that stops) and clipping."""
    if not wav.exists():
        return ["narration audio missing"], {}
    a, sr = sf.read(wav, dtype="float32")
    if a.ndim > 1:
        a = a.mean(axis=1)
    win = int(sr * 0.05)
    n = len(a) // win
    if n == 0:
        return ["narration is empty"], {}
    rms = np.sqrt((a[: n * win].reshape(n, win) ** 2).mean(axis=1) + 1e-12)
    quiet = rms < 0.004
    gaps, run = [], 0
    for q in quiet:
        if q:
            run += 1
        else:
            if run:
                gaps.append(run * 0.05)
            run = 0
    longest = max(gaps) if gaps else 0.0
    clip = float((np.abs(a) > 0.995).mean())
    problems = []
    if longest > max_gap:
        problems.append(f"narration has a {longest:.1f}s silence (voice may have stopped)")
    if clip > 0.001:
        problems.append(f"narration is clipping ({clip:.2%} of samples)")
    return problems, {"longest_silence_s": round(longest, 2), "clipped_share": round(clip, 5),
                      "seconds": round(len(a) / sr, 1)}


def _numbers(text: str) -> set[str]:
    return {x.replace(",", "") for x in re.findall(r"\d[\d,]*(?:\.\d+)?", text or "")}


def check_title(seo: dict, script: dict) -> list[str]:
    """Every number in the title / thumbnail text must appear somewhere in the video (board or narration)."""
    import json
    body = json.dumps(script.get("scenes", []), ensure_ascii=False)
    have = _numbers(body)
    out = []
    for field in ("title", "thumbnail_text"):
        for num in _numbers(seo.get(field, "")):
            if num not in have and num.rstrip("0").rstrip(".") not in have:
                out.append(f"{field} has the number {num}, which is not in the video")
    if len(seo.get("title", "")) > 100:
        out.append("title longer than 100 characters")
    return out


def run(cfg, db, vid: int) -> dict:
    v = db.get_video(vid)
    wd = cfg.path(v["workdir"])
    script = read_json(wd / "script.json", {}) or {}
    voice = read_json(wd / "voice.json", {}) or {}
    render = read_json(wd / "render.json", {}) or {}
    seo = read_json(wd / "seo.json", {}) or {}
    problems: list[str] = []
    warnings: list[str] = []
    checks: dict = {}

    # 1. voice: every sentence complete (Chatterbox takes are checked with Whisper), no long gaps
    rep = voice.get("tts_report") or {}
    if rep.get("weak"):
        problems.append(f"voice: {rep['weak']} sentence(s) may be incomplete or unclear")
        checks["weak_sentences"] = rep.get("weak_examples", [])
    p, info = check_narration(wd / "narration.wav")
    problems += [f"voice: {x}" for x in p]
    checks["narration"] = info

    # 2. picture: board texts readable (not cut, not off screen, not on top of each other)
    if str(cfg.get("production.style", "v1")) == "v3":
        board = check_board(cfg, script, voice)
        problems += [f"board: {x}" for x in board if "overlap" in x or "empty" in x or "could not" in x]
        warnings += [f"board: {x}" for x in board if not ("overlap" in x or "empty" in x or "could not" in x)]

    # 3. final file: exists, has sound, length as planned
    final = wd / "final.mp4"
    secs = _media_seconds(final) if final.exists() else 0.0
    checks["final_seconds"] = round(secs, 1)
    if not final.exists() or secs < 30:
        problems.append("final video missing or too short")
    elif not _has_audio(final):
        problems.append("final video has no sound")
    lo, hi = cfg.get("production.target_minutes", [5, 6])
    if secs and not (lo * 60 * 0.8 <= secs <= hi * 60 * 1.25):
        warnings.append(f"length {secs / 60:.1f} min is outside the plan {lo}-{hi} min")
    if not (wd / render.get("captions", "captions_hi.srt")).exists():
        problems.append("caption file (CC track) missing")

    # 4. Shorts
    for sh in db.list_videos(kind="short", parent_id=vid):
        f = wd / (sh.get("meta") or {}).get("file", "")
        s = _media_seconds(f) if f.is_file() else 0.0
        if not f.is_file() or s < 10:
            problems.append(f"short {sh['id']}: file missing or too short")
        elif s > 60:
            problems.append(f"short {sh['id']}: {s:.0f}s is longer than 60 s")

    # 5. packaging: thumbnail, honest title
    if not (wd / seo.get("thumbnail", "thumbnail.jpg")).exists():
        problems.append("thumbnail missing")
    problems += [f"title: {x}" for x in check_title(seo, script)]

    result = {"ok": not problems, "problems": problems, "warnings": warnings[:30], "checks": checks}
    write_json(wd / "inspection.json", result)
    log.info("inspection video %s: %s (%d problems, %d warnings)", vid, "PASS" if result["ok"] else "FAIL",
             len(problems), len(warnings))
    return result


def summary_md(result: dict) -> str:
    if not result:
        return ""
    head = "✅ **Auto-inspector: PASS**" if result.get("ok") else "⚠️ **Auto-inspector: problems mile**"
    lines = [head]
    lines += [f"- ❌ {p}" for p in result.get("problems", [])[:15]]
    lines += [f"- ⚠ {w}" for w in result.get("warnings", [])[:8]]
    return "\n".join(lines)
