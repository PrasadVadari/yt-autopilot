"""22 Dec (Prasad: "Shorts poore HyperFrames se"): a Short drawn as one HyperFrames composition (HTML + GSAP,
rendered to MP4 by the free Apache-2.0 HyperFrames CLI in headless Chrome).

What it draws (1080x1920):
- the long video's AI pictures, same cuts as the classic Short (cinema.CinemaScene decides the shots: word anchors,
  reactions, held cards), each picture large in the middle with a slow camera move, a blurred copy behind it
- big word-by-word captions (2-3 words, the spoken word yellow) - the main hold in the Shorts feed
- the hook headline popping in word by word over the first picture
- number cards that count up (running total included); other cards (bars, versus...) as the classic card picture

Video only: the audio (narration + effects) is the classic mix.m4a, muxed by FFmpeg, so voice timing is exactly the
classic Short's. Any failure raises HFError and the caller falls back to the classic Short (never lose a Short).
"""
from __future__ import annotations

import html
import json
import logging
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

log = logging.getLogger("ytauto.hf_short")

HF_VERSION = "0.10.59"        # pinned: a new release never changes tonight's video by surprise
GSAP_URL = "https://cdn.jsdelivr.net/npm/gsap@3.12.5/dist/gsap.min.js"
W, H = 1080, 1920
PIC_H = 1060                  # picture height on screen (a 2:1 picture is then 2120 wide: it pans across)
PIC_CY = 0.43                 # picture centre (share of the height)
CAP_Y = 1200                  # caption line (top): above YouTube's title/buttons at the bottom of a Short
CARD_Y = 120                  # number / chart cards (top)


class HFError(RuntimeError):
    pass


# ---------------------------------------------------------------- timeline (pure python, tested)
def caption_chunks(words: list[dict], offset: float, max_words: int = 3, max_gap: float = 0.6) -> list[dict]:
    """Spoken words -> on-screen chunks of up to 3 words. A chunk also ends at a sentence end or a pause."""
    out, cur = [], []
    for w in words or []:
        txt = str(w.get("w", "")).strip()
        if not txt:
            continue
        if cur and (len(cur) >= max_words or float(w["s"]) + offset - float(cur[-1]["e"]) > max_gap
                    or re.search(r"[.!?]$", cur[-1]["w"])):
            out.append(cur)
            cur = []
        cur.append({"w": txt, "s": float(w["s"]) + offset, "e": float(w["e"]) + offset})
    if cur:
        out.append(cur)
    chunks = []
    for i, c in enumerate(out):
        end = out[i + 1][0]["s"] if i + 1 < len(out) else c[-1]["e"] + 0.4
        end = min(end, c[-1]["e"] + 0.7)
        chunks.append({"t0": round(c[0]["s"], 3), "t1": round(max(end, c[0]["s"] + 0.25), 3), "words": c})
    return chunks


def script_words(words: list[dict], narration: str) -> list[dict]:
    """Whisper's word times with the script's spelling: a misheard word ("fin" for "and") is replaced by the
    script word it lines up with (one-for-one only). Numbers whisper wrote as digits ("$10,000") stay digits."""
    import difflib
    norm = lambda s: re.sub(r"[^a-z0-9']", "", s.lower())
    heard = [dict(w) for w in words or []]
    said = [x for x in str(narration or "").split() if norm(x)]
    a, b = [norm(x) for x in said], [norm(str(w.get("w", ""))) for w in heard]
    ops = difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
    for op, i1, i2, j1, j2 in reversed(ops):              # from the end, so earlier indexes stay valid
        if op != "replace":
            continue
        if i2 - i1 == j2 - j1:
            for k in range(i2 - i1):
                if not any(c.isdigit() for c in b[j1 + k]):
                    heard[j1 + k]["w"] = said[i1 + k]
        elif (i2 - i1 <= 4 and j2 - j1 <= 4 and not any(c.isdigit() for x in b[j1:j2] for c in x)
              and not any(c.isdigit() for x in a[i1:i2] for c in x)):
            # "Kelly Bluebug" for "Kelly Blue Book": the script words share the heard words' time
            s0, e0, n = float(heard[j1]["s"]), float(heard[j2 - 1]["e"]), i2 - i1
            heard[j1:j2] = [{"w": said[i1 + k], "s": round(s0 + (e0 - s0) * k / n, 3),
                             "e": round(s0 + (e0 - s0) * (k + 1) / n, 3)} for k in range(n)]
    return merge_numbers(_fuzzy_fix(heard, said))


