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
        if "beats" in sc and "board" not in sc:
            sv = vmap.get(sc["id"]) or {"duration": 6.0}
            beats = sc.get("beats") or []
            nsent = len(sv.get("sentences") or []) or 1
            if not beats:
                out.append(f"scene {sc['id']}: empty board (no beats)")
                continue
            try:
                from .. import motion
                m = motion.MotionScene(cfg.fonts_dir, str(cfg.get("look.theme", "paper")), beats,
                                       whiteboard.sentence_times(sv), float(sv["duration"]), whiteboard.sentence_texts(sv))
                longest = max([b.t1 - b.t0 for b in m.beats] or [0])
                if longest > 9:
                    out.append(f"scene {sc['id']}: one picture stays {longest:.0f}s (aim for a change every 3-5 s)")
                if len(m.beats) < max(1, nsent // 2):
                    out.append(f"scene {sc['id']}: {len(m.beats)} pictures for {nsent} sentences")
            except Exception as e:
                out.append(f"scene {sc['id']}: beats could not be drawn ({e})")
            continue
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
    have = _numbers(body) | _numbers(" ".join(str(n) for n in _spoken_numbers(body)))
    # values said or shown in the video, with K/M/B written out, for rounded matches ("41.6K", "forty-one thousand")
    vals = [float(n) for n in _spoken_numbers(body)]
    mult = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "b": 1e9, "billion": 1e9}
    for m in re.finditer(r"(\d[\d,]*\.?\d*)\s*(k|m|b|thousand|million|billion)?\b", body.lower()):
        try:
            vals.append(float(m.group(1).replace(",", "")) * mult.get(m.group(2) or "", 1))
        except ValueError:
            pass
    for sc in script.get("scenes", []):  # board numbers keep their unit in a separate field
        for el in (sc.get("board") or []) + (sc.get("beats") or []):
            if not isinstance(el, dict):
                continue
            k = mult.get(str(el.get("unit", "")).strip().lower(), 1)
            for key in ("to", "from", "value"):
                try:
                    vals.append(float(str(el.get(key, "")).replace(",", "")) * k)
                except ValueError:
                    pass
            for side in ("left", "right"):
                if isinstance(el.get(side), dict):
                    try:
                        vals.append(float(str(el[side].get("value", "")).replace(",", "")) * k)
                    except ValueError:
                        pass
    out = []
    for field in ("title", "thumbnail_text"):
        for num in _numbers(seo.get(field, "")):
            if num in have or num.rstrip("0").rstrip(".") in have:
                continue
            try:
                x = float(num)
            except ValueError:
                x = 0.0
            if x and any(abs(v - x) / x <= 0.02 for v in vals):  # same number, rounded in the video
                continue
            out.append(f"{field} has the number {num}, which is not in the video")
    if len(seo.get("title", "")) > 100:
        out.append("title longer than 100 characters")
    return out


_UNITS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                     "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate("_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if w != "_"}
_SCALES = {"hundred": 100, "thousand": 1_000, "million": 1_000_000, "billion": 1_000_000_000}


def _spoken_numbers(text: str) -> list[int]:
    """English numbers written out for the voice ("forty-one thousand six hundred thirty" -> 41630)."""
    out, total, cur, seen = [], 0, 0, False
    for w in re.findall(r"[a-z]+", (text or "").lower().replace("-", " ")) + ["."]:
        if w in _UNITS:
            cur += _UNITS[w]; seen = True
        elif w in _TENS:
            cur += _TENS[w]; seen = True
        elif w == "hundred" and seen:
            cur *= 100
        elif w in _SCALES and seen:
            total += cur * _SCALES[w]; cur = 0
        elif w == "and" and seen:
            continue
        else:
            if seen:
                out.append(total + cur)
            total, cur, seen = 0, 0, False
    return out


def _words(t: str) -> set[str]:
    stop = {"the", "a", "an", "of", "to", "in", "and", "is", "how", "why", "what", "your", "you", "for", "on",
            "it", "this", "that", "really", "का", "की", "के", "है", "में", "से", "को", "और", "क्या", "कैसे", "क्यों"}
    return {w for w in re.findall(r"[\w₹$%]+", (t or "").lower()) if w not in stop and len(w) > 1}


def _similar(a: str, b: str) -> float:
    x, y = _words(a), _words(b)
    return len(x & y) / len(x | y) if x and y else 0.0


