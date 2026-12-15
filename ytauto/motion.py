"""Motion-infographic engine (v4): the look of top faceless finance/business channels.

Every narration sentence gets one or two "beats" (a full-screen visual): a giant counting number, animated bars or
a line chart, big icons with a money flow, a versus split, a punchy headline, a checklist or a stamp. A new beat
slides in every few seconds, on the word it belongs to. Dark branded background with slow moving light, heavy type,
one accent colour per channel. Works for 16:9 (long) and 9:16 (Shorts) because every layout is relative.

Script schema (per scene): "beats": [{"at": sentence index, "word": "spoken word", "type": ..., ...params}]
  headline: text, highlight            number: value, from?, prefix?, suffix?, label
  bars: items[{label,value}], prefix?, suffix?, title?      line: points[], labels[], prefix?, suffix?, label?
  icons: items[{icon,label}] (1-3), flow?                    versus: left{icon,label,value}, right{...}, title?
  list: title?, items[] (2-4)                                stamp: text, sub?
Icons are Tabler Icons (MIT), by name, e.g. "building-bank", "car", "rocket", "receipt", "users", "coin".
"""
from __future__ import annotations

import difflib
import json
import math
import random
import re
import subprocess
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FPS = 30
WHITE = (255, 255, 255)
INK = (12, 12, 16)

# per board theme of a channel: background top/bottom, accent, second accent, soft light colour
THEMES = {
    "paper": ((70, 14, 22), (14, 4, 8), (255, 196, 51), (235, 64, 52), (255, 140, 90)),        # Dhande
    "blueprint": ((14, 36, 86), (4, 9, 26), (255, 138, 31), (76, 201, 240), (90, 150, 255)),   # Launch Ledger
    "ledger": ((10, 62, 40), (2, 16, 10), (198, 244, 50), (239, 71, 111), (110, 230, 150)),     # Receipt Math
    "kraft": ((70, 38, 14), (18, 9, 4), (255, 176, 0), (230, 57, 70), (255, 190, 110)),         # Money Behind Brands
}

ROOT = Path(__file__).resolve().parent.parent
ICON_DIR = ROOT / "assets" / "icons" / "tabler"


# ----------------------------------------------------------------------------------------------- helpers
def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def ease_out(q):
    q = clamp(q)
    return 1 - (1 - q) ** 3


def ease_back(q):
    q = clamp(q)
    c1, c3 = 1.7, 2.7
    return 1 + c3 * (q - 1) ** 3 + c1 * (q - 1) ** 2


def has_deva(s: str) -> bool:
    return any("ऀ" <= ch <= "ॿ" for ch in str(s))


@lru_cache(maxsize=256)
def font(fonts_dir: str, size: int, deva: bool, weight: str = "x"):
    name = ("NotoSansDevanagari-Bold.ttf" if weight != "r" else "NotoSansDevanagari-Regular.ttf") if deva else \
        {"x": "Poppins-ExtraBold.ttf", "b": "Poppins-Bold.ttf", "r": "Poppins-Regular.ttf"}[weight]
    return ImageFont.truetype(str(Path(fonts_dir) / name), size)


@lru_cache(maxsize=2048)
def text_img(fonts_dir: str, text: str, size: int, color: tuple, weight: str = "x", stroke: int = 0,
             stroke_color: tuple = INK) -> Image.Image:
    f = font(fonts_dir, size, has_deva(text), weight)
    d = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    x0, y0, x1, y1 = d.textbbox((0, 0), text, font=f, stroke_width=stroke)
    img = Image.new("RGBA", (max(1, x1 - x0 + 8), max(1, y1 - y0 + 8)), (0, 0, 0, 0))
    ImageDraw.Draw(img).text((4 - x0, 4 - y0), text, font=f, fill=color + (255,), stroke_width=stroke,
                             stroke_fill=stroke_color + (255,))
    return img


def fit_size(fonts_dir: str, text: str, max_w: int, start: int, weight: str = "x", min_size: int = 28) -> int:
    size = start
    while size > min_size and text_img(fonts_dir, text, size, WHITE, weight).width > max_w:
        size -= 4
    return size


def wrap(fonts_dir: str, words: list[str], size: int, max_w: int, weight: str = "x") -> list[list[str]]:
    lines, cur = [], []
    for w in words:
        test = " ".join(cur + [w])
        if cur and text_img(fonts_dir, test, size, WHITE, weight).width > max_w:
            lines.append(cur)
            cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append(cur)
    return lines


@lru_cache(maxsize=1)
def icon_names() -> tuple:
    d = ICON_DIR / "outline"
    return tuple(sorted(p.stem for p in d.glob("*.svg"))) if d.exists() else ()