def _fuzzy_fix(heard: list[dict], said: list[str]) -> list[dict]:
    """Second pass for misheard words the alignment could not place (next to a number): a heard word that is not
    in the script is replaced by the nearby script word (or two words: "Bluebug" -> "Blue Book") it most looks like."""
    import difflib
    norm = lambda s: re.sub(r"[^a-z0-9']", "", s.lower())
    vocab = {norm(x) for x in said}
    out: list[dict] = []
    for j, w in enumerate(heard):
        h = norm(str(w.get("w", "")))
        if not h or h in vocab or any(c.isdigit() for c in h) or not said:
            out.append(w)
            continue
        c = round(j * len(said) / max(1, len(heard)))
        best, best_score, pick = 0.0, -9.0, None
        for i in range(max(0, c - 15), min(len(said), c + 16)):
            for k in (1, 2):
                if i + k > len(said):
                    continue
                cand = said[i:i + k]
                joined = "".join(norm(x) for x in cand)
                r = difflib.SequenceMatcher(None, h, joined).ratio()
                score = r - 0.3 * abs(len(h) - len(joined)) / len(h)    # prefer a match of about the same length
                if score > best_score:
                    best_score, best, pick = score, r, cand
        if pick and best >= (0.65 if len(h) >= 6 else 0.8):   # long words: "bluebug"~"bluebook" is 0.67
            s0, e0, n = float(w["s"]), float(w["e"]), len(pick)
            out += [{"w": pick[k] + (re.search(r"[,.!?]+$", str(w["w"])).group(0) if k == n - 1 and re.search(r"[,.!?]+$", str(w["w"])) and not re.search(r"[,.!?]$", pick[k]) else ""),
                     "s": round(s0 + (e0 - s0) * k / n, 3), "e": round(s0 + (e0 - s0) * (k + 1) / n, 3)} for k in range(n)]
        else:
            out.append(w)
    return out


def merge_numbers(words: list[dict]) -> list[dict]:
    """Whisper sometimes splits "$56,221." into "$56" + ",221." - join them so the caption shows one number."""
    out: list[dict] = []
    for w in words:
        txt = str(w.get("w", ""))
        if out and re.match(r"^[,.]\d", txt) and re.search(r"\d$", out[-1]["w"]):
            out[-1] = dict(out[-1], w=out[-1]["w"] + txt, e=w["e"])
        else:
            out.append(dict(w))
    return out


def number_text(v: float, prefix: str = "", suffix: str = "") -> tuple[str, int]:
    """Final text and decimals, the same as the classic card (motion.fmt_num)."""
    from .motion import fmt_num
    s = fmt_num(v, prefix, suffix)
    m = re.search(r"\.(\d+)", s)
    return s, (len(m.group(1)) if m else 0)


