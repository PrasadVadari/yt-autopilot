"""Thumbnail for the cinema engine, in the style that works for the top faceless finance channels (Grey Finances,
13 Dec reference): the story's most striking illustration as background, the channel's narrator character
(cut-out, arms crossed) on the right, and 2-5 huge white words with a thick black outline across the top, one
word in yellow. Same art style as the video, so the click is honest."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from . import aiart, motion

ROOT = Path(__file__).resolve().parent.parent
YELLOW = (255, 214, 10)
W, H = 1280, 720


def _background(cfg, wd: Path, script: dict) -> Path | None:
    tidea = script.get("thumbnail_idea") or {}
    scene = str(tidea.get("scene") or "").strip()
    out = Path(wd) / "art" / "thumb_bg.jpg"
    if out.exists():
        return out
    if scene and aiart.enabled():
        try:
            return aiart.generate(f"{scene}, eye-catching, high contrast, clear subject on the left half", out,
                                  w=1280, h=720, seed=4242, budget=aiart.Budget(Path(wd) / "aiart_budget.json",
                                                                                 limit=aiart.SAFETY))
        except aiart.ArtUnavailable:
            pass
    # otherwise the best picture of the video: from the thumbnail's scene, a shot without the narrator first
    aiart.make_shots(cfg, script, wd, attach_only=True)  # script.json on disk does not carry the picture paths
    want = tidea.get("visual_scene_id")
    scenes = script.get("scenes") or []
    order = [s for s in scenes if s.get("id") == want] + scenes
    for need_no_char in (True, False):
        for sc in order:
            for b in sc.get("beats") or []:
                img = b.get("img")
                if img and Path(img).exists() and (not need_no_char or not b.get("char")):
                    return Path(img)
    return None


def _words_block(fonts_dir: str, text: str, highlight: str, max_w: int, max_h: int) -> Image.Image:
    words = str(text).split()  # 22 Dec: never drop words silently (the inspector limits them to 6)
    hl = {w.lower().strip(".,!?:") for w in str(highlight).split()}
    size = 150
    while size > 50:
        lines = motion.wrap(fonts_dir, words, size, max_w)
        if len(lines) <= 3:
            lh = int(size * 1.12)
            if lh * len(lines) <= max_h:
                break
        size -= 6
    lines = motion.wrap(fonts_dir, words, size, max_w)
    stroke = max(5, size // 14)
    rows = []
    for ln in lines:
        parts = [motion.text_img(fonts_dir, w.upper() if not motion.has_deva(w) else w, size,
                                 YELLOW if w.lower().strip(".,!?:") in hl else motion.WHITE, "x", stroke)
                 for w in ln]
        gap = size // 4
        rw = sum(p.width for p in parts) + gap * (len(parts) - 1)
        row = Image.new("RGBA", (rw, max(p.height for p in parts)), (0, 0, 0, 0))
        x = 0
        for p in parts:
            row.alpha_composite(p, (x, row.height - p.height))
            x += p.width + gap
        rows.append(row)
    bh = sum(r.height for r in rows) + 6 * (len(rows) - 1)
    block = Image.new("RGBA", (max(r.width for r in rows), bh), (0, 0, 0, 0))
    y = 0
    for r in rows:
        block.alpha_composite(r, ((block.width - r.width) // 2, y))
        y += r.height + 6
    return block


def make_cinema_thumbnail(cfg, wd, text: str, highlight: str, script: dict, scene_id=None) -> Path | None:
    v2 = make_thumbnail_v2(cfg, wd, script)
    if v2 is not None:
        return v2
    bgp = _background(cfg, Path(wd), script)
    if bgp is None:
        return None
    bg = Image.open(bgp).convert("RGB")
    s = max(W / bg.width, H / bg.height)
    bg = bg.resize((round(bg.width * s), round(bg.height * s)), Image.LANCZOS)
    x, y = (bg.width - W) // 2, (bg.height - H) // 2
    bg = bg.crop((x, y, x + W, y + H))
    bg = ImageEnhance.Contrast(ImageEnhance.Color(bg).enhance(1.25)).enhance(1.1)
    img = bg.convert("RGBA")
    # dark band behind the words so they read on any picture
    shade = Image.new("L", (W, H), 0)
    ImageDraw.Draw(shade).rectangle([0, 0, W, int(H * 0.36)], fill=150)
    shade = shade.filter(ImageFilter.GaussianBlur(40))
    img.alpha_composite(Image.merge("RGBA", (*[Image.new("L", (W, H), 0)] * 3, shade)))
    cut = ROOT / "assets" / "characters" / f"{cfg.channel_id}_cut.png"
    right = W
    if cut.exists():
        ch = Image.open(cut).convert("RGBA")
        ch = ch.crop((0, 0, ch.width, int(ch.height * 0.62)))          # head to hips, like the reference
        sc = (H * 0.80) / ch.height
        ch = ch.resize((round(ch.width * sc), round(ch.height * sc)), Image.LANCZOS)
        # soft white rim so the character pops off busy backgrounds
        a = ch.split()[3].filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(2))
        rim = Image.merge("RGBA", (*[Image.new("L", ch.size, 255)] * 3, a))
        cx = W - ch.width - 30
        img.alpha_composite(rim, (cx, H - ch.height))
        img.alpha_composite(ch, (cx, H - ch.height))
        right = cx + ch.width // 5
    block = _words_block(cfg.fonts_dir, text, highlight, int(W * 0.94), int(H * 0.40))
    if right < W and block.width > right - 30:
        block = _words_block(cfg.fonts_dir, text, highlight, right - 40, int(H * 0.44))
    img.alpha_composite(block, (max(16, (min(right, W) - block.width) // 2), 18))
    out = Path(wd) / "thumbnail.jpg"
    img.convert("RGB").save(out, quality=92)
    return out


# ---------------------------------------------------------------------------------------------------------------
# v2 (13 Dec, from Prasad's reference thumbnails: "₹180 में UNLIMITED चिकन थाली", "Builder Kitna Kamata Hoga?",
# "₹800 की जैकेट का असली खेल", "DHABA SE LAKHON!", "blinkit FOOLING EVERYONE"): the host acts INSIDE the scene
# (eating, thinking, shocked), money props, 2-3 text lines in DIFFERENT styles (plain white with black outline,
# white on a red box, black on a yellow box, a yellow brush stroke, a price-tag sticker), sometimes an arrow to the
# thing that matters. Script field: thumbnail_idea = {"lines": [{"text", "style"}], "scene", "arrow", "sticker"}.
STYLES = ("plain", "box_red", "box_yellow", "brush", "outline_yellow")
RED, YEL, BLACK = (226, 35, 26), (255, 214, 10), (14, 14, 16)


def _font(fonts_dir: str, size: int, text: str):
    from PIL import ImageFont
    if motion.has_deva(text):
        return motion.font(fonts_dir, size, True)
    p = Path(fonts_dir) / "Anton-Regular.ttf"
    return ImageFont.truetype(str(p), size) if p.exists() else motion.font(fonts_dir, size, False)


def _text(fonts_dir, text, size, fill, stroke=0, stroke_fill=BLACK):
    f = _font(fonts_dir, size, text)
    d = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    x0, y0, x1, y1 = d.textbbox((0, 0), text, font=f, stroke_width=stroke)
    im = Image.new("RGBA", (x1 - x0 + 12, y1 - y0 + 12), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((6 - x0, 6 - y0), text, font=f, fill=fill + (255,), stroke_width=stroke,
                            stroke_fill=stroke_fill + (255,))
    return im


def _styled_line(fonts_dir: str, text: str, style: str, size: int) -> Image.Image:
    text = text if motion.has_deva(text) else text.upper()
    st = max(4, size // 11)
    if style == "box_red" or style == "box_yellow":
        fg, bg = (motion.WHITE, RED) if style == "box_red" else (BLACK, YEL)
        t = _text(fonts_dir, text, size, fg)
        pad_x, pad_y = size // 4, size // 10
        box = Image.new("RGBA", (t.width + 2 * pad_x, t.height + 2 * pad_y), (0, 0, 0, 0))
        d = ImageDraw.Draw(box)
        d.rounded_rectangle([0, 0, box.width - 1, box.height - 1], radius=size // 8, fill=bg + (255,),
                            outline=motion.WHITE + (255,) if style == "box_red" else BLACK + (255,), width=max(3, size // 22))
        box.alpha_composite(t, (pad_x, pad_y))
        return box.rotate(-2, expand=True, resample=Image.BICUBIC)
    if style == "brush":
        t = _text(fonts_dir, text, size, BLACK)
        box = Image.new("RGBA", (t.width + size // 2, t.height + size // 5), (0, 0, 0, 0))
        d = ImageDraw.Draw(box)
        import random
        rnd = random.Random(len(text))
        pts = [(rnd.randint(0, size // 6), rnd.randint(0, size // 8))]
        n = 9
        for i in range(1, n):
            pts.append((box.width * i // n, rnd.randint(0, size // 8)))
        pts += [(box.width - rnd.randint(0, size // 6), rnd.randint(0, size // 8)),
                (box.width - rnd.randint(0, size // 6), box.height - rnd.randint(0, size // 8))]
        for i in range(n - 1, 0, -1):
            pts.append((box.width * i // n, box.height - rnd.randint(0, size // 8)))
        pts.append((rnd.randint(0, size // 6), box.height - rnd.randint(0, size // 8)))
        d.polygon(pts, fill=YEL + (255,))
        box.alpha_composite(t, ((box.width - t.width) // 2, (box.height - t.height) // 2))
        return box.rotate(-1.5, expand=True, resample=Image.BICUBIC)
    if style == "outline_yellow":
        return _text(fonts_dir, text, size, YEL, st)
    return _text(fonts_dir, text, size, motion.WHITE, st)                 # plain


def _sticker(fonts_dir: str, text: str, size: int) -> Image.Image:
    """Price-tag sticker (the ₹800 tag on the jacket): yellow tag, hole, black price, tilted."""
    t = _text(fonts_dir, text, size, BLACK)
    w, h = t.width + size, t.height + size // 3
    tag = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(tag)
    d.polygon([(h // 2, 0), (w, 0), (w, h), (h // 2, h), (0, h // 2)], fill=YEL + (255,), outline=BLACK + (255,))
    d.ellipse([h // 2 - size // 8, h // 2 - size // 8, h // 2 + size // 8, h // 2 + size // 8], fill=BLACK + (255,))
    tag.alpha_composite(t, (h // 2 + size // 4, (h - t.height) // 2))
    return tag.rotate(12, expand=True, resample=Image.BICUBIC)


def _arrow(img: Image.Image, start: tuple, end: tuple, width: int = 26):
    """Thick red arrow with a white outline, like the reference thumbnails."""
    import math as m
    d = ImageDraw.Draw(img)
    ang = m.atan2(end[1] - start[1], end[0] - start[0])
    head = width * 2.6
    base = (end[0] - head * m.cos(ang), end[1] - head * m.sin(ang))
    left = (base[0] + head * 0.75 * m.cos(ang + m.pi / 2), base[1] + head * 0.75 * m.sin(ang + m.pi / 2))
    right = (base[0] + head * 0.75 * m.cos(ang - m.pi / 2), base[1] + head * 0.75 * m.sin(ang - m.pi / 2))
    for col, extra in ((motion.WHITE, 8), (RED, 0)):
        d.line([start, base], fill=col + (255,), width=width + extra)
        d.polygon([end, left, right], fill=col + (255,))
        if extra:
            d.polygon([(end[0] + 6 * m.cos(ang), end[1] + 6 * m.sin(ang)), left, right], fill=col + (255,))


def thumb_host(cfg) -> bool:
    """23 Dec (growth plan): each channel its own thumbnail look. look.thumb_host: false = documentary look with no
    host: the story's era moment and its product, painted, with the year range or one big number as words."""
    return bool(cfg.get("look.thumb_host", True))