def icon_name(name: str) -> str | None:
    names = icon_names()
    if not names:
        return None
    n = re.sub(r"[^a-z0-9-]", "", str(name).lower().replace(" ", "-").replace("_", "-"))
    if n in names:
        return n
    for cand in (n.rstrip("s"), n + "s", n.split("-")[0]):
        if cand in names:
            return cand
    best = difflib.get_close_matches(n, names, n=1, cutoff=0.6)
    return best[0] if best else None


@lru_cache(maxsize=512)
def icon_img(name: str, size: int, color: tuple) -> Image.Image | None:
    n = icon_name(name)
    if not n:
        return None
    try:
        import cairosvg
    except Exception:
        return None
    svg = (ICON_DIR / "outline" / f"{n}.svg").read_text(encoding="utf-8")
    hexc = "#%02x%02x%02x" % color
    svg = svg.replace("currentColor", hexc).replace('stroke-width="2"', 'stroke-width="1.6"')
    png = cairosvg.svg2png(bytestring=svg.encode("utf-8"), output_width=size, output_height=size)
    from io import BytesIO
    return Image.open(BytesIO(png)).convert("RGBA")


def paste(canvas: Image.Image, img: Image.Image, cx: float, cy: float, scale: float = 1.0, alpha: float = 1.0):
    """Pastes img centred on (cx, cy)."""
    if img is None or alpha <= 0.01 or scale <= 0.01:
        return
    if abs(scale - 1) > 0.01:
        img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.BILINEAR)
    if alpha < 0.99:
        a = img.split()[3].point(lambda v: int(v * alpha))
        img = img.copy()
        img.putalpha(a)
    canvas.alpha_composite(img, (int(cx - img.width / 2), int(cy - img.height / 2)))


def rounded(draw, box, r, fill):
    draw.rounded_rectangle([int(v) for v in box], radius=int(r), fill=fill)


def fmt_num(v: float, prefix: str = "", suffix: str = "") -> str:
    if v < 0:
        return "-" + fmt_num(-v, prefix, suffix)
    if abs(v) >= 100 or float(v).is_integer():
        s = f"{int(round(v)):,}"
    elif abs(v) >= 10:
        # 16 Dec: the voice says "twenty-two point three six" -> the card must say 22.36, not 22.4
        s = f"{v:,.2f}".rstrip("0").rstrip(".")
    else:
        s = f"{v:,.2f}".rstrip("0").rstrip(".")
    return f"{prefix}{s}{suffix}"


def num(x, default=0.0) -> float:
    try:
        return float(str(x).replace(",", "").replace("₹", "").replace("$", "").replace("%", "").strip())
    except (TypeError, ValueError):
        return default