def check_originality(db, vid: int, seo: dict, script: dict) -> tuple[list[str], list[str], str]:
    """YouTube does not monetize 'generic, repetitive or template-based' channels (policy update July 2026):
    a new video must not look like a copy of one of our earlier videos (title, opening line)."""
    problems, warnings = [], []
    scenes = script.get("scenes") or []
    first = re.split(r"(?<=[.?!।])\s+", " ".join(((scenes[0].get("narration") if scenes else "") or "").split()))
    opener = first[0] if first else ""
    title = seo.get("title") or ""
    for v in db.list_videos(kind="long", limit=40):
        if v["id"] == vid or v.get("status") == "failed":
            continue
        t = v.get("title") or ""
        sim = _similar(title, t)
        if sim >= 0.6:
            problems.append(f"title is almost the same as video #{v['id']} ({t[:50]!r})")
        elif sim >= 0.45:
            warnings.append(f"title is close to video #{v['id']} ({t[:50]!r})")
        old = (v.get("meta") or {}).get("opener") or ""
        if opener and old and _similar(opener, old) >= 0.5:
            warnings.append(f"opening line is like video #{v['id']} (vary how videos start)")
    lines = [x for x in ((script.get("thumbnail_idea") or {}).get("lines") or []) if isinstance(x, dict)]
    if lines:  # 13 Dec thumbnail v2: 2-3 styled lines of 3-9 words in total (reference thumbnails)
        words = sum(len(str(x.get("text", "")).split()) for x in lines)
        if words > 6:
            problems.append(f"thumbnail lines have {words} words (max 6, one clear idea)")
        nums = sum(1 for x in lines for w in str(x.get("text", "")).split() if any(c.isdigit() for c in w))
        if nums > 1:
            problems.append(f"thumbnail has {nums} numbers (max 1 - a pile of numbers makes no sense to a stranger)")
        return problems, warnings, opener
    words = len((seo.get("thumbnail_text") or "").split())
    if words > 6:
        problems.append(f"thumbnail text has {words} words (max 4 are readable on a phone)")
    elif words > 4:
        warnings.append(f"thumbnail text has {words} words (aim for 2-4)")
    return problems, warnings, opener


def check_hook(script: dict, voice: dict, english: bool) -> tuple[list[str], list[str]]:
    """The first 30 seconds decide whether YouTube keeps showing a video."""
    problems, warnings = [], []
    scenes = script.get("scenes") or []
    if not scenes:
        return ["no scenes"], []
    # whole sentences (the voice step also cuts long ones at commas; here the full sentence counts)
    first = [x for x in re.split(r"(?<=[.?!।])\s+", " ".join((scenes[0].get("narration") or "").split())) if x]
    first_sentence = first[0] if first else ""
    n = len(first_sentence.split())
    if n > 24:
        problems.append(f"hook: first sentence has {n} words (should be at most ~14)")
    elif n > 16:
        warnings.append(f"hook: first sentence has {n} words (aim for at most 14)")
    vis0 = str(scenes[0].get("board", "")) + str(scenes[0].get("beats", ""))
    opening = " ".join(sc.get("narration", "") for sc in scenes[:3]) + " " + vis0
    if not re.search(r"\d", vis0) and not re.search(r"\d", opening):
        warnings.append("hook: no number in the first scenes")
    bad = ["welcome back", "in this video", "today we", "hey guys", "नमस्ते", "दोस्तों", "आज हम"]
    if any(b in first_sentence.lower() for b in bad):
        problems.append(f"hook: video opens with a greeting/intro: {first_sentence[:60]!r}")
    if "board" in scenes[0] and not any(int(e.get("at", 0) or 0) == 0 for e in scenes[0].get("board") or []):
        warnings.append("hook: nothing is drawn in the first second")
    vs = {s["id"]: s for s in voice.get("scenes", [])}
    t, secs = 0.0, 0.0
    for sc in scenes:
        d = float((vs.get(sc["id"]) or {}).get("duration") or 0)
        if t + d > 30:
            break
        t += d
    if vs and float((vs.get(scenes[0]["id"]) or {}).get("duration") or 0) > 16:
        warnings.append("hook: the first scene is longer than 16 seconds")
    return problems, warnings


def check_frames(final: Path, n: int = 12) -> list[str]:
    """Looks at frames spread over the video: a blank or frozen picture means the render broke."""
    from PIL import Image, ImageStat
    secs = _media_seconds(final)
    if secs < 10:
        return []
    out, prev, frozen = [], None, 0
    tmp = final.with_name("_inspect_frame.png")
    for i in range(n):
        t = secs * (i + 0.5) / n
        try:
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", f"{t:.2f}", "-i", str(final), "-frames:v", "1",
                            "-vf", "scale=320:-1", str(tmp)], check=True, timeout=60)
            with Image.open(tmp) as im:
                g = im.convert("L")
                st = ImageStat.Stat(g)
                small = list(g.resize((32, 18)).getdata())
        except Exception:
            continue
        if st.stddev[0] < 3:
            out.append(f"frame at {t:.0f}s is blank")
        if prev is not None and sum(abs(a - b) for a, b in zip(prev, small)) < 50:
            frozen += 1
        prev = small
    tmp.unlink(missing_ok=True)
    if frozen >= n - 2:
        out.append("the picture hardly changes through the video (frozen render?)")
    return out


def check_loudness(final: Path) -> list[str]:
    try:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(final), "-af", "volumedetect", "-f", "null", "-"],
                           capture_output=True, text=True, timeout=300)
        m = re.search(r"mean_volume:\s*(-?[\d.]+) dB", r.stderr)
        if m and not (-32 <= float(m.group(1)) <= -10):
            return [f"sound level {float(m.group(1)):.0f} dB is outside the normal range (-32 to -10)"]
    except Exception:
        pass
    return []


