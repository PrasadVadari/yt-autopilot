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
DISCLOSURE = "यह जानकारी केवल शिक्षा के लिए है, निवेश सलाह नहीं।"
# Older uploads had an "AI voice" sentence here; YouTube may turn such a sentence into the AI label by itself.
OLD_DISCLOSURES = ("इस वीडियो की आवाज़ AI वॉइस से बनी है; रिसर्च, स्क्रिप्ट और तथ्यों की जाँच एक इंसान ने की है। ",
                   "The narration in this video uses an AI voice; research, script and fact-checking were reviewed by a "
                   "human. ", "The narration in this video uses an AI voice. ", "इस वीडियो की आवाज़ AI वॉइस से बनी है। ")


TITLE_RULES_V3 = """TITLE RULES (the owner found earlier titles boring, e.g. "₹1 Crore Ka Flat: Paisa Kahan Jata Hai? Zameen Ka Khel"):
- A title must make an Indian viewer feel "yeh toh mujhe jaanna hai": a surprising specific number, a contrast
  or a hidden truth, in natural Roman Hinglish, 40-65 characters.
- Good patterns: contrast ("₹1 Crore Ka Flat, Par Eent-Cement Sirf ₹30 Lakh Ka!"), hidden winner ("Aapke Flat
  Par Builder Se Zyada Bank Kamata Hai"), personal stake ("₹1.8 Crore Ki EMI: Yeh Hisaab Koi Nahi Batata").
- No generic labels ("Paisa Kahan Jata Hai", "Explained", "Ka Sach", "Ka Khel"), no ALL CAPS sentences, no
  emoji, no false promises. Every number in the title must appear in the video.
- Write 5 candidates, then pick the best. Thumbnail text: 2-4 words that ADD to the title, not repeat it;
  if the story has one shocking number, put it in (e.g. "$1,200 HIDDEN FEE") - it is drawn on a big yellow sticker.
  thumbnail_highlight = the one emotional word (it is drawn in yellow).
"""


