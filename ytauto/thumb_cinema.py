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
    words = str(text).split()[:6]
    hl = {w.lower().strip(".,!?:") for w in str(highlight).split()}
    size = 150
    while size > 50:
        lines = motion.wrap(fonts_dir, words, size, max_w)
        if len(lines) <= 2:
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
