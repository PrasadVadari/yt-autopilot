"""Thumbnail agent + SEO agent."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from ..llm import read_json, write_json
from ..log import get_logger
from ..media import chapter_ts

log = get_logger("package")


# ------------------------------------------------------------------ Thumbnail
def _scene_visuals(sc: dict) -> list[dict]:
    """A v1 scene has one visual; a v2 scene has one per beat."""
    if sc.get("beats"):
        return [b.get("visual") or {} for b in sc["beats"]]
    return [sc.get("visual") or {}]


def _pick_visual(script: dict, scene_id) -> dict:
    scenes = script.get("scenes", [])
    for sc in scenes:
        if sc.get("id") == scene_id:
            for v in _scene_visuals(sc):
                if v.get("type") in ("stat", "chart"):
                    return v
    for t in ("stat", "chart"):
        for sc in scenes:
            for v in _scene_visuals(sc):
                if v.get("type") == t:
                    return v
    return {}


def make_thumbnail(cfg, wd: Path, text: str, highlight: str, script: dict, scene_id=None) -> Path:
    """High-contrast thumbnail: big 2-4 word text on the left, a bright card with the key number/chart right."""
    from .visuals import Fonts, hex_rgb, _fmt
    W, H = 1280, 720
    th = {k: hex_rgb(v) for k, v in cfg.get("video.theme", {}).items()}
    img = Image.new("RGB", (W, H), th["bg"])
    glow = Image.new("L", (W, H), 0)
    ImageDraw.Draw(glow).ellipse((W * 0.45, -H * 0.3, W * 1.3, H * 1.2), fill=120)
    glow = glow.filter(ImageFilter.GaussianBlur(120))
    img = Image.composite(Image.new("RGB", (W, H), th["panel"]), img, glow)
    f = Fonts(cfg.fonts_dir)
    vis = _pick_visual(script, scene_id)
    card = Image.new("RGBA", (500, 440), (0, 0, 0, 0))
    cd = ImageDraw.Draw(card)
    cd.rounded_rectangle((0, 0, 500, 440), radius=36, fill=th["accent"] + (255,))
    if vis.get("type") == "chart" and vis.get("values"):
        vals = list(vis["values"])
        hi = vis.get("highlight")
        i = hi if isinstance(hi, int) and 0 <= hi < len(vals) else len(vals) - 1
        unit = str(vis.get("unit", "")).strip()
        num = _fmt(float(vals[i]))
        vis = {"value": f"{unit}{num}" if unit in ("₹", "$") else (f"{num}{unit}" if unit == "%" else num),
               "label": f"{vis.get('labels', [''] * len(vals))[i]} · {vis.get('title', '')}"[:60]}
    if True:
        value = str(vis.get("value") or "?")
        sz, ln = f.fit(value, "black", 170, 440, 1, min_size=60)
        f.draw(cd, (250, 200), ln[0] if ln else value, "black", sz, th["bg"] + (255,), anchor="mm")
        if vis.get("label"):
            s2, l2 = f.fit(str(vis["label"]).upper(), "black", 38, 440, 2, min_size=22)
            for i, l in enumerate(l2):
                f.draw(cd, (250, 320 + i * s2 * 1.15), l, "black", s2, th["bg"] + (255,), anchor="mt")
    card = card.rotate(-4, resample=Image.BICUBIC, expand=True)
    shadow = Image.new("RGBA", card.size, (0, 0, 0, 0))
    shadow.putalpha(card.split()[3].point(lambda a: 140 if a else 0))
    img.paste(shadow.filter(ImageFilter.GaussianBlur(18)), (W - card.width - 30, (H - card.height) // 2 + 20), shadow.filter(ImageFilter.GaussianBlur(18)))
    img.paste(card, (W - card.width - 50, (H - card.height) // 2), card)
    d = ImageDraw.Draw(img)
    words = str(text).upper().split()
    size, lines = f.fit(" ".join(words), "black", 128, int(W * 0.52), 3, min_size=70)
    y = H / 2 - len(lines) * size * 1.05 / 2
    hl = str(highlight).upper().strip()
    for line in lines:
        x = 56
        for w in line.split():
            col = th["accent"] if hl and hl in w else th["text"]
            f.draw(d, (x, y), w, "black", size, col, stroke=7, stroke_fill=(0, 0, 0))
            x += f.width(w + " ", "black", size)
        y += size * 1.05
    d.rectangle((0, H - 14, W, H), fill=th["accent"])
    out = wd / "thumbnail.jpg"
    img.filter(ImageFilter.SHARPEN).save(out, quality=90)
    return out


# ------------------------------------------------------------------ SEO
DISCLOSURE = ("इस वीडियो की आवाज़ AI वॉइस से बनी है; रिसर्च, स्क्रिप्ट और तथ्यों की जाँच एक इंसान ने की है। "
              "यह जानकारी केवल शिक्षा के लिए है, निवेश सलाह नहीं।")


TITLE_RULES_V3 = """TITLE RULES (the owner found earlier titles boring, e.g. "₹1 Crore Ka Flat: Paisa Kahan Jata Hai? Zameen Ka Khel"):
- A title must make an Indian viewer feel "yeh toh mujhe jaanna hai": a surprising specific number, a contrast
  or a hidden truth, in natural Roman Hinglish, 40-65 characters.