def make_wb_thumbnail(cfg, wd, text: str, highlight: str, script: dict, scene_id=None):
    """Whiteboard thumbnail, built for a phone screen (seen at ~170 px wide):
    - 2-4 huge words on the left, the key word on a highlighter stripe;
    - a number from the text in a red sticker (numbers get clicks when they surprise);
    - the story's character with a shocked face + the key object on the right, a marker arrow between;
    - the channel's own board colours (look.theme), so channels never share one template."""
    import re as _re
    from PIL import Image, ImageDraw
    from .. import whiteboard as wb

    W, H = 1280, 720
    img = Image.new("RGB", (W, H), wb.BG)
    d = ImageDraw.Draw(img)
    hand = wb.Hand(cfg.fonts_dir)
    tidea = script.get("thumbnail_idea") or {}
    kind = str(tidea.get("doodle") or "notes")
    cast = (script.get("cast") or [{}])[0]

    def draw_el(strokes, x, y, scale, seed):
        el = wb.El({"type": "object"}, seed)
        el.place(strokes, x, y, scale)
        for pts, fill, w, c in el.strokes:
            if fill is not None and len(pts) > 2:
                d.polygon(pts, fill=fill)
            d.line(pts, fill=c or wb.INK, width=w + 3, joint="curve")
        return el.bbox

    # right: character + object
    obj_kind = kind if kind not in ("person", "") else "notes"
    obox = draw_el(wb.doodle(obj_kind, wb.PALETTE["blue"]), 900, 650, 1.45, 3)
    if cast:
        draw_el(wb.person_strokes(wb.PALETTE.get(str(cast.get("color", "blue")), wb.PALETTE["blue"]), "shocked"),
                1150, 690, 1.9, 7)

    # left: words, highlight stripe on the key word
    ascii_text = all(ord(ch) < 128 for ch in str(text))
    words = (str(text).upper() if ascii_text else str(text)).split()[:4]
    units = {"करोड़", "करोड", "लाख", "हज़ार", "हजार", "साल", "दिन", "CRORE", "LAKH", "MILLION", "BILLION", "TRILLION",
             "YEARS", "YEAR", "SAAL", "DAYS", "MINUTES", "HOURS", "PERCENT"}
    number, words_wo_num = None, words
    for i, w in enumerate(words):
        if _re.search(r"\d", w):
            nxt = words[i + 1].strip(",.") if i + 1 < len(words) else ""
            joins = nxt in units or (nxt.isascii() and nxt.isalpha() and len(nxt) <= 3 and nxt not in {"KA", "KI", "KE", "IS", "OF", "THE", "AND"})
            take = [w] + ([words[i + 1]] if joins else [])
            if len(words) - len(take) >= 2:  # keep at least two words for the headline
                number = " ".join(take)
                words_wo_num = words[:i] + words[i + len(take):]
            break
    rows = [words_wo_num[:2], words_wo_num[2:4]] if len(words_wo_num) > 2 else [words_wo_num]
    rows = [r for r in rows if r]
    hl = str(highlight).strip().lower()
    size = 180 if len(rows) == 1 else 150
    while size > 90 and max(sum(hand.width(w, size) for w in r) + size * 0.25 * (len(r) - 1) for r in rows) > 640:
        size -= 6
    y = (H - size * 1.1 * len(rows)) / 2 + size * 0.55 + (55 if number else 0)
    stripe = wb.PALETTE.get("yellow", (255, 220, 90))
    end_x = 60
    for row in rows:
        x = 60
        for w in row:
            ww = hand.width(w, size)
            if w.strip("!?,.").lower() == hl:
                d.polygon(wb.wobble([(x - 14, y - size * 0.42), (x + ww + 14, y - size * 0.5),
                                     (x + ww + 18, y + size * 0.42), (x - 10, y + size * 0.48)], 11, 3.0), fill=stripe)
                hand.draw(d, x + ww / 2, y, w, size, (25, 25, 30), stroke=0)
            else:
                hand.draw(d, x + ww / 2, y, w, size, wb.INK, stroke=5)
            x += ww + size * 0.25
        end_x = max(end_x, x)
        y += size * 1.1
    if number:  # red sticker, top left, slightly tilted
        sz = 120
        tw = hand.width(number, sz)
        sticker = Image.new("RGBA", (int(tw + 90), sz + 70), (0, 0, 0, 0))
        sd = ImageDraw.Draw(sticker)
        sd.rounded_rectangle([0, 0, sticker.width - 1, sticker.height - 1], radius=28, fill=wb.PALETTE["red"] + (255,))
        hand.draw(sd, sticker.width / 2, sticker.height / 2, number, sz, (255, 255, 255))
        sticker = sticker.rotate(4, expand=True, resample=Image.BICUBIC)
        img.paste(sticker, (50, 30), sticker)
    # marker arrow from the words to the object
    ax1, ay1 = obox[0] - 15, (obox[1] + obox[3]) / 2
    ax0, ay0 = min(end_x - size * 0.6, ax1 - 120), y - size * 0.35
    if ax1 - ax0 > 80:
        mx, my = (ax0 + ax1) / 2, max(ay0, ay1) + 50
        d.line(wb.wobble([(ax0, ay0), (mx, my), (ax1, ay1)], 5, 2.0), fill=wb.PALETTE["orange"], width=14, joint="curve")
        import math as _m
        ang = _m.atan2(ay1 - my, ax1 - mx)
        tip = [(ax1, ay1), (ax1 - 42 * _m.cos(ang - 0.45), ay1 - 42 * _m.sin(ang - 0.45)),
               (ax1 - 42 * _m.cos(ang + 0.45), ay1 - 42 * _m.sin(ang + 0.45))]
        d.polygon(tip, fill=wb.PALETTE["orange"])
    out = wd / "thumbnail.jpg"
    img.save(out, quality=92)
    return out


BOLD_STYLE = {  # per board theme: dark background (top, bottom), banner colour, glow colour
    "paper": ((92, 14, 18), (18, 4, 6), (214, 34, 40), (255, 170, 90)),       # Dhande: deep red
    "blueprint": ((14, 40, 92), (3, 9, 26), (240, 110, 20), (90, 170, 255)),  # Launch Ledger: navy + orange
    "ledger": ((10, 70, 40), (2, 16, 10), (205, 30, 45), (120, 240, 150)),     # Receipt Math: money green
    "kraft": ((96, 52, 18), (20, 10, 4), (215, 40, 30), (255, 190, 90)),       # Money Behind Brands: brown
}


def _bold_font(fonts_dir, text: str, size: int):
    from PIL import ImageFont
    name = "Poppins-ExtraBold.ttf"
    if any("ऀ" <= ch <= "ॿ" for ch in text):
        name = "NotoSansDevanagari-Bold.ttf"
    return ImageFont.truetype(str(Path(fonts_dir) / name), size)


