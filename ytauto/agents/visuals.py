"""Video Creation agent (visuals): original animated graphics drawn in code from the script's sourced data,
plus licensed stock B-roll from Pexels / Pixabay (free APIs; both licences allow commercial use and editing).

Every visual is returned as a list of (image, seconds) keyframes. The editor turns them into video, so motion
(bars growing, items revealing in time with the narration) costs very little CPU.
"""
from __future__ import annotations

import hashlib
import math
import os
import random
import re
from functools import lru_cache
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from ..llm import read_json, write_json
from ..log import get_logger

log = get_logger("visuals")

Frames = list[tuple[Image.Image, float]]


# ------------------------------------------------------------------ text with font fallback
@lru_cache(maxsize=None)
def _cmap(font_path: str) -> frozenset:
    from fontTools.ttLib import TTFont
    return frozenset(TTFont(font_path).getBestCmap().keys())


class Fonts:
    def __init__(self, fonts_dir: Path):
        self.dir = fonts_dir
        self.files = {
            "bold": fonts_dir / "Poppins-Bold.ttf",
            "black": fonts_dir / "Poppins-ExtraBold.ttf",
            "regular": fonts_dir / "Poppins-Regular.ttf",
            "deva": fonts_dir / "NotoSansDevanagari-Bold.ttf",
            "deva_regular": fonts_dir / "NotoSansDevanagari-Regular.ttf",
        }
        for k, p in self.files.items():
            if not p.exists():
                raise FileNotFoundError(f"font missing: {p}")

    @lru_cache(maxsize=256)
    def font(self, key: str, size: int) -> ImageFont.FreeTypeFont:
        try:
            return ImageFont.truetype(str(self.files[key]), size, layout_engine=ImageFont.Layout.RAQM)
        except Exception:
            return ImageFont.truetype(str(self.files[key]), size)

    def runs(self, text: str, key: str) -> list[tuple[str, str]]:
        """Split text into runs by which font has the glyph (Latin font first, Devanagari fallback)."""
        primary = str(self.files[key])
        fallback_key = "deva_regular" if key == "regular" else "deva"
        prim = _cmap(primary)
        out: list[tuple[str, str]] = []
        for ch in text:
            k = key if (ord(ch) in prim or ch.isspace()) else fallback_key
            if out and out[-1][1] == k:
                out[-1] = (out[-1][0] + ch, k)
            else:
                out.append((ch, k))
        return out

    def width(self, text: str, key: str, size: int) -> int:
        return int(sum(self.font(k, size).getlength(t) for t, k in self.runs(text, key)))

    def draw(self, d: ImageDraw.ImageDraw, xy: tuple[float, float], text: str, key: str, size: int,
             fill, anchor: str = "la", stroke: int = 0, stroke_fill=None) -> None:
        x, y = xy
        w = self.width(text, key, size)
        if anchor[0] == "m":
            x -= w / 2
        elif anchor[0] == "r":
            x -= w
        va = anchor[1] if len(anchor) > 1 else "a"
        for t, k in self.runs(text, key):
            f = self.font(k, size)
            d.text((x, y), t, font=f, fill=fill, anchor="l" + va, stroke_width=stroke, stroke_fill=stroke_fill)
            x += f.getlength(t)

    def wrap(self, text: str, key: str, size: int, max_w: int) -> list[str]:
        words, lines, cur = str(text).split(), [], ""
        for w in words:
            trial = (cur + " " + w).strip()
            if self.width(trial, key, size) <= max_w or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        return lines

    def fit(self, text: str, key: str, max_size: int, max_w: int, max_lines: int, min_size: int = 28) -> tuple[int, list[str]]:
        size = max_size
        while size > min_size:
            lines = self.wrap(text, key, size, max_w)
            if len(lines) <= max_lines and all(self.width(l, key, size) <= max_w for l in lines):
                return size, lines
            size -= 4
        # still too wide at the minimum size (one very long word): keep shrinking so nothing is cut off
        lines = self.wrap(text, key, min_size, max_w)[:max_lines]
        while size > 12 and any(self.width(l, key, size) > max_w for l in lines):
            size -= 2
        return size, lines


# ------------------------------------------------------------------ helpers
def hex_rgb(h: str, a: int | None = None):
    h = h.lstrip("#")
    rgb = tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    return rgb + (a,) if a is not None else rgb