- Good patterns: contrast ("₹1 Crore Ka Flat, Par Eent-Cement Sirf ₹30 Lakh Ka!"), hidden winner ("Aapke Flat
  Par Builder Se Zyada Bank Kamata Hai"), personal stake ("₹1.8 Crore Ki EMI: Yeh Hisaab Koi Nahi Batata").
- No generic labels ("Paisa Kahan Jata Hai", "Explained", "Ka Sach", "Ka Khel"), no ALL CAPS sentences, no
  emoji, no false promises. Every number in the title must appear in the video.
- Write 5 candidates, then pick the best. Thumbnail text: max 4 words that ADD to the title, not repeat it.
"""


def make_wb_thumbnail(cfg, wd, text: str, highlight: str, script: dict, scene_id=None):
    """Whiteboard-style thumbnail: big handwritten words, one highlighted, and a doodle."""
    from PIL import Image, ImageDraw
    from .. import whiteboard as wb

    W, H = 1280, 720
    img = Image.new("RGB", (W, H), wb.BG)
    d = ImageDraw.Draw(img)
    hand = wb.Hand(cfg.fonts_dir)
    tidea = script.get("thumbnail_idea") or {}
    kind = str(tidea.get("doodle") or "notes")
    cast = (script.get("cast") or [{}])[0]
    el = wb.El({"type": "object"}, 0)
    if kind in ("person", "") and cast:
        strokes = wb.person_strokes(wb.PALETTE.get(str(cast.get("color", "blue")), wb.PALETTE["blue"]), "shocked")
    else:
        strokes = wb.doodle(kind, wb.PALETTE["blue"])
    el.place(strokes, 1010, 640, 1.7)
    for pts, fill, w, c in el.strokes:
        if fill is not None and len(pts) > 2:
            d.polygon(pts, fill=fill)
        d.line(pts, fill=c or wb.INK, width=w + 2, joint="curve")
    words = str(text).upper().split()[:5] if all(ord(ch) < 128 for ch in str(text)) else str(text).split()[:5]
    rows, cur = [], []
    for w in words:
        cur.append(w)
        if len(cur) == 2:
            rows.append(cur)
            cur = []
    if cur:
        rows.append(cur)
    size = 150 if len(rows) <= 2 else 118
    y = 110 + size * 0.5
    hl = str(highlight).strip().lower()
    for row in rows:
        x = 70
        for w in row:
            col = wb.PALETTE["red"] if w.strip("!?,.").lower() == hl else wb.INK
            ww = hand.width(w, size)
            hand.draw(d, x + ww / 2, y, w, size, col, stroke=6)
            x += ww + size * 0.28
        y += size * 1.12
    d.line(wb.wobble([(60, y - size * 0.35), (min(820, 60 + 760), y - size * 0.4)], 3, 2.0), fill=wb.PALETTE["orange"], width=12)
    out = wd / "thumbnail.jpg"
    img.save(out, quality=92)
    return out


DISCLOSURE_EN = ("The narration in this video uses an AI voice; research, script and fact-checking were reviewed by a "
                 "human. For education only, not financial advice.")

TITLE_RULES_EN = """TITLE RULES:
- A title must make the viewer think "wait, really?": a surprising specific number, a contrast or a hidden truth,
  40-65 characters, plain American English.
- Good patterns: contrast ("A $40 Rocket Part Costs NASA $4,000"), hidden winner ("The Real Winner of Every
  Satellite Launch Isn't SpaceX"), personal stake ("Your Phone Uses 31 Satellites Every Day").
- No generic labels ("Explained", "The Truth About", "Everything You Need to Know"), no ALL CAPS sentences, no
  emoji, no false promises. Every number in the title must appear in the video.
- Write 5 candidates, then pick the best. Thumbnail text: max 4 words that ADD to the title, not repeat it.
"""


def seo_prompt_en(cfg, script: dict, chapters: list, learnings: dict) -> str:
    style = cfg.get("channel.title_style", "")
    return TITLE_RULES_EN + (f"CHANNEL TITLE STYLE: {style}\n" if style else "") + f"""You are the SEO agent for the English YouTube channel "{cfg.get('channel.name')}" ({cfg.get('channel.niche')}).
Audience: {cfg.get('channel.audience')}
Video summary: {script.get('summary')}
Working title: {script.get('working_title')}
Chapters: {json.dumps([c[1] for c in chapters])}
Thumbnail idea: {json.dumps(script.get('thumbnail_idea', {}))}
Learnings from our analytics: {json.dumps(learnings.get('title_patterns', []) if learnings else [], ensure_ascii=False)}

TODAY'S DATE: {date.today().isoformat()}
Write metadata that is accurate (no clickbait that the video does not deliver; misleading metadata violates
YouTube policy). Title and thumbnail text must be TRUE TODAY: never put an old record or price in them as if it
were current; for fast-changing numbers prefer wording without the number, or include the month/year. Include the
main search phrase people would type. Description intro: 2-3 plain sentences, first one contains the main keyword.

Reply ONLY JSON: {{"titles": ["t1","t2","t3","t4","t5"], "best": 0, "description_intro": "...",
"tags": ["10-18 search phrases"], "hashtags": ["#a","#b","#c"],
"pinned_comment": "a genuine question to viewers", "thumbnail_text": "2-4 WORDS",
"thumbnail_highlight": "one word", "short_titles": ["title for short 1 under 60 chars", "title for short 2"]}}"""


def seo_prompt(cfg, script: dict, chapters: list, learnings: dict) -> str:
    from ..lang import is_en
    if is_en(cfg):
        return seo_prompt_en(cfg, script, chapters, learnings)
    v3 = str(cfg.get("production.style", "v1")) == "v3"
    rules = TITLE_RULES_V3 if v3 else ""
    return rules + f"""You are the SEO agent for the Hinglish YouTube channel "{cfg.get('channel.name')}" ({cfg.get('channel.niche')}).
Video summary: {script.get('summary')}
Working title: {script.get('working_title')}
Chapters: {json.dumps([c[1] for c in chapters])}
Thumbnail idea: {json.dumps(script.get('thumbnail_idea', {}))}
Learnings from our analytics: {json.dumps(learnings.get('title_patterns', []) if learnings else [], ensure_ascii=False)}

TODAY'S DATE: {date.today().isoformat()}
Write metadata that is accurate (no clickbait that the video does not deliver; misleading metadata violates
YouTube policy). Title and thumbnail text must be TRUE TODAY: never put an old record, price or exchange rate in
them as if it were current; for fast-changing numbers prefer wording without the number (e.g. "Weak Rupee"),
or include the month/year. Titles in Roman-script Hinglish or English, 45-70 characters, curiosity + clear topic, include
the main search phrase people in India would type. Description intro in simple Hinglish (Roman or Devanagari),
2-3 sentences, first sentence contains the main keyword.

Reply ONLY JSON: {{"titles": ["t1","t2","t3","t4","t5"], "best": 0, "description_intro": "...",
"tags": ["10-18 tags, mix of Hindi-search and English phrases"], "hashtags": ["#a","#b","#c"],
"pinned_comment": "a genuine question to viewers in Hinglish", "thumbnail_text": "2-4 WORDS",
"thumbnail_highlight": "one word", "short_titles": ["title for short 1 under 60 chars", "title for short 2"]}}"""


def build_description(intro: str, chapters: list, sources: list, credits: list, hashtags: list,
                      extra: str = "", disclosure: str = DISCLOSURE) -> str:
    parts = [intro.strip(), ""]
    if chapters:
        parts.append("⏱ Chapters")
        parts += [f"{chapter_ts(a)} {b}" for a, b in chapters]
        parts.append("")
    if sources:
        parts.append("📚 Sources")
        parts += [f"• {s.get('title', '')}: {s.get('url', '')}" for s in sources[:15]]
        parts.append("")
    if credits:
        authors = sorted({f"{c.get('author')} ({c.get('source')})" for c in credits if c.get("author")})
        parts.append("🎞 Stock footage: " + ", ".join(authors[:12]) + " — via Pexels/Pixabay")
        parts.append("")
    if extra:
        parts += [extra.strip(), ""]
    parts.append(disclosure)
    parts.append("")
    parts.append(" ".join(hashtags[:3]))
    desc = "\n".join(parts)
    return desc.replace("<", "").replace(">", "")[:4900]


def run(cfg, db, claude, vid: int) -> dict:
    from ..lang import is_en
    v = db.get_video(vid)
    wd = cfg.path(v["workdir"])
    out = wd / "seo.json"
    if out.exists() and (wd / "thumbnail.jpg").exists():
        return read_json(out)
    script = read_json(wd / "script.json")
    render = read_json(wd / "render.json")
    visuals = read_json(wd / "visuals.json")
    learnings = read_json(cfg.data_dir / "learnings.json", {}) or {}
    chapters = render.get("chapters", [])
    meta = claude.ask("seo", seo_prompt(cfg, script, chapters, learnings), max_turns=5)
    titles = meta.get("titles") or [script.get("working_title", "Untitled")]
    best = titles[min(int(meta.get("best", 0) or 0), len(titles) - 1)][:100]
    tags = list(dict.fromkeys([*meta.get("tags", []), *cfg.get("publishing.default_tags", [])]))
    while len(",".join(tags)) > 480:
        tags.pop()
    extra = cfg.get("publishing.description_footer", "") or ""
    desc = build_description(meta.get("description_intro", ""), chapters, script.get("sources", []),
                             visuals.get("credits", []), meta.get("hashtags", []), extra,
                             DISCLOSURE_EN if is_en(cfg) else DISCLOSURE)
    tidea = script.get("thumbnail_idea", {}) or {}
    maker = make_wb_thumbnail if str(cfg.get("production.style", "v1")) == "v3" else make_thumbnail
    thumb = maker(cfg, wd, meta.get("thumbnail_text") or tidea.get("text") or best,
                           meta.get("thumbnail_highlight") or tidea.get("highlight", ""), script,
                           tidea.get("visual_scene_id"))
    data = {"title": best, "title_options": titles, "description": desc, "tags": tags,
            "pinned_comment": meta.get("pinned_comment", ""), "thumbnail": thumb.name,
            "short_titles": meta.get("short_titles", []), "hashtags": meta.get("hashtags", [])}
    write_json(out, data)
    db.update_video(vid, title=best)
    return data