def plan_scene(cfg, sc: dict, sv: dict, offset: float, seed: int, size=(W, H)) -> tuple[list[dict], list[dict]]:
    """Shots and cards of one scene, on the Short's global clock, from the same planner as the classic Short."""
    from . import cinema, whiteboard
    cs = cinema.CinemaScene(cfg.fonts_dir, str(cfg.get("look.theme", "paper")), sc.get("beats") or [],
                            whiteboard.sentence_times(sv), float(sv["duration"]), whiteboard.sentence_texts(sv),
                            size=size, seed=seed, words=sv.get("words"))
    shots, cards, seen = [], [], set()
    for s in cs.shots:
        if s.img is None:
            continue
        shots.append({"img": str(s.img), "t0": round(offset + s.t0, 3), "t1": round(offset + s.t1, 3),
                      "g0": round(offset + getattr(s, "g0", s.t0), 3), "g1": round(offset + getattr(s, "g1", s.t1), 3),
                      "move": s.move, "kind": s.kind})
        if s.beat is None or id(s.beat) in seen:
            continue
        seen.add(id(s.beat))
        ev = s.beat.ev
        t0 = offset + float(getattr(s, "card_t0", None) or max(s.t0, float(getattr(s.beat, "spoken", s.t0))))
        # a card stays until the next card, or at least CARD_MIN (held over later pictures)
        card = {"t0": round(t0, 3), "type": s.beat.type, "tally": bool(ev.get("tally")),
                "label": str(ev.get("label") or ""), "_shot": s, "_cs": cs}
        if s.beat.type == "versus":
            card["title"] = str(ev.get("title") or "")
            card["sides"] = [{"label": str((ev.get(k) or {}).get("label") or ""),
                              "value": str((ev.get(k) or {}).get("value") or "")} for k in ("left", "right")]
        elif s.beat.type == "bars":
            from .motion import fmt_num, num
            items = [i for i in (ev.get("items") or []) if isinstance(i, dict)][:4]
            top = max([num(i.get("value")) for i in items] or [1]) or 1
            card["title"] = str(ev.get("title") or "")
            card["bars"] = [{"label": str(i.get("label") or ""), "share": round(num(i.get("value")) / top, 3),
                             "text": fmt_num(num(i.get("value")), str(ev.get("prefix") or ""), str(ev.get("suffix") or ""))}
                            for i in items]
        if s.beat.type == "number":
            from .motion import num
            v = num(ev.get("value"))
            card["text"], card["dec"] = number_text(v, str(ev.get("prefix") or ""), str(ev.get("suffix") or ""))
            card["value"], card["from"] = v, num(ev.get("from"), 0.0) if ev.get("from") is not None else 0.0
            card["prefix"], card["suffix"] = str(ev.get("prefix") or ""), str(ev.get("suffix") or "")
        cards.append(card)
    for i, c in enumerate(cards):
        nxt = cards[i + 1]["t0"] if i + 1 < len(cards) else offset + float(sv["duration"])
        c["t1"] = round(max(min(nxt, c["t0"] + 6.0), c["t0"] + cinema.CARD_MIN), 3)
        if c["tally"]:                                    # the running total stays to the end of its scene
            c["t1"] = round(max(c["t1"], offset + float(sv["duration"])), 3)
    return shots, cards


# ---------------------------------------------------------------- composition
MAX_HOLD = 10.0               # a Short never shows one picture longer than this without a cut


def longest_hold(shots: list[dict]) -> float:
    """Longest time the same picture stays on screen in a row (a reaction cut counts as a cut)."""
    best, i = 0.0, 0
    while i < len(shots):
        j = i
        while j + 1 < len(shots) and shots[j + 1]["img"] == shots[i]["img"]:
            j += 1
        best = max(best, shots[j]["t1"] - shots[i]["t0"])
        i = j + 1
    return best


def _move(move: str, span: float) -> tuple[dict, dict]:
    """Camera move -> GSAP from/to (x in px of the picture's extra width, scale)."""
    extra = 2120 - W
    pan = min(extra * 0.42, 60 * span)
    m = {"pan-right": ({"x": pan / 2, "scale": 1.02}, {"x": -pan / 2, "scale": 1.06}),
         "pan-left": ({"x": -pan / 2, "scale": 1.02}, {"x": pan / 2, "scale": 1.06}),
         "push-in": ({"x": 0, "scale": 1.0}, {"x": 0, "scale": 1.12}),
         "pull-out": ({"x": 0, "scale": 1.12}, {"x": 0, "scale": 1.0}),
         "rise": ({"y": 30, "scale": 1.04}, {"y": -30, "scale": 1.08})}
    return m.get(move, ({"x": 0, "scale": 1.03}, {"x": 0, "scale": 1.10}))