def check_package(seo: dict, script: dict, wd: Path, english: bool) -> tuple[list[str], list[str]]:
    from PIL import Image
    problems, warnings = [], []
    title = seo.get("title", "")
    if len(title) < 20:
        warnings.append(f"title is very short ({len(title)} characters)")
    letters = [c for c in title if c.isalpha() and c.isascii()]
    if letters and sum(c.isupper() for c in letters) / len(letters) > 0.8:
        warnings.append("title is almost all CAPITALS")
    if english and re.search(r"[\u0900-\u097F]", title + seo.get("description", "")):
        problems.append("English channel: Hindi letters in the title or description")
    th = wd / seo.get("thumbnail", "thumbnail.jpg")
    if th.exists():
        if th.stat().st_size > 2_000_000:
            problems.append("thumbnail is larger than YouTube's 2 MB limit")
        with Image.open(th) as im:
            if im.size != (1280, 720):
                warnings.append(f"thumbnail size {im.size} (should be 1280x720)")
    urls = [s.get("url", "") for s in script.get("sources") or [] if str(s.get("url", "")).startswith("http")]
    if len(urls) < 3:
        warnings.append(f"only {len(urls)} source link(s) in the script (facts should come from 3+ sources)")
    return problems, warnings


def picture_hold(cfg, wd: Path) -> tuple[float, str]:
    """Longest time one picture stays on screen without a cut (across scene cuts too) and a problem if too long."""
    limit = float(cfg.get("art.max_hold_seconds", 14))
    t_start, carry, carry_from = 0.0, None, 0.0
    worst = (0.0, 0.0)
    for e in (read_json(wd / "visuals.json", {}) or {}).get("scenes") or []:
        h = e.get("holds") or (read_json(wd / (str(e.get("clip", "")) + ".holds.json"), None) if e.get("clip") else None)
        dur = float(e.get("duration") or 0)
        if h:
            if carry is not None and h["first"] == carry[0]:              # same picture across the scene cut
                worst = max(worst, (carry[1] + float(h["first_len"]), carry_from))
            worst = max(worst, (float(h["longest"]), t_start + float(h["at"])))
            carry, carry_from = (h["last"], float(h["last_len"])), t_start + dur - float(h["last_len"])
        else:
            carry = None
        t_start += dur
    if worst[0] > limit:
        m, s_ = divmod(int(worst[1]), 60)
        return round(worst[0], 1), (f"video: one picture stays {worst[0]:.0f} s without a cut at {m}:{s_:02d} "
                                    f"(limit {limit:.0f} s) - viewers get bored; remake when pictures are available")
    return round(worst[0], 1), ""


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
    # 15 Dec: a cinema video must really have its AI pictures (two videos passed with none)
    if str(cfg.get("production.visual", "board")) == "cinema":
        art = (read_json(wd / "visuals.json", {}) or {}).get("art") or {}
        have = int(art.get("made", 0) or 0) + int(art.get("reused", 0) or 0)
        want = int(art.get("planned", 0) or 0)
        if have == 0:
            problems.append("video: no AI pictures at all (Cloudflare refused) - remake when pictures are available")
        elif want and have < 0.7 * want:
            problems.append(f"video: only {have} of {want} planned AI pictures were made")
    # 16 Dec: one picture stayed 1.5 minutes at the end (pictures ran out). Never again: a picture that stays
    # longer than art.max_hold_seconds without a cut fails the video (it never reaches Prasad)
    if str(cfg.get("production.visual", "board")) == "cinema":
        hold, prob = picture_hold(cfg, wd)
        checks["longest_picture_hold"] = hold
        if prob:
            problems.append(prob)
    # 13 Dec: whisper heard each scene - far more words than the script means repeated audio, far fewer
    # means missing audio (Gemini can repeat or drop a passage)
    for sc_v, sc_s in zip(voice.get("scenes") or [], script.get("scenes") or []):
        heard = sc_v.get("words")
        if not heard:
            continue
        n = len(str(sc_s.get("narration", "")).split())
        if len(heard) > 1.3 * n + 6:
            problems.append(f"voice: scene {sc_s.get('id')}: {len(heard)} words heard for {n} in the script "
                            "(part of the audio is repeated)")
        elif len(heard) < 0.6 * n - 3:
            problems.append(f"voice: scene {sc_s.get('id')}: only {len(heard)} words heard for {n} in the script "
                            "(part of the audio is missing)")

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

    # 6. hook, picture, sound level, packaging details
    from ..lang import is_en
    english = is_en(cfg)
    p, w = check_hook(script, voice, english)
    problems += p
    warnings += w
    if final.exists():
        problems += [f"picture: {x}" for x in check_frames(final)]
        problems += [f"sound: {x}" for x in check_loudness(final)]
    p, w = check_package(seo, script, wd, english)
    problems += p
    warnings += w
    p, w, opener = check_originality(db, vid, seo, script)
    problems += [f"originality: {x}" for x in p]
    warnings += [f"originality: {x}" for x in w]
    if opener:
        db.merge_meta(vid, opener=opener[:200])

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
