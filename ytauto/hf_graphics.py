"""23 Dec (Prasad: "B mix"): the long video's graphics drawn by HyperFrames over our own picture clip.

Per scene: cinema renders the clean clip (pictures + 2.5D camera, no cards); this module writes a HyperFrames
composition with that clip as a <video> background and the scene's cards on top (count-up numbers, running total,
versus, bars; other card types as the classic card picture), renders it, and re-encodes it with the same settings
as every other clip so the clips still join without re-encoding. Same card timing as the classic clip (the cinema
planner decides it). Any failure raises hf_short.HFError and the caller renders the classic clip instead.
"""
from __future__ import annotations

import html
import json
import shutil
import subprocess
from pathlib import Path

from . import hf_short
from .hf_short import GSAP_URL, HFError, number_text

W, H = 1920, 1080


def has_cards(sc: dict) -> bool:
    return any(isinstance(b, dict) and b.get("type") not in (None, "scene") for b in sc.get("beats") or [])


def build(cfg, folder: Path, clean_clip: Path, sc: dict, sv: dict, seed: int) -> list[dict]:
    """Writes folder/index.html (+ clip, fonts, card pictures). Returns the planned cards."""
    shutil.rmtree(folder, ignore_errors=True)
    (folder / "img").mkdir(parents=True)
    shutil.copy(clean_clip, folder / "clip.mp4")
    for f in ("Anton-Regular.ttf", "Poppins-ExtraBold.ttf"):
        src = Path(cfg.fonts_dir) / f
        if src.exists():
            shutil.copy(src, folder / f)
    _, cards = hf_short.plan_scene(cfg, sc, sv, 0.0, seed, size=(W, H))
    dur = float(sv["duration"])
    for i, c in enumerate(cards):
        s = c.pop("_shot")
        cs = c.pop("_cs")
        c["side"] = "top-left" if c["tally"] else str(getattr(s, "card_side", "bottom-left"))
        if c["type"] not in ("number", "versus", "bars"):
            img = cs._card(s, 6.0)
            img.save(folder / "img" / f"card{i:02d}.png")
            c["png"] = f"img/card{i:02d}.png"
        c["t1"] = min(c["t1"], dur)
    (folder / "index.html").write_text(_html(cards, dur), encoding="utf-8")
    (folder / "plan.json").write_text(json.dumps(cards, indent=1), encoding="utf-8")
    return cards


def _pos(c: dict) -> str:
    return "top:46px;left:60px" if c["side"] == "top-left" else "bottom:60px;left:60px"