def build(cfg, sdir: Path, short: dict, script: dict, voice: dict, chosen: list[int], hook_d: float,
          total: float) -> Path:
    """Writes sdir/hf/index.html (+ pictures, fonts). Returns the folder."""
    import cv2
    out = sdir / "hf"
    shutil.rmtree(out, ignore_errors=True)
    (out / "img").mkdir(parents=True)
    for f in ("Anton-Regular.ttf", "Poppins-ExtraBold.ttf"):
        src = Path(cfg.fonts_dir) / f
        if src.exists():
            shutil.copy(src, out / f)
    vmap = {s["id"]: s for s in voice["scenes"]}
    scenes = {sc["id"]: sc for sc in script["scenes"]}
    shots, cards, chunks, t = [], [], [], hook_d
    hook = short.get("hook_audio")
    if hook:
        hw = hook.get("words") or [{"w": x, "s": s["start"] + (s["end"] - s["start"]) * k / max(1, len(s["text"].split())),
                                    "e": s["start"] + (s["end"] - s["start"]) * (k + 1) / max(1, len(s["text"].split()))}
                                   for s in hook.get("sentences", []) for k, x in enumerate(s["text"].split())]
        chunks += caption_chunks(hw, 0.0)
    for sid in chosen:
        sh, cd = plan_scene(cfg, scenes[sid], vmap[sid], t, sid)
        shots += sh
        cards += cd
        chunks += caption_chunks(script_words(vmap[sid].get("words") or [], scenes[sid].get("narration", "")), t)
        t += float(vmap[sid]["duration"])
    if not shots:
        raise HFError("no pictures for this Short")
    if hook_d > 0:
        # the hook plays over a DIFFERENT picture than the first story shot (22 Dec test: hook + first scene on
        # one picture = 15 s without a cut)
        pick = next((s for s in shots if s["img"] != shots[0]["img"] and s["kind"] != "reaction"), shots[0])
        first = dict(pick)
        first.update({"t0": 0.0, "t1": hook_d, "g0": 0.0, "g1": hook_d, "move": "push-in", "kind": "hook"})
        shots.insert(0, first)
    shots[-1]["t1"] = max(shots[-1]["t1"], total)
    longest = longest_hold(shots)
    if longest > MAX_HOLD:
        raise HFError(f"one picture stays {longest:.1f}s (max {MAX_HOLD}s)")
    # pictures: copy once each + a blurred dark copy for the background
    names: dict[str, str] = {}
    for s in shots:
        if s["img"] in names:
            continue
        n = f"p{len(names):03d}"
        im = cv2.imread(s["img"])
        if im is None:
            raise HFError(f"picture not readable: {s['img']}")
        cv2.imwrite(str(out / "img" / f"{n}.jpg"), im, [cv2.IMWRITE_JPEG_QUALITY, 92])
        bg = cv2.resize(im, (round(im.shape[1] * H / im.shape[0]), H))
        x = (bg.shape[1] - W) // 2
        bg = cv2.convertScaleAbs(cv2.GaussianBlur(bg[:, x:x + W], (0, 0), 28), alpha=0.42)
        cv2.imwrite(str(out / "img" / f"{n}_bg.jpg"), bg, [cv2.IMWRITE_JPEG_QUALITY, 85])
        names[s["img"]] = n
    # cards that are not a plain number: the classic card picture, drawn finished
    for i, c in enumerate(cards):
        if c["type"] not in ("number", "versus", "bars"):
            img = c["_cs"]._card(c["_shot"], 6.0)
            img.save(out / "img" / f"card{i:02d}.png")
            c["png"] = f"img/card{i:02d}.png"
        c.pop("_shot", None)
        c.pop("_cs", None)
    (out / "index.html").write_text(_html(short, shots, cards, chunks, names, total, hook_d), encoding="utf-8")
    (out / "plan.json").write_text(json.dumps({"shots": shots, "cards": cards, "chunks": chunks}, indent=1),
                                   encoding="utf-8")
    return out