def ease(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def mix(c1, c2, t):
    return tuple(int(a + (b - a) * t) for a, b in zip(c1, c2))


class Painter:
    def __init__(self, cfg, W: int, H: int, channel: str):
        self.cfg = cfg
        self.W, self.H = W, H
        self.s = W / 1920  # scale factor (Shorts reuse 1920 logic on other sizes)
        self.f = Fonts(cfg.fonts_dir)
        th = cfg.get("video.theme", {})
        self.c = {k: hex_rgb(v) for k, v in th.items()}
        self.channel = channel
        self._bg = None

    def px(self, v: float) -> int:
        return int(v * self.s)

    def background(self) -> Image.Image:
        if self._bg is None:
            W, H = self.W, self.H
            img = Image.new("RGB", (W, H), self.c["bg"])
            d = ImageDraw.Draw(img)
            # soft radial glow + fine grid = branded, calm backdrop
            glow = Image.new("L", (W, H), 0)
            gd = ImageDraw.Draw(glow)
            gd.ellipse((-W * 0.2, -H * 0.6, W * 0.9, H * 0.9), fill=60)
            glow = glow.filter(ImageFilter.GaussianBlur(self.px(220)))
            img = Image.composite(Image.new("RGB", (W, H), self.c["panel"]), img, glow)
            d = ImageDraw.Draw(img)
            step = self.px(64)
            grid = mix(self.c["bg"], self.c["muted"], 0.08)
            for x in range(0, W, step):
                d.line([(x, 0), (x, H)], fill=grid, width=1)
            for y in range(0, H, step):
                d.line([(0, y), (W, y)], fill=grid, width=1)
            self.f.draw(d, (W - self.px(48), H - self.px(40)), self.channel.upper(), "bold", self.px(22),
                        mix(self.c["bg"], self.c["muted"], 0.55), anchor="rs")
            self._bg = img
        return self._bg.copy()

    def header(self, d, text: str, y: float = 120, alpha: float = 1.0) -> None:
        col = mix(self.c["bg"], self.c["accent"], alpha)
        size, lines = self.f.fit(text.upper(), "bold", self.px(40), self.W - self.px(240), 1)
        self.f.draw(d, (self.px(120), self.px(y)), lines[0] if lines else "", "bold", size, col)
        d.rectangle((self.px(120), self.px(y + 58), self.px(120) + self.px(90) * alpha, self.px(y + 64)), fill=col)


def _seq(painter: Painter, frame_fn, duration: float, anim: float = 0.7, fps: int = 20) -> Frames:
    """Entrance animation (anim seconds), then hold the final frame for the rest of the scene."""
    n = max(1, int(anim * fps))
    frames: Frames = [(frame_fn(ease((i + 1) / n)), 1 / fps) for i in range(n)]
    hold = max(0.1, duration - anim)
    frames[-1] = (frames[-1][0], frames[-1][1] + hold)
    return frames


# ------------------------------------------------------------------ renderers
def r_title(p: Painter, v: dict, dur: float) -> Frames:
    def fr(t):
        img = p.background()
        d = ImageDraw.Draw(img)
        size, lines = p.f.fit(str(v.get("text", "")), "black", p.px(118), p.W - p.px(320), 3)
        lh = int(size * 1.15)
        y0 = p.H / 2 - len(lines) * lh / 2 - p.px(40) + (1 - t) * p.px(40)
        col = mix(p.c["bg"], p.c["text"], t)
        for i, ln in enumerate(lines):
            p.f.draw(d, (p.W / 2, y0 + i * lh), ln, "black", size, col, anchor="mt")
        sub = str(v.get("subtitle", ""))
        if sub:
            ss, sl = p.f.fit(sub, "regular", p.px(46), p.W - p.px(400), 2)
            for i, ln in enumerate(sl):
                p.f.draw(d, (p.W / 2, y0 + len(lines) * lh + p.px(40) + i * ss * 1.2), ln, "regular", ss,
                         mix(p.c["bg"], p.c["accent"], t), anchor="mt")
        w = p.px(160) * t
        d.rectangle((p.W / 2 - w, y0 - p.px(50), p.W / 2 + w, y0 - p.px(44)), fill=p.c["accent"])
        return img
    return _seq(p, fr, dur)


def r_stat(p: Painter, v: dict, dur: float) -> Frames:
    trend = str(v.get("trend", "none"))
    tcol = p.c["good"] if trend == "up" else p.c["bad"] if trend == "down" else p.c["accent"]

    def fr(t):
        img = p.background()
        d = ImageDraw.Draw(img)
        val = str(v.get("value", ""))
        size, lines = p.f.fit(val, "black", p.px(220), p.W - p.px(300), 1, min_size=p.px(80))
        y = p.H / 2 - p.px(120) + (1 - t) * p.px(60)
        p.f.draw(d, (p.W / 2, y), lines[0] if lines else val, "black", size, mix(p.c["bg"], tcol, t), anchor="mm")
        if trend in ("up", "down"):
            ax = p.W / 2 + p.f.width(val, "black", size) / 2 + p.px(70)
            s = p.px(46)
            pts = [(ax, y - s), (ax - s, y + s * 0.6), (ax + s, y + s * 0.6)] if trend == "up" else \
                  [(ax, y + s), (ax - s, y - s * 0.6), (ax + s, y - s * 0.6)]
            d.polygon(pts, fill=mix(p.c["bg"], tcol, t))
        ls, ll = p.f.fit(str(v.get("label", "")), "bold", p.px(56), p.W - p.px(400), 2)
        for i, ln in enumerate(ll):
            p.f.draw(d, (p.W / 2, y + p.px(170) + i * ls * 1.2), ln, "bold", ls, mix(p.c["bg"], p.c["text"], t), anchor="mt")
        return img
    return _seq(p, fr, dur, anim=0.9)


def _fmt(x: float) -> str:
    if abs(x) >= 100:
        return f"{x:,.0f}"
    return f"{x:,.1f}".rstrip("0").rstrip(".")


def r_chart(p: Painter, v: dict, dur: float) -> Frames:
    labels = [str(x) for x in v.get("labels", [])]
    values = [float(x) for x in v.get("values", [])]
    kind = v.get("kind", "bar")
    unit = str(v.get("unit", ""))
    hl = v.get("highlight")
    vmax = max([abs(x) for x in values] + [1e-9])
    L, R, T, B = p.px(170), p.W - p.px(140), p.px(260), p.H - p.px(170)

    def fr(t):
        img = p.background()
        d = ImageDraw.Draw(img)
        p.header(d, str(v.get("title", "")), alpha=min(1, t * 2))
        if unit:
            p.f.draw(d, (R, p.px(130)), f"Values in {unit}", "regular", p.px(32), p.c["muted"], anchor="ra")
        n = len(values)
        if kind == "hbar":
            row = (B - T) / max(n, 1)
            lw = max([p.f.width(l, "bold", p.px(34)) for l in labels] + [0]) + p.px(30)
            for i, (lab, val) in enumerate(zip(labels, values)):
                cy = T + row * (i + 0.5)
                bw = (R - L - lw - p.px(160)) * abs(val) / vmax * ease(t * 1.2 - i * 0.05)
                col = p.c["accent"] if (hl == i or hl is None and i == values.index(max(values))) else p.c["accent2"]
                p.f.draw(d, (L + lw - p.px(20), cy), lab, "bold", p.px(34), p.c["text"], anchor="rm")
                d.rounded_rectangle((L + lw, cy - row * 0.32, L + lw + max(bw, 2), cy + row * 0.32), radius=p.px(10), fill=col)
                if t > 0.6:
                    p.f.draw(d, (L + lw + bw + p.px(18), cy), _fmt(val), "bold", p.px(36), p.c["text"], anchor="lm")
            return img
        d.line([(L, B), (R, B)], fill=p.c["muted"], width=p.px(3))
        slot = (R - L) / max(n, 1)
        if kind == "line":
            vmin = min(values + [0]) if min(values) < 0 else min(0, min(values))
            rng = (vmax - vmin) or 1
            pts = [(L + slot * (i + 0.5), B - (B - T - p.px(60)) * (val - vmin) / rng) for i, val in enumerate(values)]
            upto = t * (n - 1)
            drawn = [pts[0]]
            for i in range(1, n):
                if i <= upto:
                    drawn.append(pts[i])
                elif i - 1 < upto:
                    f = upto - (i - 1)
                    drawn.append((pts[i - 1][0] + (pts[i][0] - pts[i - 1][0]) * f, pts[i - 1][1] + (pts[i][1] - pts[i - 1][1]) * f))
                    break
            if len(drawn) > 1:
                d.line(drawn, fill=p.c["accent"], width=p.px(8), joint="curve")
            for i, (x, y) in enumerate(pts):
                if i <= upto + 1e-6:
                    r = p.px(12)
                    d.ellipse((x - r, y - r, x + r, y + r), fill=p.c["accent"], outline=p.c["bg"], width=p.px(3))
                    p.f.draw(d, (x, y - p.px(28)), _fmt(values[i]), "bold", p.px(34), p.c["text"], anchor="ms")
                p.f.draw(d, (x, B + p.px(24)), labels[i], "bold", p.px(32), p.c["muted"], anchor="mt")
            return img
        bw = slot * 0.56
        for i, (lab, val) in enumerate(zip(labels, values)):
            cx = L + slot * (i + 0.5)
            h = (B - T - p.px(60)) * abs(val) / vmax * ease(t * 1.25 - i * 0.06)
            is_hl = hl == i if hl is not None else i == n - 1
            col = p.c["accent"] if is_hl else mix(p.c["accent2"], p.c["bg"], 0.25)
            if val < 0:
                col = p.c["bad"]
            d.rounded_rectangle((cx - bw / 2, B - max(h, 2), cx + bw / 2, B), radius=p.px(10), fill=col)
            if t > 0.55:
                p.f.draw(d, (cx, B - h - p.px(18)), _fmt(val), "bold", p.px(38), p.c["text"], anchor="ms")
            p.f.draw(d, (cx, B + p.px(24)), lab, "bold", p.px(32), p.c["muted"], anchor="mt")
        return img
    return _seq(p, fr, dur, anim=1.4)


def _reveal(p: Painter, draw_fn, n_items: int, dur: float, fps: int = 20) -> Frames:
    """Items appear one by one, spread across the first ~65% of the narration."""
    frames: Frames = []
    gap = max(0.6, (dur * 0.65) / max(n_items, 1))
    used = 0.0
    for k in range(n_items):
        steps = 8
        for s in range(steps):
            frames.append((draw_fn(k, ease((s + 1) / steps)), 1 / fps))
        used += steps / fps
        hold = gap - steps / fps if k < n_items - 1 else max(0.1, dur - used)
        frames[-1] = (frames[-1][0], frames[-1][1] + max(0.0, hold))
        used += max(0.0, hold)
    return frames


def r_list(p: Painter, v: dict, dur: float) -> Frames:
    items = [str(x) for x in v.get("items", [])][:5]

    def fr(k, t):
        img = p.background()
        d = ImageDraw.Draw(img)
        p.header(d, str(v.get("title", "")))
        top, row = p.px(270), p.px(130)
        for i, it in enumerate(items[:k + 1]):
            a = t if i == k else 1.0
            x = p.px(170) + (1 - a) * p.px(60)
            y = top + i * row
            d.ellipse((x, y, x + p.px(64), y + p.px(64)), fill=mix(p.c["bg"], p.c["accent"], a))
            p.f.draw(d, (x + p.px(32), y + p.px(32)), str(i + 1), "black", p.px(34), p.c["bg"], anchor="mm")
            size, lines = p.f.fit(it, "bold", p.px(50), p.W - p.px(460), 1)
            p.f.draw(d, (x + p.px(100), y + p.px(32)), lines[0] if lines else "", "bold", size, mix(p.c["bg"], p.c["text"], a), anchor="lm")
        return img
    return _reveal(p, fr, max(1, len(items)), dur)


def r_timeline(p: Painter, v: dict, dur: float) -> Frames:
    items = (v.get("items") or [])[:5]
    n = max(1, len(items))

    def fr(k, t):
        img = p.background()
        d = ImageDraw.Draw(img)
        p.header(d, str(v.get("title", "")))
        y = p.H / 2 + p.px(20)
        L, R = p.px(330), p.W - p.px(330)
        step = (R - L) / max(n - 1, 1) if n > 1 else 0
        end_x = L + step * (k + (t if k < n - 1 else 0)) if n > 1 else R
        d.line([(L, y), (min(R, max(L, end_x)), y)], fill=p.c["accent"], width=p.px(6))
        for i, it in enumerate(items[:k + 1]):
            a = t if i == k else 1.0
            x = L + step * i if n > 1 else p.W / 2
            r = p.px(18)
            d.ellipse((x - r, y - r, x + r, y + r), fill=p.c["accent"], outline=p.c["bg"], width=p.px(4))
            up = i % 2 == 0
            p.f.draw(d, (x, y - p.px(60) if up else y + p.px(50)), str(it.get("when", "")), "black", p.px(48),
                     mix(p.c["bg"], p.c["accent"], a), anchor="ms" if up else "mt")
            size, lines = p.f.fit(str(it.get("what", "")), "bold", p.px(34), int(max(step, p.px(360)) * 0.95), 2)
            for j, ln in enumerate(lines):
                yy = (y - p.px(130) - (len(lines) - 1 - j) * size * 1.2) if up else (y + p.px(120) + j * size * 1.2)
                p.f.draw(d, (x, yy), ln, "bold", size, mix(p.c["bg"], p.c["text"], a), anchor="ms" if up else "mt")
        return img
    return _reveal(p, fr, n, dur)


def r_compare(p: Painter, v: dict, dur: float) -> Frames:
    left, right = v.get("left", {}) or {}, v.get("right", {}) or {}
    rows = max(len(left.get("points", [])), len(right.get("points", [])), 1)

    def fr(k, t):
        img = p.background()
        d = ImageDraw.Draw(img)
        p.header(d, str(v.get("title", "")))
        colw = (p.W - p.px(360)) / 2
        bottom = p.px(380) + rows * p.px(140) + p.px(30)
        for side, data, x0, col in ((0, left, p.px(140), p.c["accent2"]), (1, right, p.px(220) + colw, p.c["accent"])):
            d.rounded_rectangle((x0, p.px(240), x0 + colw, bottom), radius=p.px(24), fill=p.c["panel"])
            d.rounded_rectangle((x0, p.px(240), x0 + colw, p.px(330)), radius=p.px(24), fill=col)
            size, ln = p.f.fit(str(data.get("name", "")), "black", p.px(50), int(colw - p.px(60)), 1)
            p.f.draw(d, (x0 + colw / 2, p.px(285)), ln[0] if ln else "", "black", size, p.c["bg"], anchor="mm")
            for i, pt in enumerate((data.get("points") or [])[:4]):
                if i > k:
                    break
                a = t if i == k else 1.0
                yy = p.px(380) + i * p.px(140)
                s2, l2 = p.f.fit(str(pt), "bold", p.px(40), int(colw - p.px(110)), 2)
                d.ellipse((x0 + p.px(40), yy + p.px(10), x0 + p.px(62), yy + p.px(32)), fill=mix(p.c["panel"], col, a))
                for j, l in enumerate(l2):
                    p.f.draw(d, (x0 + p.px(85), yy + j * s2 * 1.2), l, "bold", s2, mix(p.c["panel"], p.c["text"], a))
        p.f.draw(d, (p.W / 2, (p.px(240) + bottom) / 2), "VS", "black", p.px(54), p.c["muted"], anchor="mm")
        return img
    return _reveal(p, fr, rows, dur)


def r_quote(p: Painter, v: dict, dur: float) -> Frames:
    def fr(t):
        img = p.background()
        d = ImageDraw.Draw(img)
        p.f.draw(d, (p.px(150), p.px(170)), "“", "black", p.px(260), mix(p.c["bg"], p.c["accent"], t))
        size, lines = p.f.fit(str(v.get("text", "")), "bold", p.px(70), p.W - p.px(420), 5)
        for i, ln in enumerate(lines):
            p.f.draw(d, (p.px(230), p.px(360) + i * size * 1.3), ln, "bold", size, mix(p.c["bg"], p.c["text"], t))
        p.f.draw(d, (p.px(230), p.px(400) + len(lines) * size * 1.3), "— " + str(v.get("by", "")), "regular", p.px(40),
                 mix(p.c["bg"], p.c["accent"], t))
        return img
    return _seq(p, fr, dur, anim=0.8)


def caption_overlay(p: Painter, text: str, top: bool = False) -> Image.Image:
    """Transparent caption for stock footage / photos (top-left in style v2, so burned captions stay clear)."""
    img = Image.new("RGBA", (p.W, p.H), (0, 0, 0, 0))
    if not text:
        return img
    d = ImageDraw.Draw(img)
    size, lines = p.f.fit(str(text), "black", p.px(64), p.W - p.px(400), 2)
    h = int(len(lines) * size * 1.25 + p.px(50))
    w = max(p.f.width(l, "black", size) for l in lines) + p.px(80)
    x0, y0 = p.px(110), (p.px(80) if top else p.H - p.px(140) - h)
    d.rounded_rectangle((x0, y0, x0 + w, y0 + h), radius=p.px(18), fill=hex_rgb(p.cfg.get("video.theme.bg"), 215))
    d.rectangle((x0, y0, x0 + p.px(10), y0 + h), fill=p.c["accent"] + (255,))
    for i, ln in enumerate(lines):
        p.f.draw(d, (x0 + p.px(45), y0 + p.px(25) + i * size * 1.25), ln, "black", size, p.c["text"] + (255,))
    return img


def r_stock_fallback(p: Painter, v: dict, dur: float) -> Frames:
    """Used when no stock clip is available: a clean typographic card instead of a broken scene."""
    return r_title(p, {"text": v.get("caption") or v.get("query", ""), "subtitle": ""}, dur)


def r_kinetic(p: Painter, v: dict, dur: float) -> Frames:
    """Punchline: words pop in one by one, the accent word in the accent colour."""
    words = str(v.get("words", "")).split()[:6] or [""]
    accent = str(v.get("accent", "")).strip().lower()
    size, lines = p.f.fit(" ".join(words).upper(), "black", p.px(150), p.W - p.px(260), 3, min_size=p.px(70))
    fps, step = 20, 0.22
    frames: Frames = []
    n = len(words)
    for k in range(1, n + 1):
        img = p.background()
        d = ImageDraw.Draw(img)
        shown = words[:k]
        rows, cur = [], []
        for w in shown:  # same line breaks as the full text
            cur.append(w)
            if len(rows) < len(lines) and len(" ".join(cur)) >= len(lines[len(rows)]):
                rows.append(cur)
                cur = []
        if cur:
            rows.append(cur)
        lh = int(size * 1.12)
        y0 = p.H / 2 - len(lines) * lh / 2
        for i, row in enumerate(rows):
            full = " ".join(row).upper()
            x = p.W / 2 - p.f.width(full, "black", size) / 2
            for w in row:
                col = p.c["accent"] if w.strip(",.!?").lower() == accent else p.c["text"]
                p.f.draw(d, (x, y0 + i * lh), w.upper(), "black", size, col)
                x += p.f.width(w.upper() + " ", "black", size)
        frames.append((img, step if k < n else max(0.3, dur - step * (n - 1))))
    return frames


RENDERERS = {"kinetic": r_kinetic, "title": r_title, "stat": r_stat, "chart": r_chart, "list": r_list, "timeline": r_timeline,
             "compare": r_compare, "quote": r_quote}


# ------------------------------------------------------------------ stock footage
class Stock:
    def __init__(self, cfg):
        self.cfg = cfg
        self.pexels = os.environ.get(cfg.get("stock.pexels_api_key_env", "PEXELS_API_KEY"), "")
        self.pixabay = os.environ.get(cfg.get("stock.pixabay_api_key_env", "PIXABAY_API_KEY"), "")
        self.cache = cfg.work_dir / "stock_cache"
        self.cache.mkdir(parents=True, exist_ok=True)
        self.used: set[str] = set()

    def _download(self, url: str, key: str) -> Path:
        out = self.cache / f"{key}.mp4"
        if out.exists() and out.stat().st_size > 10_000:
            return out
        with requests.get(url, stream=True, timeout=120) as r:
            r.raise_for_status()
            tmp = out.with_suffix(".part")
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(1 << 16):
                    f.write(chunk)
            tmp.replace(out)
        return out

    def _pexels(self, query: str, min_sec: float, portrait: bool) -> tuple[Path, dict] | None:
        if not self.pexels:
            return None
        r = requests.get("https://api.pexels.com/videos/search", headers={"Authorization": self.pexels},
                         params={"query": query, "per_page": 15, "orientation": "portrait" if portrait else "landscape",
                                 "size": "medium"}, timeout=30)
        r.raise_for_status()
        vids = r.json().get("videos", [])
        random.shuffle(vids)
        for vd in sorted(vids, key=lambda x: x.get("duration", 0) < min_sec):
            key = f"pexels_{vd['id']}"
            if key in self.used:
                continue
            files = [f for f in vd.get("video_files", []) if f.get("file_type") == "video/mp4" and f.get("width")]
            files = [f for f in files if 1080 <= max(f["width"], f["height"]) <= 2560] or files
            if not files:
                continue
            best = min(files, key=lambda f: abs(max(f["width"], f["height"]) - 1920))
            path = self._download(best["link"], key)
            self.used.add(key)
            return path, {"source": "Pexels", "url": vd.get("url"), "author": (vd.get("user") or {}).get("name"),
                          "license": "Pexels License"}
        return None

    def _pixabay(self, query: str, min_sec: float) -> tuple[Path, dict] | None:
        if not self.pixabay:
            return None
        r = requests.get("https://pixabay.com/api/videos/", params={"key": self.pixabay, "q": query, "per_page": 15,
                                                                    "safesearch": "true"}, timeout=30)
        r.raise_for_status()
        for hit in r.json().get("hits", []):
            key = f"pixabay_{hit['id']}"
            if key in self.used:
                continue
            vids = hit.get("videos", {})
            f = vids.get("large") if vids.get("large", {}).get("url") else vids.get("medium")
            if not f or not f.get("url"):
                continue
            path = self._download(f["url"], key)
            self.used.add(key)
            return path, {"source": "Pixabay", "url": hit.get("pageURL"), "author": hit.get("user"),
                          "license": "Pixabay Content License"}
        return None

    def find(self, query: str, min_sec: float, portrait: bool = False) -> tuple[Path, dict] | None:
        for fn in (lambda: self._pexels(query, min_sec, portrait), lambda: self._pixabay(query, min_sec)):
            try:
                res = fn()
                if res:
                    return res
            except Exception as e:
                log.warning("stock search failed (%s): %s", query, e)
        return None


# ------------------------------------------------------------------ style v2: beats (shot list)
def _norm_len(t: str) -> int:
    return len(re.sub(r"\s+", "", t or ""))


def beat_durations(scene_voice: dict, beats: list[dict]) -> list[float]:
    """Seconds for each beat. A beat's share of the scene = its share of the narration characters, mapped
    through the real sentence timings, so a shot changes close to when its words are spoken."""
    total = float(scene_voice["duration"])
    lens = [max(1, _norm_len(str(b.get("text", "")))) for b in beats]
    if len(beats) <= 1:
        return [total]
    sents = scene_voice.get("sentences") or []
    marks = []  # (cumulative chars, time) at each sentence end
    c = 0
    for snt in sents:
        c += _norm_len(snt.get("text", ""))
        marks.append((c, float(snt.get("end", 0))))
    spoken = marks[-1][0] if marks else sum(lens)
    scale = spoken / sum(lens)

    def time_at(chars: float) -> float:
        prev_c, prev_t = 0, 0.0
        for i, (mc, mt) in enumerate(marks):
            if chars <= mc:
                start = float(sents[i].get("start", prev_t))
                frac = (chars - prev_c) / max(1, mc - prev_c)
                return start + frac * (mt - start)
            prev_c, prev_t = mc, mt
        return marks[-1][1] if marks else total * chars / max(1, spoken)

    cuts, acc = [], 0
    for ln in lens[:-1]:
        acc += ln
        cuts.append(time_at(acc * scale))
    edges = [0.0, *cuts, total]
    durs = [max(0.8, b - a) for a, b in zip(edges, edges[1:])]
    over = sum(durs) - total  # keep the exact scene length (audio sync)
    durs[-1] = max(0.8, durs[-1] - over)
    durs[-1] += total - sum(durs)
    return [round(d, 3) for d in durs]


def render_beat(painter: Painter, images, vis: dict, dur: float, bdir: Path, credits: list,
                memo: dict | None = None) -> dict:
    t = vis.get("type")
    memo = memo if memo is not None else {}
    if t == "image":
        found = images.find(str(vis.get("query", "")), [str(x) for x in (vis.get("alt") or [])][:2])
        if not found and memo.get("last_image"):  # reuse the scene's last photo with a different camera move
            found = (Path(memo["last_image"]), None)
            vis = {**vis, "motion": {"zoom_in": "pan_left", "pan_left": "zoom_out"}.get(memo.get("last_motion"), "zoom_in")}
        if found:
            path, credit = found
            bdir.mkdir(parents=True, exist_ok=True)
            entry = {"mode": "image", "image": str(path), "motion": vis.get("motion") or "zoom_in", "duration": dur}
            if vis.get("caption"):
                caption_overlay(painter, str(vis["caption"]), top=True).save(bdir / "overlay.png")
                entry["overlay"] = "overlay.png"
            if credit:
                credits.append(credit)
            memo.update(last_image=str(path), last_motion=entry["motion"])
            return entry
        if vis.get("caption"):
            vis, t = {"type": "kinetic", "words": vis["caption"], "accent": ""}, "kinetic"
        else:
            vis, t = {"type": "title", "text": memo.get("section", "")}, "title"
    fn = RENDERERS.get(t, r_title)
    try:
        frames = fn(painter, vis, dur)
    except Exception as e:
        log.warning("beat visual failed (%s); using title card", e)
        frames = r_title(painter, {"text": str(vis.get("title") or vis.get("text") or "")}, dur)
    return {"mode": "frames", "frames": save_frames(frames, bdir), "duration": dur, "motion": "push"}


# ------------------------------------------------------------------ style v3: whiteboard
def run_whiteboard(cfg, script: dict, voice: dict, wd: Path, out: Path) -> dict:
    from .. import whiteboard
    from .editor import video_encode_args

    cast = {str(c.get("id")): c for c in script.get("cast") or []}
    fps = int(cfg.get("video.fps", 30))
    from ..lang import currency_symbol
    currency = currency_symbol(cfg)
    result = []
    visual = str(cfg.get("production.visual", "board"))
    art_rep = None
    if visual == "cinema":
        from .. import aiart
        art_rep = aiart.make_shots(cfg, script, wd, log)
        if cfg.get("art.parallax", True):
            from ytauto import depth
            art_rep["depth"] = depth.estimate_all([p for sc in script.get("scenes", [])
                                                   for b in (sc.get("beats") or []) if isinstance(b, dict)
                                                   for p in (b.get("img"), b.get("react_img"))], log)
        log.info("art: %s", art_rep)
    for sc in script["scenes"]:
        sid = sc["id"]
        sv = voice[sid]
        sdir = wd / "visuals" / f"scene_{sid:03d}"
        sdir.mkdir(parents=True, exist_ok=True)
        clip = sdir / "board.mp4"
        if not clip.exists() and visual == "cinema":
            from .. import cinema
            args = dict(encode_args=video_encode_args(cfg), sent_texts=whiteboard.sentence_texts(sv), words=sv.get("words"),
                        size=(1920, 1080), seed=sid, title=str(sc.get("section", "")))
            done = False
            if hf_graphics_on(cfg):
                done = _hf_scene(cfg, sc, sv, sdir, clip, fps, args)
            if not done:
                cinema.render_scene_clip(cfg.fonts_dir, str(cfg.get("look.theme", "paper")), sc.get("beats") or [],
                                         whiteboard.sentence_times(sv), float(sv["duration"]), clip, fps=fps, **args)
        elif not clip.exists() and visual == "motion":
            from .. import motion
            motion.render_scene_clip(cfg.fonts_dir, str(cfg.get("look.theme", "paper")), sc.get("beats") or [],
                                     whiteboard.sentence_times(sv), float(sv["duration"]), clip, fps=fps,
                                     encode_args=video_encode_args(cfg), sent_texts=whiteboard.sentence_texts(sv), words=sv.get("words"),
                                     size=(1920, 1080), seed=sid, title=str(sc.get("section", "")))
        elif not clip.exists():
            whiteboard.render_scene_clip(cfg.fonts_dir, cast, sc.get("board") or [], whiteboard.sentence_times(sv),
                                         float(sv["duration"]), clip, fps=fps, encode_args=video_encode_args(cfg),
                                         currency=currency, sent_texts=whiteboard.sentence_texts(sv),
                                         camera=bool(cfg.get("video.camera_motion", True)))
        result.append({"id": sid, "type": "board", "mode": "clip", "clip": str(clip.relative_to(wd)),
                       "duration": sv["duration"], "dir": str(sdir.relative_to(wd))})
        log.info("scene %d: %d board elements / %d beats, %.1fs", sid, len(sc.get("board") or []),
                 len(sc.get("beats") or []), sv["duration"])
    data = {"scenes": result, "credits": []}
    if art_rep is not None:
        data["art"] = art_rep
    # 17 Dec: the clips (and their .holds.json) are deleted after editing, before the inspector runs; keep the
    # picture holds in the video's folder so the "one picture too long" gate can really check them
    for e in result:
        h = read_json(wd / (e["clip"] + ".holds.json"), None)
        if h:
            e["holds"] = h
    write_json(out, data)
    return data


# ------------------------------------------------------------------ 23 Dec: HyperFrames graphics (mix "B")
def hf_graphics_on(cfg) -> bool:
    import os
    return str(cfg.get("video.graphics", "classic")) == "hyperframes" and bool(os.environ.get("HYPERFRAMES_BIN"))


def _hf_scene(cfg, sc: dict, sv: dict, sdir: Path, clip: Path, fps: int, args: dict) -> bool:
    """Clean clip (pictures + 2.5D camera) from cinema, cards on top from HyperFrames. True = clip written.
    False = caller renders the classic clip (any HyperFrames problem never costs the video)."""
    import shutil as _sh
    from .. import cinema, hf_graphics, whiteboard
    clean = sdir / "clean.mp4"
    try:
        cinema.render_scene_clip(cfg.fonts_dir, str(cfg.get("look.theme", "paper")), sc.get("beats") or [],
                                 whiteboard.sentence_times(sv), float(sv["duration"]), clean, fps=fps,
                                 overlays=False, **args)
        for side in (".holds.json", ".sfx.json"):          # timing sidecars belong to the final clip
            if Path(str(clean) + side).exists():
                _sh.copy(str(clean) + side, str(clip) + side)
        if not hf_graphics.has_cards(sc):
            _sh.move(str(clean), str(clip))
            return True
        folder = sdir / "hf"
        hf_graphics.build(cfg, folder, clean, sc, sv, int(sc["id"]))
        secs = hf_graphics.render_scene(cfg, folder, clip, float(sv["duration"]), args["encode_args"], fps)
        log.info("scene %s: HyperFrames graphics in %.0fs", sc["id"], secs)
        _sh.rmtree(folder, ignore_errors=True)
        clean.unlink(missing_ok=True)
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("scene %s: HyperFrames graphics failed, classic clip instead: %s", sc.get("id"), e)
        for f in (clip, Path(str(clip) + ".holds.json"), Path(str(clip) + ".sfx.json")):
            Path(f).unlink(missing_ok=True)
        return False


# ------------------------------------------------------------------ agent entry
def save_frames(frames: Frames, out_dir: Path) -> list[dict]:
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest, last_hash, idx = [], None, 0
    for img, sec in frames:
        h = hashlib.md5(img.tobytes()).hexdigest()
        if h == last_hash and manifest:
            manifest[-1]["sec"] += sec
            continue
        name = f"f_{idx:04d}.png"
        img.convert("RGB").save(out_dir / name, optimize=False, compress_level=1)
        manifest.append({"file": name, "sec": sec})
        last_hash, idx = h, idx + 1
    return manifest


def run(cfg, db, vid: int) -> dict:
    v = db.get_video(vid)
    wd = cfg.path(v["workdir"])
    out = wd / "visuals.json"
    if out.exists():
        return read_json(out)
    script = read_json(wd / "script.json")
    voice = {s["id"]: s for s in read_json(wd / "voice.json")["scenes"]}
    W, H = int(cfg.get("video.width", 1920)), int(cfg.get("video.height", 1080))
    painter = Painter(cfg, W, H, cfg.get("channel.name", ""))
    if str(cfg.get("production.style", "v1")) == "v3":
        return run_whiteboard(cfg, script, voice, wd, out)
    stock = Stock(cfg)
    images = None
    result, credits = [], []
    for sc in script["scenes"]:
        sid = sc["id"]
        dur = voice[sid]["duration"]
        if sc.get("beats"):
            if images is None:
                from ..images import ImageFinder
                images = ImageFinder(cfg)
            sdir = wd / "visuals" / f"scene_{sid:03d}"
            subs, memo = [], {"section": sc.get("section", "")}
            for bi, (beat, bd) in enumerate(zip(sc["beats"], beat_durations(voice[sid], sc["beats"])), 1):
                bdir = sdir / f"beat_{bi:02d}"
                sub = render_beat(painter, images, beat.get("visual") or {}, bd, bdir, credits, memo)
                sub["dir"] = str(bdir.relative_to(wd))
                sub["type"] = (beat.get("visual") or {}).get("type")
                subs.append(sub)
            result.append({"id": sid, "type": "beats", "mode": "beats", "duration": dur, "beats": subs,
                           "dir": str(sdir.relative_to(wd))})
            log.info("visual scene %d: %d beats (%s)", sid, len(subs), ",".join(str(b["type"]) for b in subs))
            continue
        vis = sc.get("visual") or {"type": "title", "text": sc.get("section", "")}
        sdir = wd / "visuals" / f"scene_{sid:03d}"
        entry = {"id": sid, "type": vis.get("type"), "duration": dur}
        if vis.get("type") == "stock":
            found = stock.find(str(vis.get("query", "")), dur)
            if found:
                path, credit = found
                overlay = caption_overlay(painter, str(vis.get("caption", "")))
                sdir.mkdir(parents=True, exist_ok=True)
                overlay.save(sdir / "overlay.png")
                entry.update({"mode": "stock", "clip": str(path), "overlay": "overlay.png"})
                credits.append(credit)
            else:
                entry.update({"mode": "frames", "frames": save_frames(r_stock_fallback(painter, vis, dur), sdir),
                              "note": "stock unavailable, used text card"})
        else:
            fn = RENDERERS.get(vis.get("type"), r_title)
            try:
                frames = fn(painter, vis, dur)
            except Exception as e:  # never let one bad visual kill the video
                log.warning("scene %d visual failed (%s); using title card", sid, e)
                frames = r_title(painter, {"text": sc.get("section", "")}, dur)
            entry.update({"mode": "frames", "frames": save_frames(frames, sdir)})
        entry["dir"] = str(sdir.relative_to(wd))
        result.append(entry)
        log.info("visual scene %d (%s/%s)", sid, vis.get("type"), entry["mode"])
    uniq = {c.get("url"): c for c in credits}.values()
    data = {"scenes": result, "credits": list(uniq)}
    write_json(out, data)
    return data