def thumb_scene_prompt(cfg, tidea: dict) -> str:
    scene = str(tidea.get("scene") or "").strip()
    if not thumb_host(cfg):
        return (f"{scene}. Thumbnail composition: the story's main object or its most dramatic period moment fills "
                "the RIGHT two thirds, large and close; NO narrator or host; the TOP LEFT area is simple and darker "
                "(space for words); painted semi-realistic documentary illustration with period detail, warm "
                "cinematic light, strong contrast")
    return (f"{scene}. Thumbnail composition: the host is in the RIGHT third of the picture, large, from the waist up, "
            "with a big clear facial expression; the story's main object is in the lower LEFT half; the TOP LEFT "
            "area is simple and darker (space for words); money props where they fit (stacks of cash, coins); "
            "vivid saturated colors, strong contrast, warm cinematic light")


def make_thumbnail_v2(cfg, wd, script: dict) -> Path | None:
    tidea = script.get("thumbnail_idea") or {}
    lines = [x for x in (tidea.get("lines") or []) if isinstance(x, dict) and str(x.get("text", "")).strip()][:3]
    if not lines:
        return None
    wd = Path(wd)
    bgp = wd / "art" / "thumb_v2.jpg"
    if not bgp.exists():
        if not (tidea.get("scene") and aiart.enabled()):
            return None
        desc = str(cfg.get("art.character_desc", "") or "")
        ref = ROOT / str(cfg.get("art.character_ref", f"assets/characters/{cfg.channel_id}.jpg"))
        prompt, refs = aiart.shot_prompt({"scene": thumb_scene_prompt(cfg, tidea), "char": thumb_host(cfg)}, desc,
                                         ref if ref.exists() else None, {})
        try:
            aiart.generate(prompt, bgp, w=1280, h=720, seed=777, refs=refs, style=aiart.channel_style(cfg),
                           budget=aiart.Budget(wd / "aiart_budget.json", limit=aiart.SAFETY))
        except aiart.ArtUnavailable:
            return None
    bg = Image.open(bgp).convert("RGB")
    s = max(W / bg.width, H / bg.height)
    bg = bg.resize((round(bg.width * s), round(bg.height * s)), Image.LANCZOS)
    x, y = (bg.width - W) // 2, (bg.height - H) // 2
    img = ImageEnhance.Contrast(ImageEnhance.Color(bg.crop((x, y, x + W, y + H))).enhance(1.2)).enhance(1.08)
    img = img.convert("RGBA")
    # soft dark corner behind the words
    shade = Image.new("L", (W, H), 0)
    ImageDraw.Draw(shade).rectangle([0, 0, int(W * 0.62), int(H * 0.55)], fill=140)
    shade = shade.filter(ImageFilter.GaussianBlur(60))
    img.alpha_composite(Image.merge("RGBA", (*[Image.new("L", (W, H), 0)] * 3, shade)))
    # words: biggest size at which every line fits the left 60 % and the block fits ~62 % of the height
    max_w, max_h = int(W * 0.60), int(H * 0.62)
    size = 150
    while size > 44:
        # the punch line (yellow outline) is drawn 30 % bigger, like "LAKHON!" / "$1,370?" in the references
        parts = [_styled_line(cfg.fonts_dir, str(ln["text"]).strip(), str(ln.get("style", "plain")),
                              int(size * (1.3 if ln.get("style") == "outline_yellow" else 1.0))) for ln in lines]
        if max(p.width for p in parts) <= max_w and sum(p.height for p in parts) + 10 * len(parts) <= max_h:
            break
        size -= 6
    yy = 22
    for p in parts:
        img.alpha_composite(p, (28, yy))
        yy += p.height + 6
    # 14 Dec (Prasad): no arrows, no extra price stickers - only the words and the picture
    sticker = str(tidea.get("sticker") or "").strip() if cfg.get("thumbnail.allow_sticker", False) else ""
    if sticker:
        st = _sticker(cfg.fonts_dir, sticker, 78)
        img.alpha_composite(st, (24, min(H - st.height - 16, max(yy + 10, int(H * 0.66)))))
    if tidea.get("arrow") and cfg.get("thumbnail.allow_arrow", False):
        _arrow(img, (int(W * 0.56), min(H - 120, yy + 30)), (int(W * 0.44), int(H * 0.88)))
    out = wd / "thumbnail.jpg"
    img.convert("RGB").save(out, quality=92)
    return out