# ----------------------------------------------------------------------------------------------- background
def make_background(theme, w: int, h: int, seed: int) -> Image.Image:
    """Gradient + soft lights + faint grid, 8% larger than the frame so it can drift."""
    top, bottom, accent, accent2, light = theme
    W2, H2 = int(w * 1.08), int(h * 1.08)
    small = Image.new("RGB", (W2 // 4, H2 // 4))
    px = small.load()
    for y in range(small.height):
        t = y / max(1, small.height - 1)
        c = tuple(int(top[i] * (1 - t) + bottom[i] * t) for i in range(3))
        for x in range(small.width):
            px[x, y] = c
    glow = Image.new("RGBA", small.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    rng = random.Random(seed)
    for _ in range(5):
        r = rng.uniform(0.15, 0.32) * small.width
        cx, cy = rng.uniform(0, small.width), rng.uniform(0, small.height)
        col = light if rng.random() < 0.6 else accent2
        gd.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col + (60,))
    glow = glow.filter(ImageFilter.GaussianBlur(small.width / 10))
    small = Image.alpha_composite(small.convert("RGBA"), glow)
    bg = small.resize((W2, H2), Image.BICUBIC)
    d = ImageDraw.Draw(bg)
    step = int(min(w, h) / 9)
    for x in range(0, W2, step):
        d.line([(x, 0), (x, H2)], fill=(255, 255, 255, 6), width=1)
    for y in range(0, H2, step):
        d.line([(0, y), (W2, y)], fill=(255, 255, 255, 6), width=1)
    vign = Image.new("L", (W2 // 4, H2 // 4), 0)
    ImageDraw.Draw(vign).ellipse([-W2 // 16, -H2 // 16, W2 // 4 + W2 // 16, H2 // 4 + H2 // 16], fill=255)
    vign = vign.filter(ImageFilter.GaussianBlur(W2 / 40)).resize((W2, H2), Image.BICUBIC)
    dark = Image.new("RGBA", (W2, H2), (0, 0, 0, 255))
    return Image.composite(bg, dark, vign)


# ----------------------------------------------------------------------------------------------- beats
class Beat:
    def __init__(self, ev: dict, t0: float, sc: "MotionScene"):
        self.ev, self.t0, self.sc = ev, t0, sc
        self.type = str(ev.get("type", "headline")).lower()
        self.t1 = sc.duration

    def sfx(self) -> list[dict]:
        kind = {"number": "ding", "stamp": "buzz", "icons": "pop", "versus": "pop", "list": "tick",
                "bars": "swish", "line": "swish"}.get(self.type, "tick")
        out = [{"t": round(self.t0, 3), "kind": "swish"}]
        if self.type == "number":
            out.append({"t": round(self.t0 + 1.15, 3), "kind": "ding"})
        elif self.type in ("icons", "list"):
            n = len(self.ev.get("items") or [])
            out += [{"t": round(self.t0 + 0.25 + i * 0.35, 3), "kind": kind} for i in range(min(n, 4))]
        elif kind != "tick":
            out.append({"t": round(self.t0 + 0.2, 3), "kind": kind})
        return out

    # every draw_* gets the local time (seconds since the beat started) and draws on canvas (RGBA)
    def draw(self, canvas: Image.Image, lt: float):
        fn = getattr(self, "draw_" + self.type, None) or self.draw_headline
        try:
            fn(canvas, lt)
        except Exception:  # a broken beat must never break a video: show its words instead
            self.draw_headline(canvas, lt, fallback=True)

    # ---- layout helpers
    @property
    def W(self):
        return self.sc.w

    @property
    def H(self):
        return self.sc.h

    @property
    def vertical(self):
        return self.sc.h > self.sc.w

    def title(self, canvas, lt, text, y=None):
        if not text:
            return
        fd = self.sc.fonts_dir
        size = fit_size(fd, str(text), int(self.W * 0.86), int(self.H * (0.05 if not self.vertical else 0.035)), "b")
        img = text_img(fd, str(text), size, (235, 235, 240), "b")
        q = ease_out(lt / 0.35)
        paste(canvas, img, self.W / 2, (y or self.H * 0.14) - 20 * (1 - q), alpha=q)

    # ---- beat types
    def draw_headline(self, canvas, lt, fallback=False):
        fd, acc = self.sc.fonts_dir, self.sc.theme[2]
        text = str(self.ev.get("text") or self.ev.get("label") or self.ev.get("title") or "")
        if fallback and not text:
            text = " ".join(str(v) for v in self.ev.values() if isinstance(v, str))[:80]
        words = text.split()[:14]
        if not words:
            return
        hl = {w.strip(".,!?:;").lower() for w in str(self.ev.get("highlight", "")).split()}
        maxw = int(self.W * (0.84 if not self.vertical else 0.86))
        size = int(self.H * (0.11 if not self.vertical else 0.06))
        while size > 40:
            lines = wrap(fd, words, size, maxw)
            if len(lines) <= 3:
                break
            size -= 6
        lines = wrap(fd, words, size, maxw)
        lh = int(size * 1.25)
        y = self.H / 2 - lh * (len(lines) - 1) / 2
        k = 0
        d = ImageDraw.Draw(canvas)
        for line in lines:
            imgs = [text_img(fd, w, size, WHITE) for w in line]
            space = int(size * 0.28)
            total = sum(i.width for i in imgs) + space * (len(imgs) - 1)
            x = self.W / 2 - total / 2
            for w, img in zip(line, imgs):
                q = ease_back((lt - k * 0.09) / 0.3)
                if q > 0.01:
                    if w.strip(".,!?:;").lower() in hl:
                        pad = size * 0.12
                        nxt_hl = line.index(w) + 1 < len(line) and line[line.index(w) + 1].strip(".,!?:;").lower() in hl
                        rounded(d, (x - pad, y - img.height / 2 - pad * 0.4, x + img.width + (space + 2 if nxt_hl else pad),
                                    y + img.height / 2 + pad * 0.4), pad, acc + (int(255 * clamp(q)),))
                        img = text_img(fd, w, size, INK)
                    paste(canvas, img, x + img.width / 2, y + (1 - clamp(q)) * 30, scale=0.85 + 0.15 * q,
                          alpha=clamp(q))
                x += img.width + space
                k += 1
            y += lh

    def draw_number(self, canvas, lt):
        fd, acc = self.sc.fonts_dir, self.sc.theme[2]
        v1, v0 = num(self.ev.get("value")), num(self.ev.get("from", 0))
        q = ease_out(lt / 1.1)
        v = v0 + (v1 - v0) * q
        if float(v1).is_integer() and float(v0).is_integer():
            v = float(round(v))  # a whole final number counts in whole steps (no "45.0" on the way to 50)
        else:
            dec = len(str(v1).split(".")[1]) if "." in str(v1) else 0
            v = round(v, dec)
        s = fmt_num(v, str(self.ev.get("prefix", "")), str(self.ev.get("suffix", "")))
        final = fmt_num(v1, str(self.ev.get("prefix", "")), str(self.ev.get("suffix", "")))
        unit = str(self.ev.get("unit", "")).strip()
        sep = "" if unit.upper() in ("K", "M", "B", "T", "%") else " "
        card = not self.vertical and self.H < 600     # 16 Dec: drawn inside a small glass card in a corner
        size = fit_size(fd, final + (sep + unit if unit else ""), int(self.W * 0.86),
                        int(self.H * (0.40 if card else 0.30 if not self.vertical else 0.14)))
        img = text_img(fd, s + (sep + unit if unit else ""), size, acc)
        pop = 1 + 0.06 * math.sin(math.pi * clamp((lt - 1.1) / 0.25))  # small punch when it lands
        cy = self.H * (0.40 if card else 0.5)
        paste(canvas, img, self.W / 2, cy, scale=(0.7 + 0.3 * ease_back(lt / 0.4)) * pop, alpha=clamp(lt / 0.2))
        label = str(self.ev.get("label", ""))
        if label:
            # 16 Dec: the label was ~15 px inside a card (unreadable on a phone); big enough to read now, and a
            # long label wraps to two lines instead of running out of the card
            maxw = int(self.W * 0.88)
            ls = fit_size(fd, label, maxw, int(self.H * (0.13 if card else 0.06 if not self.vertical else 0.035)), "b",
                          min_size=12 if card else 28)
            if card and (text_img(fd, label, ls, WHITE, "b").width > maxw or ls < int(self.H * 0.10)):
                ls = max(12, int(self.H * 0.095))
                lines = [" ".join(x) for x in wrap(fd, label.split(), ls, maxw, "b")][:2]
                parts = [text_img(fd, t, ls, WHITE, "b") for t in lines]
                li = Image.new("RGBA", (max(x.width for x in parts), sum(x.height for x in parts)), (0, 0, 0, 0))
                yy = 0
                for x in parts:
                    li.alpha_composite(x, ((li.width - x.width) // 2, yy))
                    yy += x.height
            else:
                li = text_img(fd, label, ls, WHITE, "b")
            ql = ease_out((lt - 0.4) / 0.4)
            paste(canvas, li, self.W / 2, cy + img.height / 2 + li.height * 0.9 + 20 * (1 - ql), alpha=ql)

    def draw_bars(self, canvas, lt):
        fd, acc, acc2 = self.sc.fonts_dir, self.sc.theme[2], self.sc.theme[3]
        items = [i for i in (self.ev.get("items") or []) if isinstance(i, dict)][:5]
        if not items:
            return self.draw_headline(canvas, lt, True)
        self.title(canvas, lt, self.ev.get("title"))
        vals = [num(i.get("value")) for i in items]
        top = max(max(vals), 1e-9)
        n = len(items)
        d = ImageDraw.Draw(canvas)
        x0, x1 = self.W * 0.12, self.W * 0.88
        base, height = self.H * 0.80, self.H * (0.50 if not self.vertical else 0.40)
        slot = (x1 - x0) / n
        bw = slot * 0.56
        pre, suf = str(self.ev.get("prefix", "")), str(self.ev.get("suffix", ""))
        hi = max(range(n), key=lambda i: vals[i])
        for i, (it, v) in enumerate(zip(items, vals)):
            q = ease_out((lt - 0.15 - i * 0.18) / 0.7)
            hgt = height * (v / top) * q
            cx = x0 + slot * (i + 0.5)
            col = acc if i == hi else (200, 205, 215)
            rounded(d, (cx - bw / 2, base - max(hgt, 6), cx + bw / 2, base), bw * 0.12, col + (255,))
            vtxt = fmt_num(v, pre, suf)
            vs = fit_size(fd, vtxt, int(slot * 0.9), int(self.H * (0.05 if not self.vertical else 0.03)), "x", 18)
            vi = text_img(fd, fmt_num(v * q if q < 1 else v, pre, suf), vs, WHITE)
            paste(canvas, vi, cx, base - hgt - vi.height * 0.75, alpha=clamp(q * 2))
            lab = str(it.get("label", ""))
            ls = fit_size(fd, lab, int(slot * 0.92), int(self.H * 0.04), "b", 20)
            paste(canvas, text_img(fd, lab, ls, (230, 230, 235), "b"), cx, base + self.H * 0.05, alpha=clamp(q * 3))
        d.line([(x0 - 10, base), (x1 + 10, base)], fill=(255, 255, 255, 120), width=3)

    def draw_line(self, canvas, lt):
        fd, acc = self.sc.fonts_dir, self.sc.theme[2]
        pts = [num(p) for p in (self.ev.get("points") or [])][:12]
        if len(pts) < 2:
            return self.draw_number(canvas, lt) if self.ev.get("value") else self.draw_headline(canvas, lt, True)
        self.title(canvas, lt, self.ev.get("label") or self.ev.get("title"))
        labels = [str(x) for x in (self.ev.get("labels") or [])][:len(pts)]
        lo, hi = min(pts), max(pts)
        span = (hi - lo) or 1
        x0, x1 = self.W * 0.12, self.W * 0.86
        y0, y1 = self.H * 0.30, self.H * 0.78
        xy = [(x0 + (x1 - x0) * i / (len(pts) - 1), y1 - (y1 - y0) * (p - lo) / span) for i, p in enumerate(pts)]
        q = ease_out((lt - 0.1) / 1.4)
        # draw at 2x on a layer for smooth lines
        layer = Image.new("RGBA", (self.W * 2, self.H * 2), (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        seg = q * (len(xy) - 1)
        shown = [xy[0]]
        for i in range(1, len(xy)):
            if i <= seg:
                shown.append(xy[i])
            else:
                f = seg - (i - 1)
                if f > 0:
                    a, b = xy[i - 1], xy[i]
                    shown.append((a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f))
                break
        if len(shown) > 1:
            poly = [(x * 2, y * 2) for x, y in shown] + [(shown[-1][0] * 2, y1 * 2), (shown[0][0] * 2, y1 * 2)]
            ld.polygon(poly, fill=acc + (40,))
            ld.line([(x * 2, y * 2) for x, y in shown], fill=acc + (255,), width=14, joint="curve")
        for i, (x, y) in enumerate(xy):
            if i <= seg + 1e-6:
                ld.ellipse([x * 2 - 14, y * 2 - 14, x * 2 + 14, y * 2 + 14], fill=WHITE + (255,))
        canvas.alpha_composite(layer.resize((self.W, self.H), Image.LANCZOS))
        pre, suf = str(self.ev.get("prefix", "")), str(self.ev.get("suffix", ""))
        for i, lab in enumerate(labels):
            if i <= seg + 0.5:
                paste(canvas, text_img(fd, lab, int(self.H * 0.035), (200, 200, 210), "b"), xy[i][0], y1 + self.H * 0.05)
        if q > 0.95:
            end = text_img(fd, fmt_num(pts[-1], pre, suf), int(self.H * 0.07), INK)
            bx, by = xy[-1]
            d = ImageDraw.Draw(canvas)
            pad = 18
            rounded(d, (bx - end.width / 2 - pad, by - end.height - 60, bx + end.width / 2 + pad, by - 40), 16, acc + (255,))
            paste(canvas, end, bx, by - 50 - end.height / 2)

    def _icon_badge(self, canvas, name, label, cx, cy, r, lt, value=None, col=None):
        fd = self.sc.fonts_dir
        col = col or self.sc.theme[2]
        q = ease_back(lt / 0.4)
        if q <= 0.01:
            return
        d = ImageDraw.Draw(canvas)
        rr = r * clamp(q, 0, 1.2)
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=(255, 255, 255, 235))
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=col + (255,), width=max(4, int(r * 0.06)))
        ic = icon_img(str(name or "circle"), int(r * 1.15), INK)
        if ic is None:
            ic = text_img(fd, (str(label) or "?")[:1].upper(), int(r), INK)
        paste(canvas, ic, cx, cy, scale=clamp(q, 0, 1.2))
        if label:
            ls = fit_size(fd, str(label), int(r * 3.2), int(self.H * (0.05 if not self.vertical else 0.03)), "b", 22)
            paste(canvas, text_img(fd, str(label), ls, WHITE, "b"), cx, cy + r + ls * 0.95, alpha=clamp(q))
        if value not in (None, ""):
            vs = text_img(fd, str(value), int(self.H * (0.07 if not self.vertical else 0.04)), col)
            paste(canvas, vs, cx, cy - r - vs.height * 0.75, alpha=clamp(q))

    def draw_icons(self, canvas, lt):
        items = [i for i in (self.ev.get("items") or []) if isinstance(i, dict)][:3]
        if not items:
            return self.draw_headline(canvas, lt, True)
        self.title(canvas, lt, self.ev.get("title"))
        n = len(items)
        r = self.H * (0.16 if n < 3 else 0.13) if not self.vertical else self.W * 0.14
        pos = []
        for i in range(n):
            if self.vertical:
                pos.append((self.W / 2, self.H * (0.30 + 0.25 * i) if n > 1 else self.H * 0.5))
            else:
                pos.append((self.W * (i + 1) / (n + 1), self.H * 0.52))
        if self.ev.get("flow") and n > 1:
            d = ImageDraw.Draw(canvas)
            for i in range(n - 1):
                a, b = pos[i], pos[i + 1]
                qa = ease_out((lt - 0.3 - i * 0.35) / 0.4)
                if qa <= 0:
                    continue
                if self.vertical:
                    sx, sy, ex, ey = a[0], a[1] + r * 1.6, b[0], b[1] - r * 1.15
                else:
                    sx, sy, ex, ey = a[0] + r * 1.15, a[1], b[0] - r * 1.15, b[1]
                mx, my = sx + (ex - sx) * qa, sy + (ey - sy) * qa
                d.line([(sx, sy), (mx, my)], fill=self.sc.theme[2] + (255,), width=10)
                if qa > 0.95:
                    ang = math.atan2(ey - sy, ex - sx)
                    s = 26
                    d.polygon([(ex, ey), (ex - s * math.cos(ang - 0.5), ey - s * math.sin(ang - 0.5)),
                               (ex - s * math.cos(ang + 0.5), ey - s * math.sin(ang + 0.5))], fill=self.sc.theme[2] + (255,))
                    for k in range(3):  # coins travelling along the arrow
                        f = ((lt * 0.8) + k / 3) % 1
                        cxx, cyy = sx + (ex - sx) * f, sy + (ey - sy) * f
                        d.ellipse([cxx - 13, cyy - 13, cxx + 13, cyy + 13], fill=(255, 214, 0, 255), outline=INK + (255,), width=3)
        for i, (it, (cx, cy)) in enumerate(zip(items, pos)):
            self._icon_badge(canvas, it.get("icon"), it.get("label"), cx, cy, r, lt - i * 0.35, it.get("value"))

    def draw_versus(self, canvas, lt):
        fd, acc, acc2 = self.sc.fonts_dir, self.sc.theme[2], self.sc.theme[3]
        L, R = self.ev.get("left") or {}, self.ev.get("right") or {}
        if not isinstance(L, dict) or not isinstance(R, dict):
            return self.draw_headline(canvas, lt, True)
        self.title(canvas, lt, self.ev.get("title"))
        d = ImageDraw.Draw(canvas)
        if self.vertical:
            p1, p2, r = (self.W / 2, self.H * 0.30), (self.W / 2, self.H * 0.74), self.W * 0.14
        else:
            p1, p2, r = (self.W * 0.28, self.H * 0.55), (self.W * 0.72, self.H * 0.55), self.H * 0.15
        q = ease_out(lt / 0.4)
        if not self.vertical:
            d.line([(self.W / 2, self.H * 0.28), (self.W / 2, self.H * 0.28 + self.H * 0.6 * q)], fill=(255, 255, 255, 90), width=4)
        self._icon_badge(canvas, L.get("icon"), L.get("label"), *p1, r, lt, L.get("value"), (200, 205, 215))
        self._icon_badge(canvas, R.get("icon"), R.get("label"), *p2, r, lt - 0.45, R.get("value"), acc)
        vs = text_img(fd, "VS", int(self.H * (0.07 if not self.vertical else 0.04)), INK)
        qv = ease_back((lt - 0.25) / 0.35)
        if qv > 0.01:
            cx, cy = (self.W / 2, self.H * 0.55) if not self.vertical else (self.W / 2, self.H * 0.535)
            rr = vs.width * 0.75 * qv
            d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=acc2 + (255,))
            paste(canvas, vs, cx, cy, scale=qv)

    def draw_list(self, canvas, lt):
        fd, acc = self.sc.fonts_dir, self.sc.theme[2]
        items = [str(i) for i in (self.ev.get("items") or [])][:4]
        if not items:
            return self.draw_headline(canvas, lt, True)
        self.title(canvas, lt, self.ev.get("title"), self.H * (0.16 if not self.vertical else 0.2))
        size = int(self.H * (0.065 if not self.vertical else 0.042))
        maxw = int(self.W * (0.70 if not self.vertical else 0.78))
        size = min(fit_size(fd, it, maxw, size, "b", 26) for it in items)
        gap = size * 2.0
        y = self.H * 0.55 - gap * (len(items) - 1) / 2
        x = self.W * (0.16 if not self.vertical else 0.1)
        d = ImageDraw.Draw(canvas)
        for i, it in enumerate(items):
            q = ease_back((lt - 0.2 - i * 0.45) / 0.35)
            if q <= 0.01:
                continue
            r = size * 0.55
            d.ellipse([x - r, y - r, x + r, y + r], fill=acc + (int(255 * clamp(q)),))
            ck = icon_img("check", int(r * 1.5), INK)
            paste(canvas, ck, x, y, scale=clamp(q))
            img = text_img(fd, it, size, WHITE, "b")
            paste(canvas, img, x + r * 1.8 + img.width / 2 + 30 * (1 - clamp(q)), y, alpha=clamp(q))
            y += gap

    def draw_stamp(self, canvas, lt):
        fd, acc2 = self.sc.fonts_dir, self.sc.theme[3]
        text = str(self.ev.get("text", "")).upper() if not has_deva(self.ev.get("text", "")) else str(self.ev.get("text", ""))
        if not text:
            return
        size = fit_size(fd, text, int(self.W * 0.7), int(self.H * (0.2 if not self.vertical else 0.1)))
        img = text_img(fd, text, size, acc2)
        pad = int(size * 0.25)
        box = Image.new("RGBA", (img.width + pad * 2, img.height + pad * 2), (0, 0, 0, 0))
        bd = ImageDraw.Draw(box)
        bd.rounded_rectangle([4, 4, box.width - 5, box.height - 5], radius=pad, outline=acc2 + (255,), width=max(8, size // 14))
        box.alpha_composite(img, (pad, pad))
        box = box.rotate(-7, expand=True, resample=Image.BICUBIC)
        q = clamp(lt / 0.22)
        scale = 2.2 - 1.2 * ease_out(q)
        shake = (math.sin(lt * 90) * 10 * (1 - clamp((lt - 0.22) / 0.3))) if lt > 0.22 else 0
        paste(canvas, box, self.W / 2 + shake, self.H * 0.47, scale=scale, alpha=q)
        sub = str(self.ev.get("sub", ""))
        if sub:
            ss = fit_size(fd, sub, int(self.W * 0.8), int(self.H * (0.055 if not self.vertical else 0.032)), "b")
            qs = ease_out((lt - 0.4) / 0.4)
            paste(canvas, text_img(fd, sub, ss, WHITE, "b"), self.W / 2, self.H * 0.47 + box.height * 0.55 + ss, alpha=qs)


# ----------------------------------------------------------------------------------------------- scene
class MotionScene:
    def __init__(self, fonts_dir, theme_name: str, beats: list[dict], sent_times: list[tuple], duration: float,
                 sent_texts: list[str] | None = None, size=(1920, 1080), seed: int = 0, title: str = "",
                 words: list[dict] | None = None):
        self.fonts_dir = str(fonts_dir)
        self.theme = THEMES.get(theme_name, THEMES["paper"])
        self.w, self.h = size
        self.duration = max(0.5, float(duration))
        n = max(1, len(sent_times))
        sent_times = sent_times or [(0.0, self.duration)]
        evs = [b for b in (beats or []) if isinstance(b, dict)]
        if not evs:
            evs = [{"at": 0, "type": "headline", "text": title or (sent_texts or [""])[0][:80]}]
        self.beats: list[Beat] = []
        for ev in evs:
            try:
                at = int(clamp(num(ev.get("at", 0)), 0, n - 1))
            except Exception:
                at = 0
            s0, s1 = sent_times[at]
            t0 = s0
            word = str(ev.get("word") or "").strip().lower()
            if word and sent_texts and at < len(sent_texts):
                txt = str(sent_texts[at] or "").lower()
                pos = txt.find(word)
                if pos > 0 and txt:
                    t0 = max(s0, s0 + (s1 - s0) * pos / len(txt) - 0.2)
            if words and (word or ev.get("type") == "number"):
                # exact: when the narrator really says the word (or the number), from whisper's word times
                from .wordtime import find_word_time
                exact = find_word_time(words, word, t0, (s0, s1),
                                       ev.get("value") if ev.get("type") == "number" else None)
                if exact is not None:
                    t0 = max(0.0, exact - 0.08)
            bt = Beat(ev, t0, self)
            bt.spoken = t0   # when its word is said (t0 of the first beat is later forced to 0)
            self.beats.append(bt)
        self.beats.sort(key=lambda b: b.t0)
        self.beats[0].t0 = 0.0  # never an empty screen
        # 16 Dec fast hook: a hook cut too close to its neighbour would be merged away below; move it to the
        # middle of the free time around it instead (only when both sides then get >= 1.3 s)
        for k in range(1, len(self.beats)):
            b = self.beats[k]
            if not b.ev.get("hook"):
                continue
            prev_t = self.beats[k - 1].t0
            next_t = self.beats[k + 1].t0 if k + 1 < len(self.beats) else self.duration
            if b.t0 - prev_t < 1.3 or next_t - b.t0 < 1.3:
                mid = (prev_t + next_t) / 2
                if mid - prev_t >= 1.3 and next_t - mid >= 1.3:
                    b.t0 = b.spoken = mid
        self.beats.sort(key=lambda b: b.t0)
        # a beat shorter than 1.2 s is merged away (too fast to read)
        kept = [self.beats[0]]
        cards = ("number", "bars", "line", "versus", "list", "stamp")
        for b in self.beats[1:]:
            # after a card the picture may change sooner (the card stays on screen over it, see cinema)
            gap = 0.9 if kept[-1].type in cards and b.type not in cards else 1.2
            if b.t0 - kept[-1].t0 >= gap:
                kept.append(b)
            elif b.type in ("number", "bars", "line", "versus", "list", "stamp") \
                    and kept[-1].type not in ("number", "bars", "line", "versus", "list", "stamp") \
                    and kept[-1].t0 + 1.2 < self.duration - 1.0:
                # 16 Dec: a number card right after a picture used to be merged away (the $1,018 running total
                # vanished). A card is never dropped: it comes 1.2 s after the picture instead
                b.t0 = kept[-1].t0 + 1.2
                b.spoken = max(float(getattr(b, "spoken", b.t0)), b.t0)
                kept.append(b)
        self.beats = kept
        for a, b in zip(self.beats, self.beats[1:]):
            a.t1 = b.t0
        self.bg = make_background(self.theme, self.w, self.h, seed)

    def frame(self, t: float) -> Image.Image:
        # background drifts slowly
        dx = (self.bg.width - self.w) * (0.5 + 0.5 * math.sin(t * 0.15))
        dy = (self.bg.height - self.h) * (0.5 + 0.5 * math.cos(t * 0.11))
        canvas = self.bg.crop((int(dx), int(dy), int(dx) + self.w, int(dy) + self.h)).copy()
        cur = None
        for b in self.beats:
            if b.t0 <= t:
                cur = b
        if cur is None:
            cur = self.beats[0]
        trans = 0.28
        lt = t - cur.t0
        i = self.beats.index(cur)
        if i > 0 and lt < trans:  # the old beat slides out to the left, the new one comes in from the right
            q = ease_out(lt / trans)
            prev = self.beats[i - 1]
            layer_old = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
            prev.draw(layer_old, t - prev.t0)
            layer_new = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
            cur.draw(layer_new, lt)
            off = int(self.w * 0.12 * q)
            a = layer_old.split()[3].point(lambda v: int(v * (1 - q)))
            layer_old.putalpha(a)
            canvas.alpha_composite(layer_old, (-off, 0))
            a = layer_new.split()[3].point(lambda v: int(v * q))
            layer_new.putalpha(a)
            canvas.alpha_composite(layer_new, (int(self.w * 0.12 * (1 - q)), 0))
        else:
            cur.draw(canvas, lt)
        return canvas.convert("RGB")

    def sfx_events(self) -> list[dict]:
        out = []
        for b in self.beats:
            out += [e for e in b.sfx() if e["t"] < self.duration - 0.2]
        if out and out[0]["t"] < 0.05 and out[0]["kind"] == "swish":
            out = out[1:]  # the scene change already has a whoosh
        return out


def render_scene_clip(fonts_dir, theme_name: str, beats: list[dict], sent_times: list[tuple], duration: float,
                      out: Path, fps: int = FPS, encode_args: list[str] | None = None, sent_texts=None,
                      size=(1920, 1080), seed: int = 0, title: str = "", words=None) -> Path:
    sc = MotionScene(fonts_dir, theme_name, beats, sent_times, duration, sent_texts, size, seed, title, words)
    w, h = size
    n = max(1, int(round(sc.duration * fps)))
    enc = encode_args or ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"]
    proc = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
                             "-r", str(fps), "-i", "-", *enc, "-r", str(fps), str(out)], stdin=subprocess.PIPE)
    for i in range(n):
        proc.stdin.write(sc.frame(i / fps).tobytes())
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError(f"ffmpeg failed writing {out}")
    Path(str(out) + ".sfx.json").write_text(json.dumps(sc.sfx_events()), encoding="utf-8")
    return out