def _html(short, shots, cards, chunks, names, total, hook_d) -> str:
    els, js = [], []
    # pictures: one layer per shot (bg + picture); the camera move runs over the same-picture group
    for i, s in enumerate(shots):
        n = names[s["img"]]
        d = max(0.05, s["t1"] - s["t0"])
        els.append(f'<div id="s{i}" class="clip shot" data-start="{s["t0"]:.3f}" data-duration="{d:.3f}" '
                   f'data-track-index="{1 + i % 2}"><img class="bg" src="img/{n}_bg.jpg">'
                   f'<img class="pic" id="p{i}" src="img/{n}.jpg"></div>')
        span = max(0.5, s["g1"] - s["g0"])
        a, b = _move(s["move"], span)
        q0 = (s["t0"] - s["g0"]) / span
        q1 = (s["t1"] - s["g0"]) / span
        lerp = lambda k: {key: round(a.get(key, 0) + (b.get(key, 0) - a.get(key, 0)) * k, 2) for key in set(a) | set(b)}
        js.append(f'tl.fromTo("#p{i}", {json.dumps(lerp(q0))}, {{...{json.dumps(lerp(q1))}, duration:{d:.3f}, ease:"none"}}, {s["t0"]:.3f});')
        if i > 0 and s["kind"] in ("reaction", "return", ""):
            js.append(f'tl.from("#s{i}", {{opacity:0, duration:0.18}}, {s["t0"]:.3f});')
    # hook headline, word by word
    words = [w for w in str(short.get("hook_text") or "").split() if w][:6]
    if hook_d > 0 and words:
        spans = "".join(f'<span class="hw" id="hw{k}">{html.escape(w.upper())}</span> ' for k, w in enumerate(words))
        els.append(f'<div id="hook" class="clip" data-start="0" data-duration="{hook_d:.3f}" data-track-index="5">{spans}</div>')
        for k in range(len(words)):
            js.append(f'tl.from("#hw{k}", {{opacity:0, scale:0.4, y:40, duration:0.28, ease:"back.out(3)"}}, {0.15 + k * 0.32:.3f});')
    # cards
    for i, c in enumerate(cards):
        d = max(0.3, c["t1"] - c["t0"])
        lab = html.escape(c["label"].upper())
        if c["type"] == "number":
            els.append(f'<div id="c{i}" class="clip card{" tally" if c["tally"] else ""}" data-start="{c["t0"]:.3f}" '
                       f'data-duration="{d:.3f}" data-track-index="6"><div class="lab">{lab}</div>'
                       f'<div class="num" id="n{i}">{html.escape(number_text(c["from"] if c["tally"] else 0, c["prefix"], c["suffix"])[0])}</div></div>')
            js.append(f'tl.from("#c{i}", {{opacity:0, scale:0.6, duration:0.35, ease:"back.out(2)"}}, {c["t0"]:.3f});')
            js.append(f'count("#n{i}", {c["from"] if c["tally"] else 0}, {c["value"]}, {c["dec"]}, {json.dumps(c["prefix"])}, '
                      f'{json.dumps(c["suffix"])}, {c["t0"] + 0.2:.3f}, 1.1);')
            js.append(f'tl.to("#c{i}", {{scale:1.1, duration:0.12, yoyo:true, repeat:1}}, {c["t0"] + 1.3:.3f});')
        elif c["type"] == "versus":
            l, r = c["sides"]
            els.append(f'<div id="c{i}" class="clip card vs" data-start="{c["t0"]:.3f}" data-duration="{d:.3f}" '
                       f'data-track-index="6"><div class="lab">{html.escape(c["title"].upper())}</div><div class="row">'
                       f'<div class="side" id="vl{i}"><div class="v">{html.escape(l["value"])}</div><div class="sl">{html.escape(l["label"])}</div></div>'
                       f'<div class="vsx">VS</div>'
                       f'<div class="side" id="vr{i}"><div class="v hot">{html.escape(r["value"])}</div><div class="sl">{html.escape(r["label"])}</div></div>'
                       f'</div></div>')
            js.append(f'tl.from("#c{i}", {{opacity:0, scale:0.6, duration:0.35, ease:"back.out(2)"}}, {c["t0"]:.3f});')
            js.append(f'tl.from("#vl{i}", {{opacity:0, x:-80, duration:0.3}}, {c["t0"] + 0.3:.3f});')
            js.append(f'tl.from("#vr{i}", {{opacity:0, x:80, duration:0.3}}, {c["t0"] + 0.9:.3f});')
        elif c["type"] == "bars":
            rows = "".join(f'<div class="br"><div class="bl">{html.escape(b["label"])}</div><div class="bt">'
                           f'<div class="bf" id="b{i}_{k}" style="width:{max(4, b["share"] * 100):.1f}%"></div></div>'
                           f'<div class="bv">{html.escape(b["text"])}</div></div>' for k, b in enumerate(c["bars"]))
            els.append(f'<div id="c{i}" class="clip card bars" data-start="{c["t0"]:.3f}" data-duration="{d:.3f}" '
                       f'data-track-index="6"><div class="lab">{html.escape(c["title"].upper())}</div>{rows}</div>')
            js.append(f'tl.from("#c{i}", {{opacity:0, scale:0.6, duration:0.35, ease:"back.out(2)"}}, {c["t0"]:.3f});')
            for k in range(len(c["bars"])):
                js.append(f'tl.from("#b{i}_{k}", {{width:"0%", duration:0.7, ease:"power2.out"}}, {c["t0"] + 0.3 + k * 0.25:.3f});')
        else:
            els.append(f'<div id="c{i}" class="clip cardimg" data-start="{c["t0"]:.3f}" data-duration="{d:.3f}" '
                       f'data-track-index="6"><img src="{c["png"]}"></div>')
            js.append(f'tl.from("#c{i}", {{opacity:0, y:40, duration:0.35, ease:"power2.out"}}, {c["t0"]:.3f});')
    # captions
    for i, ch in enumerate(chunks):
        d = max(0.2, ch["t1"] - ch["t0"])
        spans = "".join(f'<span class="cw" id="w{i}_{k}">{html.escape(w["w"].upper())}</span> '
                        for k, w in enumerate(ch["words"]))
        els.append(f'<div id="k{i}" class="clip cap" data-start="{ch["t0"]:.3f}" data-duration="{d:.3f}" '
                   f'data-track-index="7">{spans}</div>')
        js.append(f'tl.from("#k{i}", {{scale:0.85, opacity:0, duration:0.12}}, {ch["t0"]:.3f});')
        for k, w in enumerate(ch["words"]):
            js.append(f'tl.set("#w{i}_{k}", {{color:"#FFD400", scale:1.12}}, {w["s"]:.3f});')
            if k < len(ch["words"]) - 1:
                js.append(f'tl.set("#w{i}_{k}", {{color:"#FFFFFF", scale:1}}, {ch["words"][k + 1]["s"]:.3f});')
    body = "\n".join(els)
    script = "\n".join(js)
    return f"""<!doctype html>
<html><head><meta charset="utf-8">
<style>
@font-face{{font-family:Anton;src:url(Anton-Regular.ttf)}}
@font-face{{font-family:PopX;src:url(Poppins-ExtraBold.ttf)}}
html,body{{margin:0;background:#000;overflow:hidden}}
#stage{{position:relative;width:{W}px;height:{H}px;overflow:hidden;background:#000}}
.shot{{position:absolute;inset:0;overflow:hidden}}
.shot .bg{{position:absolute;inset:0;width:100%;height:100%}}
.shot .pic{{position:absolute;height:{PIC_H}px;left:50%;top:{int(H * PIC_CY - PIC_H / 2)}px;margin-left:-1060px;
  border-radius:6px;box-shadow:0 20px 60px rgba(0,0,0,.6)}}
#hook{{position:absolute;left:50px;right:50px;top:150px;text-align:center;font-family:Anton,PopX,sans-serif;font-size:118px;
  line-height:1.08;color:#fff;text-shadow:0 8px 0 #000,0 0 40px rgba(0,0,0,.9);z-index:5}}
.hw{{display:inline-block}} .hw:last-child{{color:#FFD400}}
.card{{position:absolute;left:50%;top:{CARD_Y}px;transform:translateX(-50%);min-width:520px;padding:18px 44px 22px;
  border-radius:30px;background:rgba(12,14,22,.80);border:4px solid #FFD400;color:#fff;text-align:center;z-index:6;
  font-family:PopX,sans-serif;box-shadow:0 18px 50px rgba(0,0,0,.6)}}
.card .lab{{font-size:40px;letter-spacing:3px;color:#FFD400}}
.card .num{{font-family:Anton,PopX,sans-serif;font-size:150px;line-height:1.05}}
.vs{{min-width:900px}} .vs .row{{display:flex;align-items:center;justify-content:center;gap:26px;margin-top:8px}}
.vs .side{{flex:1}} .vs .v{{font-family:Anton,PopX,sans-serif;font-size:104px;line-height:1.05}} .vs .hot{{color:#FF5A4E}}
.vs .sl{{font-size:34px;color:#ddd}} .vsx{{font-family:Anton,sans-serif;font-size:60px;color:#FFD400}}
.bars{{min-width:900px;text-align:left}} .bars .lab{{text-align:center;margin-bottom:10px}}
.br{{display:flex;align-items:center;gap:18px;margin:12px 0}} .bl{{width:200px;font-size:40px}}
.bt{{flex:1;height:58px;background:rgba(255,255,255,.12);border-radius:12px;overflow:hidden}}
.bf{{height:100%;background:#FFD400;border-radius:12px}} .bv{{width:210px;font-family:Anton,sans-serif;font-size:60px;text-align:right}}
.cardimg{{position:absolute;left:0;right:0;top:{CARD_Y}px;text-align:center;z-index:6}}
.cardimg img{{width:980px;max-height:620px;object-fit:contain}}
.cap{{position:absolute;left:40px;right:40px;top:{CAP_Y}px;text-align:center;font-family:Anton,PopX,sans-serif;
  font-size:112px;line-height:1.1;color:#fff;z-index:7;
  text-shadow:0 7px 0 #000,7px 0 0 #000,-7px 0 0 #000,0 -7px 0 #000,0 0 30px rgba(0,0,0,.9)}}
.cw{{display:inline-block;margin:0 10px}}
</style></head><body>
<div id="stage" data-composition-id="short" data-start="0" data-width="{W}" data-height="{H}" data-duration="{total:.3f}">
{body}
</div>
<script src="{GSAP_URL}"></script>
<script>
const tl = gsap.timeline({{paused:true}});
function count(sel, a, b, dec, pre, suf, at, dur) {{
  const o = {{v:a}};
  tl.to(o, {{v:b, duration:dur, ease:"power2.out", onUpdate:() => {{
    document.querySelector(sel).textContent = pre + o.v.toLocaleString("en-US",
      {{minimumFractionDigits:dec, maximumFractionDigits:dec}}) + suf; }}}}, at);
}}
{script}
tl.set({{}}, {{}}, {total:.3f});
window.__timelines = window.__timelines || {{}};
window.__timelines["short"] = tl;
</script></body></html>
"""