def _html(cards: list[dict], dur: float) -> str:
    els, js = [], []
    for i, c in enumerate(cards):
        d = max(0.3, c["t1"] - c["t0"])
        lab = html.escape(c["label"].upper())
        clip = f'id="c{i}" class="clip card" style="{_pos(c)}" data-start="{c["t0"]:.3f}" data-duration="{d:.3f}" data-track-index="{2 + i % 3}"'
        if c["type"] == "number":
            start = c["from"] if c["tally"] else 0
            size = "tally" if c["tally"] else "big"
            els.append(f'<div {clip}><div class="lab">{lab}</div><div class="num {size}" id="n{i}">'
                       f'{html.escape(number_text(start, c["prefix"], c["suffix"])[0])}</div></div>')
            js.append(f'tl.from("#c{i}", {{opacity:0, y:30, scale:0.85, duration:0.35, ease:"back.out(2)"}}, {c["t0"]:.3f});')
            js.append(f'count("#n{i}", {start}, {c["value"]}, {c["dec"]}, {json.dumps(c["prefix"])}, '
                      f'{json.dumps(c["suffix"])}, {c["t0"] + 0.15:.3f}, 1.1);')
            js.append(f'tl.to("#c{i}", {{scale:1.08, duration:0.12, yoyo:true, repeat:1, transformOrigin:"left center"}}, {c["t0"] + 1.25:.3f});')
        elif c["type"] == "versus":
            l, r = c["sides"]
            els.append(f'<div {clip}><div class="lab">{html.escape(c["title"].upper())}</div><div class="row">'
                       f'<div class="side" id="vl{i}"><div class="v">{html.escape(l["value"])}</div><div class="sl">{html.escape(l["label"])}</div></div>'
                       f'<div class="vsx">VS</div>'
                       f'<div class="side" id="vr{i}"><div class="v hot">{html.escape(r["value"])}</div><div class="sl">{html.escape(r["label"])}</div></div>'
                       f'</div></div>')
            js.append(f'tl.from("#c{i}", {{opacity:0, y:30, duration:0.35, ease:"power2.out"}}, {c["t0"]:.3f});')
            js.append(f'tl.from("#vl{i}", {{opacity:0, x:-60, duration:0.3}}, {c["t0"] + 0.25:.3f});')
            js.append(f'tl.from("#vr{i}", {{opacity:0, x:60, duration:0.3}}, {c["t0"] + 0.8:.3f});')
        elif c["type"] == "bars":
            rows = "".join(f'<div class="br"><div class="bl">{html.escape(b["label"])}</div><div class="bt">'
                           f'<div class="bf" id="b{i}_{k}" style="width:{max(4, b["share"] * 100):.1f}%"></div></div>'
                           f'<div class="bv">{html.escape(b["text"])}</div></div>' for k, b in enumerate(c["bars"]))
            els.append(f'<div {clip}><div class="lab">{html.escape(c["title"].upper())}</div>{rows}</div>')
            js.append(f'tl.from("#c{i}", {{opacity:0, y:30, duration:0.35, ease:"power2.out"}}, {c["t0"]:.3f});')
            for k in range(len(c["bars"])):
                js.append(f'tl.from("#b{i}_{k}", {{width:"0%", duration:0.7, ease:"power2.out"}}, {c["t0"] + 0.3 + k * 0.25:.3f});')
        else:
            els.append(f'<div id="c{i}" class="clip cardimg" style="{_pos(c)}" data-start="{c["t0"]:.3f}" '
                       f'data-duration="{d:.3f}" data-track-index="{2 + i % 3}"><img src="{c["png"]}"></div>')
            js.append(f'tl.from("#c{i}", {{opacity:0, y:30, duration:0.35, ease:"power2.out"}}, {c["t0"]:.3f});')
        js.append(f'tl.to("#c{i}", {{opacity:0, duration:0.3}}, {max(c["t0"] + 0.4, c["t1"] - 0.3):.3f});')
    return f"""<!doctype html>
<html><head><meta charset="utf-8">
<style>
@font-face{{font-family:Anton;src:url(Anton-Regular.ttf)}}
@font-face{{font-family:PopX;src:url(Poppins-ExtraBold.ttf)}}
html,body{{margin:0;background:#000;overflow:hidden}}
#stage{{position:relative;width:{W}px;height:{H}px;overflow:hidden;background:#000}}
#bgv{{position:absolute;inset:0;width:100%;height:100%}}
.card{{position:absolute;padding:14px 34px 18px;border-radius:24px;background:rgba(12,14,22,.80);
  border:3px solid #FFD400;color:#fff;font-family:PopX,sans-serif;box-shadow:0 14px 40px rgba(0,0,0,.55);z-index:5}}
.card .lab{{font-size:28px;letter-spacing:3px;color:#FFD400}}
.num{{font-family:Anton,PopX,sans-serif;line-height:1.05}} .num.big{{font-size:112px}} .num.tally{{font-size:80px}}
.row{{display:flex;align-items:center;gap:24px;margin-top:6px}} .side{{min-width:260px;text-align:center}}
.v{{font-family:Anton,PopX,sans-serif;font-size:88px;line-height:1.05}} .hot{{color:#FF5A4E}}
.sl{{font-size:26px;color:#ddd}} .vsx{{font-family:Anton,sans-serif;font-size:50px;color:#FFD400}}
.br{{display:flex;align-items:center;gap:16px;margin:10px 0;width:760px}} .bl{{width:190px;font-size:30px}}
.bt{{flex:1;height:46px;background:rgba(255,255,255,.12);border-radius:10px;overflow:hidden}}
.bf{{height:100%;background:#FFD400;border-radius:10px}} .bv{{width:170px;font-family:Anton,sans-serif;font-size:46px;text-align:right}}
.cardimg{{position:absolute;z-index:5}} .cardimg img{{max-width:900px;max-height:440px}}
</style></head><body>
<div id="stage" data-composition-id="scene" data-start="0" data-width="{W}" data-height="{H}" data-duration="{dur:.3f}">
<video id="bgv" class="clip" src="clip.mp4" data-start="0" data-duration="{dur:.3f}" data-track-index="0" muted playsinline></video>
{chr(10).join(els)}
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
{chr(10).join(js)}
tl.set({{}}, {{}}, {dur:.3f});
window.__timelines = window.__timelines || {{}};
window.__timelines["scene"] = tl;
</script></body></html>
"""


def render_scene(cfg, folder: Path, out: Path, dur: float, encode_args: list[str], fps: int = 30) -> float:
    """HyperFrames -> out (same codec settings as the other clips). Raises HFError."""
    raw = folder / "hf_raw.mp4"
    secs = hf_short.render(folder, raw)
    from .media import duration
    got = duration(raw)
    if abs(got - dur) > 0.15:
        raise HFError(f"scene length {got:.2f}s, expected {dur:.2f}s")
    p = subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(raw), "-an", *encode_args, "-r", str(fps),
                        "-t", f"{dur:.3f}", str(out)], capture_output=True, text=True)
    if p.returncode != 0 or not out.exists():
        raise HFError(f"re-encode failed: {p.stderr[-300:]}")
    return secs