def _draw_bold_words(cfg, img, d, text: str, highlight: str, banner, maxw: int = 570) -> None:
    """2-4 heavy words on the left (last row on a red banner, key word in yellow), number on a yellow sticker."""
    import re as _re
    from PIL import Image, ImageDraw
    # words: number to a sticker, the rest in 1-2 heavy rows
    ascii_text = all(ord(ch) < 128 for ch in str(text))
    words = (str(text).upper() if ascii_text else str(text)).split()[:6]
    number, rest = None, words
    for i, w in enumerate(words):
        if _re.search(r"\d", w):
            nxt = words[i + 1] if i + 1 < len(words) else ""
            unit = nxt.strip(",.").upper() in {"करोड़", "करोड", "लाख", "CRORE", "LAKH", "MILLION", "BILLION", "YEARS", "%"}
            take = [w] + ([nxt] if unit else [])
            if len(words) - len(take) >= 1:
                number, rest = " ".join(take), words[:i] + words[i + len(take):]
            break
    rest = rest[:4]
    rows = [rest[:2], rest[2:]] if len(rest) > 2 else ([rest[:1], rest[1:]] if len(rest) == 2 else [rest])
    rows = [r for r in rows if r]
    size = 150
    while size > 60 and max(d.textlength(" ".join(r), font=_bold_font(cfg.fonts_dir, " ".join(r), size)) for r in rows) > maxw:
        size -= 6
    hl = str(highlight).strip().lower()
    y = 250 if number else 170
    if len(rows) == 1:
        y += 60
    for n, row in enumerate(rows):
        line = " ".join(row)
        f = _bold_font(cfg.fonts_dir, line, size)
        bb = d.textbbox((0, 0), line, font=f, stroke_width=8)
        h = bb[3] - bb[1]
        if n == len(rows) - 1 and len(rows) > 1:  # last row on the red banner
            d.rectangle([40, y - 18, 40 + (bb[2] - bb[0]) + 50, y + h + 22], fill=banner)
            d.text((65 - bb[0], y - bb[1]), line, font=f, fill=(255, 255, 255), stroke_width=4, stroke_fill=(30, 0, 0))
        else:
            x = 60
            for w in row:
                fw = _bold_font(cfg.fonts_dir, w, size)
                col = (255, 214, 0) if w.strip("!?,.").lower() == hl else (255, 255, 255)
                d.text((x, y - bb[1]), w, font=fw, fill=col, stroke_width=8, stroke_fill=(0, 0, 0))
                x += d.textlength(w + " ", font=fw)
        y += h + 48
    if number:  # yellow sticker, top left, tilted
        f = _bold_font(cfg.fonts_dir, number, 120)
        bb = d.textbbox((0, 0), number, font=f)
        st = Image.new("RGBA", (bb[2] - bb[0] + 80, bb[3] - bb[1] + 60), (0, 0, 0, 0))
        sd = ImageDraw.Draw(st)
        sd.rounded_rectangle([0, 0, st.width - 1, st.height - 1], radius=26, fill=(255, 214, 0, 255),
                             outline=(0, 0, 0, 255), width=8)
        sd.text((40 - bb[0], 30 - bb[1]), number, font=f, fill=(10, 10, 10))
        st = st.rotate(-4, expand=True, resample=Image.BICUBIC)
        img.paste(st, (48, 36), st)


def _script_icon(script: dict) -> str:
    """The most telling icon of the video: the first icon used in its beats."""
    for sc in script.get("scenes", []):
        for b in sc.get("beats") or []:
            if b.get("type") == "icons":
                for it in b.get("items") or []:
                    if isinstance(it, dict) and it.get("icon"):
                        return str(it["icon"])
            if b.get("type") == "versus" and isinstance(b.get("right"), dict) and b["right"].get("icon"):
                return str(b["right"]["icon"])
    return "coin"