# ---------------------------------------------------------------- render
def _cli() -> list[str]:
    exe = os.environ.get("HYPERFRAMES_BIN") or shutil.which("hyperframes")
    return [exe] if exe else ["npx", "-y", f"hyperframes@{HF_VERSION}"]


def _env() -> dict:
    """Own Node 22 (HYPERFRAMES_BIN's folder) first on PATH for HyperFrames only; the rest of the run keeps the
    runner's Node (Claude Code was installed with it)."""
    env = dict(os.environ, HYPERFRAMES_SKIP_SKILLS="1", DO_NOT_TRACK="1")
    exe = os.environ.get("HYPERFRAMES_BIN")
    if exe:
        env["PATH"] = str(Path(exe).parent) + os.pathsep + env.get("PATH", "")
    return env


def render(folder: Path, out: Path, timeout: int = 1500) -> float:
    """HyperFrames -> silent MP4. Returns seconds taken. Raises HFError."""
    env = _env()
    try:
        subprocess.run(_cli() + ["telemetry", "disable"], cwd=folder, env=env, capture_output=True, timeout=120)
    except Exception:  # noqa: BLE001 - telemetry switch is best effort
        pass
    t = time.time()
    try:
        p = subprocess.run(_cli() + ["render", "--no-best-effort", "--fps", "30", "-o", str(out.resolve())],
                           cwd=folder, env=env, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise HFError(f"hyperframes did not run: {e}") from e
    if p.returncode != 0 or not out.exists() or out.stat().st_size < 50_000:
        raise HFError(f"hyperframes render failed ({p.returncode}): {((p.stdout or '') + (p.stderr or ''))[-1500:]}")
    return time.time() - t


def available() -> bool:
    return bool(os.environ.get("HYPERFRAMES_BIN") or shutil.which("hyperframes") or shutil.which("npx"))