def make_motion_thumbnail(cfg, wd, text: str, highlight: str, script: dict, scene_id=None):
    """Same look as the motion videos: the channel's dark background with soft lights, one big icon in a glowing
    ring on the right, heavy words + red banner + yellow number sticker on the left."""
    from PIL import Image, ImageDraw, ImageFilter
    from .. import motion
    theme = str(cfg.get("look.theme", "paper"))
    th = motion.THEMES.get(theme, motion.THEMES["paper"])
    W, H = 1280, 720
    bg = motion.make_background(th, W, H, seed=len(str(text))).convert("RGBA")
    img = bg.crop((0, 0, W, H)).copy()
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([760, 130, 1240, 610], fill=th[2] + (120,))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(70)))
    d = ImageDraw.Draw(img)
    cx, cy, r = 1000, 370, 200
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 255, 255, 255))
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=th[2] + (255,), width=16)
    icon = motion.icon_img(_script_icon(script), 250, motion.INK)
    if icon is not None:
        img.alpha_composite(icon, (cx - icon.width // 2, cy - icon.height // 2))
    rgb = img.convert("RGB")
    _draw_bold_words(cfg, rgb, ImageDraw.Draw(rgb), text, highlight, th[3], maxw=640)
    out = wd / "thumbnail.jpg"
    rgb.save(out, quality=92)
    return out


def make_bold_thumbnail(cfg, wd, text: str, highlight: str, script: dict, scene_id=None):
    """Thumbnail in the style that wins in our niches (YouTube data, 9 Dec 2026): dark high-contrast
    background, one big emotional face, 2-4 heavy words (second line on a red banner), the number on a yellow
    sticker, the story's object glowing behind. Colours differ per channel (look.theme)."""
    import re as _re
    from PIL import Image, ImageDraw, ImageFilter
    from .. import whiteboard as wb

    W, H = 1280, 720
    theme = str(cfg.get("look.theme", "paper"))
    top, bottom, banner, glow = BOLD_STYLE.get(theme, BOLD_STYLE["paper"])
    img = Image.new("RGB", (W, H))
    px = img.load()
    for yy in range(H):  # vertical gradient + darker edges
        t = yy / (H - 1)
        row = tuple(int(top[i] * (1 - t) + bottom[i] * t) for i in range(3))
        for xx in range(W):
            px[xx, yy] = row
    vign = Image.new("L", (W, H), 0)
    ImageDraw.Draw(vign).ellipse([-200, -250, W + 200, H + 250], fill=255)
    vign = vign.filter(ImageFilter.GaussianBlur(120))
    img = Image.composite(img, Image.new("RGB", (W, H), (0, 0, 0)), vign)

    # glow behind the object + face (right side)
    gl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(gl).ellipse([700, 90, 1300, 690], fill=glow + (150,))
    gl = gl.filter(ImageFilter.GaussianBlur(90))
    img.paste(gl, (0, 0), gl)
    d = ImageDraw.Draw(img)

    tidea = script.get("thumbnail_idea") or {}
    kind = str(tidea.get("doodle") or "notes")
    obj_kind = kind if kind not in ("person", "") else "notes"
    el = wb.El({"type": "object"}, 3)
    el.place(wb.doodle(obj_kind, wb.PALETTE.get("blue", (70, 130, 200))), 835, 610, 1.4)
    for pts, fill, w, c in el.strokes:  # white halo first, so the object stands out on the dark board
        d.line(pts, fill=(255, 255, 255), width=w + 16, joint="curve")
    for pts, fill, w, c in el.strokes:
        if fill is not None and len(pts) > 2:
            d.polygon(pts, fill=fill)
        d.line(pts, fill=(20, 20, 24), width=w + 5, joint="curve")

    # big shocked face (bottom right), our own cartoon
    cast = (script.get("cast") or [{}])[0]
    shirt = wb.PALETTE.get(str(cast.get("color", "blue")), (60, 120, 210))
    cx, cy, r = 1105, 410, 150
    d.rounded_rectangle([cx - 210, cy + r - 30, cx + 210, H + 60], radius=90, fill=shirt, outline=(15, 15, 18), width=9)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(242, 196, 150), outline=(15, 15, 18), width=9)
    for ex in (cx - 62, cx + 62):  # eyes wide open
        d.ellipse([ex - 40, cy - 75, ex + 40, cy + 15], fill=(255, 255, 255), outline=(15, 15, 18), width=6)
        d.ellipse([ex - 13, cy - 38, ex + 13, cy - 12], fill=(15, 15, 18))
        d.line([(ex - 42, cy - 112), (ex, cy - 128), (ex + 42, cy - 112)], fill=(15, 15, 18), width=10, joint="curve")
    d.ellipse([cx - 42, cy + 45, cx + 42, cy + 135], fill=(60, 10, 14), outline=(15, 15, 18), width=6)  # open mouth
    d.ellipse([cx - 22, cy + 95, cx + 22, cy + 128], fill=(220, 80, 90))
    d.polygon([(cx + r - 18, cy - 70), (cx + r + 8, cy - 22), (cx + r - 6, cy + 4), (cx + r - 34, cy - 18)],
              fill=(120, 200, 255), outline=(15, 15, 18))  # sweat drop

    _draw_bold_words(cfg, img, d, text, highlight, banner)
    out = wd / "thumbnail.jpg"
    img.save(out, quality=92)
    return out


DISCLOSURE_EN = "For education only, not financial advice."

TITLE_RULES_EN = """TITLE RULES:
- A title must make the viewer think "wait, really?": a surprising specific number, a contrast or a hidden truth,
  40-65 characters, plain American English.
- Good patterns: contrast ("A $40 Rocket Part Costs NASA $4,000"), hidden winner ("The Real Winner of Every
  Satellite Launch Isn't SpaceX"), personal stake ("Your Phone Uses 31 Satellites Every Day").
- Patterns that won 0.4M-5M views on SMALL channels in our 13 Dec research - prefer them:
  "How Luxury Hotels Make Money From Empty Rooms", "Why Buffets Don't Care How Much You Eat",
  "The Real Reason SpaceX Makes Billions (It's Not Rockets)", "China's $40 Speakers Just Destroyed JBL's $68
  Billion Empire", "Is Becoming an Airline Pilot Worth It? (The Honest Math)".
- ONE clear idea a stranger understands in 2 seconds; at most one number; no lists of numbers, no "+", no
  colon-separated fragments (13 Dec bad example: "Tesla Charging Is 4¢ a Mile. Depreciation + Insurance: $41,600").
- No generic labels ("Explained", "The Truth About", "Everything You Need to Know"), no ALL CAPS sentences, no
  emoji, no false promises. Every number in the title must appear in the video.
- Write 5 candidates, then pick the best. Thumbnail text: 2-4 words that ADD to the title, not repeat it;
  if the story has one shocking number, put it in (e.g. "$1,200 HIDDEN FEE") - it is drawn on a big yellow sticker.
  thumbnail_highlight = the one emotional word (it is drawn in yellow).
"""


SMALL_WORDS = {"a", "an", "the", "and", "but", "or", "of", "in", "on", "at", "to", "for", "by", "vs"}


def title_case(t: str) -> str:
    words = str(t).strip().split()
    out = []
    for i, w in enumerate(words):
        if w[:1].isalpha() and (i == 0 or w.lower() not in SMALL_WORDS):
            w = w[0].upper() + w[1:]
        out.append(w)
    return " ".join(out)


def queued_title(wd) -> str:
    """Title for a topic picked by name in channel.topic_queue (topic.json score "queued"), else ''."""
    t = read_json(Path(wd) / "topic.json", {}) or {}
    ch = t.get("chosen") or {}
    if str(ch.get("score")) == "queued" and str(ch.get("topic", "")).strip():
        return title_case(ch["topic"])[:100]
    return ""


def seo_prompt_en(cfg, script: dict, chapters: list, learnings: dict) -> str:
    style = cfg.get("channel.title_style", "")
    return TITLE_RULES_EN + (f"CHANNEL TITLE STYLE: {style}\n" if style else "") + f"""You are the SEO agent for the English YouTube channel "{cfg.get('channel.name')}" ({cfg.get('channel.niche')}).
Audience: {cfg.get('channel.audience')}
Video summary: {script.get('summary')}
Working title: {script.get('working_title')}
Chapters: {json.dumps([c[1] for c in chapters])}
Thumbnail idea: {json.dumps(script.get('thumbnail_idea', {}))}
Learnings from our analytics: {json.dumps(learnings.get('title_patterns', []) if learnings else [], ensure_ascii=False)}
Winning patterns in this niche (real data): {json.dumps(cfg.get('channel.winning_angles', []) or [], ensure_ascii=False)}

TODAY'S DATE: {date.today().isoformat()}
Write metadata that is accurate (no clickbait that the video does not deliver; misleading metadata violates
YouTube policy). Title and thumbnail text must be TRUE TODAY: never put an old record or price in them as if it
were current; for fast-changing numbers prefer wording without the number, or include the month/year. Include the
main search phrase people would type. Description intro: 2-3 plain sentences, first one contains the main keyword.

Reply ONLY JSON: {{"titles": ["t1","t2","t3","t4","t5"], "best": 0, "description_intro": "...",
"tags": ["10-18 search phrases"], "hashtags": ["#a","#b","#c"],
"pinned_comment": "a genuine question to viewers", "thumbnail_text": "2-4 WORDS",
"thumbnail_photo": "2-5 word English stock-photo search for ONE real, concrete scene that shows the story (e.g. buffet restaurant food, rocket launch pad, car dealership lot, luxury hotel lobby); no brand names, no people", "thumbnail_face": "surprised|shocked|thinking|curious|happy|none (expression of the person next to the words)",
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
Winning patterns in this niche (real data): {json.dumps(cfg.get('channel.winning_angles', []) or [], ensure_ascii=False)}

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
"thumbnail_photo": "2-5 word English stock-photo search for ONE real, concrete scene that shows the story (e.g. buffet restaurant food, rocket launch pad, car dealership lot, luxury hotel lobby); no brand names, no people", "thumbnail_face": "surprised|shocked|thinking|curious|happy|none (expression of the person next to the words)",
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
    queued = queued_title(wd)
    if queued:  # 14 Dec: Prasad picked these topics by name - the video goes out under exactly that title
        titles = [queued] + [t for t in titles if t != queued]
        best = queued
    tags = list(dict.fromkeys([*meta.get("tags", []), *cfg.get("publishing.default_tags", [])]))
    while len(",".join(tags)) > 480:
        tags.pop()
    extra = cfg.get("publishing.description_footer", "") or ""
    desc = build_description(meta.get("description_intro", ""), chapters, script.get("sources", []),
                             visuals.get("credits", []), meta.get("hashtags", []), extra,
                             DISCLOSURE_EN if is_en(cfg) else DISCLOSURE)
    tidea = script.get("thumbnail_idea", {}) or {}
    # 22 Dec: the SEO step shortened "POPCORN EARNS AS MUCH AS THE MOVIE" to "POPCORN EARNS AS MUCH" (no meaning).
    # The script's checked thumbnail lines are the idea, so they win over the SEO text.
    tlines = [str(x.get("text", "")).strip() for x in (tidea.get("lines") or []) if isinstance(x, dict)]
    ttext = " ".join(x for x in tlines if x) or meta.get("thumbnail_text") or tidea.get("text") or best
    thl = meta.get("thumbnail_highlight") or tidea.get("highlight", "")
    thumb, photo_credits = None, None
    style = str(cfg.get("look.thumbnail", "photo"))
    if str(cfg.get("production.visual", "board")) == "cinema":
        from ..thumb_cinema import make_cinema_thumbnail
        try:
            thumb = make_cinema_thumbnail(cfg, wd, ttext, thl, script, tidea.get("visual_scene_id"))
        except Exception as e:  # never lose a video over its thumbnail: the older makers below take over
            log.warning("cinema thumbnail failed: %s", e)
    if thumb is None and str(cfg.get("production.style", "v1")) == "v3" and style == "photo":
        from ..thumb_photo import make_photo_thumbnail
        used = set(db.kv_get("thumb_photos_used", []) or [])
        res = make_photo_thumbnail(cfg, wd, ttext, thl, script, str(meta.get("thumbnail_photo") or ""),
                                   str(meta.get("thumbnail_face") or "surprised"), used, seed=vid)
        if res:
            thumb, photo_credits = res
            db.kv_set("thumb_photos_used", sorted(used)[-500:])
            bgc = (photo_credits or {}).get("background") or {}
            if str(bgc.get("license", "")).startswith("CC BY"):  # CC BY needs a credit line
                desc += (f"\n\nThumbnail photo: \"{bgc.get('title') or 'photo'}\" by {bgc.get('author') or 'unknown'}, "
                         f"{bgc['license']} ({bgc.get('url')}), cropped and edited.").replace("<", "").replace(">", "")
    if thumb is None:
        if str(cfg.get("production.style", "v1")) == "v3":
            if str(cfg.get("production.visual", "board")) in ("motion", "cinema"):
                maker = make_motion_thumbnail
            else:
                maker = make_bold_thumbnail if style in ("photo", "bold") else make_wb_thumbnail
        else:
            maker = make_thumbnail
        thumb = maker(cfg, wd, ttext, thl, script, tidea.get("visual_scene_id"))
    data = {"title": best, "title_options": titles, "description": desc, "tags": tags,
            "pinned_comment": meta.get("pinned_comment", ""), "thumbnail": thumb.name,
            "short_titles": meta.get("short_titles", []), "hashtags": meta.get("hashtags", []),
            "thumbnail_photos": photo_credits}
    write_json(out, data)
    db.update_video(vid, title=best)
    return data
