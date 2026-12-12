"""Whiteboard animation engine (style v3, chosen by Prasad on 5 Dec 2026).

A scene is one board. Claude's script gives, per scene, a list of board events tied to narration
sentences ("at": sentence index). This module lays the elements out, draws them progressively like a
pen on a whiteboard (hand-drawn wobble, a moving marker), animates money flows, stacks and counters,
and writes the scene as a video clip synced to the sentence timings. Everything is drawn by code:
no stock images, no copyright questions.
"""
from __future__ import annotations

import json
import math
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1920, 1080
BG = (250, 249, 244)
INK = (28, 28, 34)
MUTED = (118, 118, 126)
PALETTE = {
    "blue": (84, 140, 210), "green": (70, 165, 100), "red": (214, 72, 62), "orange": (236, 150, 40),
    "yellow": (245, 200, 70), "purple": (140, 100, 190), "grey": (150, 155, 165), "brown": (170, 110, 70),
    "teal": (40, 160, 160), "pink": (226, 120, 150),
}
NOTE_GREEN = (88, 170, 104)
LATIN_FONT = "PatrickHand-Regular.ttf"
LATIN_SCALE = 1.08
CARD = (255, 255, 255)  # inside of speech bubbles

# Channel looks (look.theme in channels/<id>.yaml), so channels of one owner do not share one template.
THEMES = {
    "paper": {},  # Dhande Ki Baat: cream paper, black marker, Patrick Hand
    "blueprint": {  # Launch Ledger: engineer's blueprint - navy board, white chalk, technical hand
        "bg": (20, 42, 78), "ink": (240, 244, 250), "muted": (150, 170, 200), "card": (34, 64, 108),
        "latin_font": "ArchitectsDaughter-Regular.ttf",
        "latin_scale": 1.0,
        "palette": {"blue": (120, 190, 255), "green": (110, 220, 150), "red": (255, 120, 110), "orange": (255, 185, 80),
                    "yellow": (255, 225, 110), "purple": (190, 160, 255), "grey": (170, 185, 205), "brown": (215, 165, 120),
                    "teal": (90, 220, 220), "pink": (255, 160, 200)},
    },
    "ledger": {  # Receipt Math: green ledger paper, dark green-grey ink, brush pen
        "bg": (238, 246, 236), "ink": (30, 52, 40), "muted": (110, 135, 120), "latin_font": "CaveatBrush-Regular.ttf",
        "latin_scale": 1.12,
        "palette": {"green": (40, 150, 80), "red": (200, 60, 50), "blue": (50, 110, 180)},
    },
    "kraft": {  # warm brown kraft paper, dark brown ink
        "bg": (236, 222, 196), "ink": (52, 36, 24), "muted": (130, 110, 90), "card": (250, 242, 226),
        "latin_font": "CaveatBrush-Regular.ttf",
        "latin_scale": 1.12, "palette": {"orange": (210, 120, 30), "brown": (140, 85, 45)},
    },
}
_DEFAULTS = {"bg": BG, "ink": INK, "muted": MUTED, "card": CARD, "latin_font": LATIN_FONT, "latin_scale": LATIN_SCALE,
             "palette": dict(PALETTE)}


def apply_theme(name: str | None) -> str:
    """Sets the board's colours and Latin handwriting for this run (one channel per process)."""
    global BG, INK, MUTED, CARD, LATIN_FONT, LATIN_SCALE
    name = name if name in THEMES else "paper"
    t = {**_DEFAULTS, **THEMES[name]}
    BG, INK, MUTED, CARD = tuple(t["bg"]), tuple(t["ink"]), tuple(t["muted"]), tuple(t["card"])
    LATIN_FONT, LATIN_SCALE = t["latin_font"], float(t["latin_scale"])
    PALETTE.clear()
    PALETTE.update({**_DEFAULTS["palette"], **(THEMES[name].get("palette") or {})})
    return name
DRAW_SEC = 0.9          # how long the pen takes to draw one element
WRITE_CPS = 22          # handwriting speed, characters per second (min 0.5 s, max 1.4 s)

_FONT_CACHE: dict = {}


def _font(fonts_dir: Path, name: str, size: int):
    key = (name, size)
    if key not in _FONT_CACHE:
        _FONT_CACHE[key] = ImageFont.truetype(str(fonts_dir / name), size)
    return _FONT_CACHE[key]


def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def ease(t):
    t = clamp(t)
    return 1 - (1 - t) ** 3


def mix(c1, c2, a):
    return tuple(int(x + (y - x) * a) for x, y in zip(c1, c2))


# ------------------------------------------------------------------ text (mixed fonts)
GLYPH_FIX = {"→": "->", "⟶": "->", "➝": "->", "⇒": "=>", "←": "<-", "↑": "+", "↓": "-", "–": "-", "—": "-",
             "“": '"', "”": '"', "‘": "'", "’": "'", "…": "...", "×": "x"}


_CMAP: set | None = None


def _known_chars() -> set:
    global _CMAP
    if _CMAP is None:
        try:
            from fontTools.ttLib import TTFont
            d = Path(__file__).resolve().parents[1] / "assets" / "fonts"
            _CMAP = set(TTFont(str(d / "Kalam-Bold.ttf")).getBestCmap()) | set(TTFont(str(d / "PatrickHand-Regular.ttf")).getBestCmap())
        except Exception:
            _CMAP = set()
    return _CMAP


def clean_text(text: str) -> str:
    """Handwriting fonts lack some symbols (they would show as boxes): map them to plain text or drop them."""
    import unicodedata
    t = str(text)
    for a, b in GLYPH_FIX.items():
        t = t.replace(a, b)
    known = _known_chars()
    if not known:
        return t
    out = []
    for ch in t:
        if ord(ch) in known or ch.isspace():
            out.append(ch)
            continue
        alt = unicodedata.normalize("NFKD", ch).replace("\u2044", "/")  # ⅔ -> 2/3
        out.append("".join(c for c in alt if ord(c) in known))
    return "".join(out)


_LATIN = re.compile(r"[0-9A-Za-z.,:%+\-/()&'\"!?#@ ]+")


class Hand:
    """Handwritten text: digits and Latin in Patrick Hand (clear '1'), Devanagari and ₹ in Kalam."""

    def __init__(self, fonts_dir: Path):
        self.dir = fonts_dir

    def _runs(self, text: str):
        text = clean_text(text)
        runs, pos = [], 0
        for m in _LATIN.finditer(text):
            if m.start() > pos:
                runs.append((text[pos:m.start()], "deva"))
            runs.append((m.group(), "latin"))
            pos = m.end()
        if pos < len(text):
            runs.append((text[pos:], "deva"))
        # spaces next to Devanagari stay in the Devanagari run for natural spacing
        return [(r, k) for r, k in runs if r]

    def font(self, kind: str, size: int):
        if kind == "latin":
            return _font(self.dir, LATIN_FONT, int(size * LATIN_SCALE))
        return _font(self.dir, "Kalam-Bold.ttf", size)

    def width(self, text: str, size: int) -> float:
        return sum(self.font(k, size).getlength(r) for r, k in self._runs(text))

    def wrap(self, text: str, size: int, max_w: float, max_lines: int = 3) -> list[str]:
        words, lines, cur = clean_text(text).split(), [], ""
        for w in words:
            t = (cur + " " + w).strip()
            if self.width(t, size) <= max_w or not cur:
                cur = t
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        return lines[:max_lines]

    def draw(self, d: ImageDraw.ImageDraw, cx: float, cy: float, text: str, size: int, color, stroke=0):
        """Centered single line."""
        text = clean_text(text)
        x = cx - self.width(text, size) / 2
        base = cy + size * 0.32
        for r, k in self._runs(text):
            f = self.font(k, size)
            sw = 1 if k == "latin" else 0  # Patrick Hand has no bold: a 1-px stroke thickens it
            d.text((x, base), r, font=f, fill=color, anchor="ls", stroke_width=max(sw, stroke),
                   stroke_fill=color if not stroke else BG)
            x += f.getlength(r)


# ------------------------------------------------------------------ geometry helpers
def circle_pts(cx, cy, r, n=36, start=-math.pi / 2):
    return [(cx + r * math.cos(start + 2 * math.pi * i / n), cy + r * math.sin(start + 2 * math.pi * i / n)) for i in range(n + 1)]


def ellipse_pts(cx, cy, rx, ry, n=36):
    return [(cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n)) for i in range(n + 1)]


def rect_pts(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]


def arc_pts(cx, cy, r, a0, a1, n=12):
    return [(cx + r * math.cos(a0 + (a1 - a0) * i / n), cy + r * math.sin(a0 + (a1 - a0) * i / n)) for i in range(n + 1)]


def wobble(pts, seed, amp: float | None = None):
    """Hand-drawn jitter; small shapes (eyes, dots) get less so they stay clean."""
    if amp is None:
        amp = min(2.3, path_len(pts) / 60) if len(pts) > 1 else 0
    return [(x + amp * math.sin(seed * 7.1 + i * 0.45), y + amp * math.cos(seed * 3.3 + i * 0.4)) for i, (x, y) in enumerate(pts)]


def path_len(pts):
    return sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))


def partial(pts, p):
    if p >= 1:
        return pts
    total = path_len(pts) * p
    out = [pts[0]]
    for a, b in zip(pts, pts[1:]):
        L = math.dist(a, b)
        if total >= L:
            out.append(b)
            total -= L
        else:
            f = total / L if L else 0
            out.append((a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f))
            break
    return out


# A doodle = list of strokes; stroke = (points, fill or None, width, color or None). Local coordinates:
# origin at the bottom centre, y grows upwards (negative screen y), size about 220 x 220.
def _r(x0, y0, x1, y1, fill=None, w=5, c=None):
    return (rect_pts(x0, -y0, x1, -y1), fill, w, c)


def _poly(pts, fill=None, w=5, c=None, closed=True):
    p = [(x, -y) for x, y in pts]
    if closed:
        p = p + [p[0]]
    return (p, fill, w, c)


def _circ(cx, cy, r, fill=None, w=5, c=None):
    return ([(x, -y) for x, y in circle_pts(cx, cy, r)], fill, w, c)


def _line(pts, w=5, c=None):
    return ([(x, -y) for x, y in pts], None, w, c)


def doodle(kind: str, color) -> list:
    k = kind.lower()
    light = mix(color, (255, 255, 255), 0.45)
    if k in ("building", "flat", "apartment", "office"):
        s = [_r(-80, 0, 80, 230, fill=light)]
        for row in range(5):
            for col in range(3):
                x = -60 + col * 42
                y = 25 + row * 42
                s.append(_r(x, y, x + 28, y + 28, fill=(255, 240, 170), w=3))
        return s
    if k in ("house", "home"):
        return [_r(-80, 0, 80, 110, fill=light), _poly([(-100, 105), (0, 185), (100, 105)], fill=color),
                _r(-20, 0, 20, 60, fill=(150, 100, 70), w=4), _r(35, 55, 65, 85, fill=(255, 240, 170), w=3)]
    if k == "bank":
        s = [_poly([(-110, 150), (0, 215), (110, 150)], fill=color), _r(-115, 0, 115, 20, fill=color)]
        for i in range(4):
            x = -90 + i * 55
            s.append(_r(x, 20, x + 25, 145, fill=light, w=4))
        return s
    if k in ("shop", "store", "kirana"):
        s = [_r(-100, 0, 100, 120, fill=light), _r(-30, 0, 30, 70, fill=(150, 100, 70), w=4)]
        for i in range(5):
            x0 = -110 + i * 44
            s.append(_poly([(x0, 120), (x0 + 44, 120), (x0 + 44, 160), (x0, 160)], fill=color if i % 2 == 0 else (255, 255, 255), w=4))
        return s
    if k == "factory":
        return [_r(-110, 0, 110, 100, fill=light), _poly([(-110, 100), (-70, 140), (-70, 100), (-30, 140), (-30, 100), (10, 140), (10, 100)], fill=color),
                _r(50, 100, 80, 200, fill=(150, 150, 150), w=4), _line([(65, 210), (80, 230), (60, 250)], w=4, c=MUTED)]
    if k == "hospital":
        return [_r(-90, 0, 90, 170, fill=(255, 255, 255)), _r(-18, 95, 18, 155, fill=(214, 72, 62), w=3), _r(-40, 113, 40, 137, fill=(214, 72, 62), w=3),
                _r(-20, 0, 20, 55, fill=light, w=4)]
    if k == "school":
        return [_r(-100, 0, 100, 120, fill=light), _poly([(-115, 118), (0, 175), (115, 118)], fill=color), _circ(0, 140, 14, fill=(255, 255, 255), w=3),
                _r(-20, 0, 20, 60, fill=(150, 100, 70), w=4)]
    if k == "car":
        return [_poly([(-120, 30), (-110, 75), (-55, 80), (-30, 120), (45, 120), (75, 80), (120, 70), (125, 30)], fill=color),
                _poly([(-22, 85), (-5, 112), (35, 112), (55, 85)], fill=(220, 235, 250), w=3), _circ(-65, 30, 26, fill=INK), _circ(70, 30, 26, fill=INK)]
    if k in ("scooter", "bike", "delivery"):
        return [_circ(-70, 28, 28, fill=INK), _circ(75, 28, 28, fill=INK), _poly([(-70, 40), (-20, 80), (60, 80), (80, 40)], fill=color),
                _line([(60, 80), (55, 140), (85, 140)], w=6), _r(-60, 85, -10, 135, fill=(245, 200, 70), w=4)]
    if k == "truck":
        return [_r(-120, 30, 40, 150, fill=light), _poly([(40, 30), (40, 120), (90, 120), (120, 80), (120, 30)], fill=color),
                _circ(-70, 30, 25, fill=INK), _circ(80, 30, 25, fill=INK)]
    if k in ("phone", "app", "mobile"):
        return [_r(-55, 0, 55, 200, fill=INK), _r(-45, 20, 45, 180, fill=light, w=3), _circ(0, 10, 5, fill=(255, 255, 255), w=2)]
    if k == "laptop":
        return [_r(-90, 30, 90, 150, fill=INK), _r(-80, 40, 80, 140, fill=light, w=3), _poly([(-115, 0), (115, 0), (95, 30), (-95, 30)], fill=(190, 190, 195))]
    if k in ("cart", "trolley", "shopping"):
        return [_line([(-120, 160), (-90, 160), (-60, 40), (90, 40)], w=7), _poly([(-80, 140), (110, 140), (90, 70), (-65, 70)], fill=light),
                _circ(-45, 15, 15, fill=INK), _circ(75, 15, 15, fill=INK)]
    if k in ("bag", "shopping_bag"):
        return [_poly([(-80, 0), (80, 0), (70, 140), (-70, 140)], fill=color), _line(arc_pts(0, 140, 35, 0, math.pi), w=6)]
    if k in ("coins", "coin"):
        s = []
        for i in range(4):
            s.append(([(x, -y) for x, y in ellipse_pts(0, 18 + i * 26, 70, 18)], (245, 200, 70), 4, None))
        return s
    if k in ("notes", "cash", "money"):
        s = []
        for i in range(5):
            s.append(_r(-100, i * 22, 100, i * 22 + 60, fill=NOTE_GREEN, w=4))
        return s
    if k in ("money_bag", "moneybag", "profit"):
        return [_poly([(-90, 20), (90, 20), (75, 120), (30, 150), (-30, 150), (-75, 120)], fill=(210, 170, 90)),
                _poly([(-30, 150), (30, 150), (45, 185), (-45, 185)], fill=(210, 170, 90), w=4)]
    if k == "bricks":
        s = []
        for r in range(3):
            for c in range(3 - (r % 2)):
                x = -100 + c * 68 + (34 if r % 2 else 0)
                s.append(_r(x, r * 40, x + 64, r * 40 + 36, fill=(200, 110, 70), w=4))
        return s
    if k in ("land", "plot", "zameen"):
        return [_poly([(-140, 10), (-90, 60), (0, 70), (90, 55), (150, 65), (160, 20), (100, -10), (-100, -5)], fill=(150, 200, 110)),
                _line([(-60, 30), (-60, 90)], w=5, c=(120, 90, 60)), _poly([(-60, 90), (-10, 80), (-60, 70)], fill=(214, 72, 62), w=3)]
    if k in ("tree", "plant"):
        return [_r(-12, 0, 12, 80, fill=(150, 100, 70), w=4), _circ(0, 130, 65, fill=(110, 180, 100))]
    if k in ("calendar", "date"):
        return [_r(-80, 0, 80, 160, fill=(255, 255, 255)), _r(-80, 120, 80, 160, fill=(214, 72, 62)), _line([(-45, 175), (-45, 145)], w=6),
                _line([(45, 175), (45, 145)], w=6)] + [_r(-60 + (i % 4) * 32, 20 + (i // 4) * 32, -38 + (i % 4) * 32, 42 + (i // 4) * 32, w=2) for i in range(12)]
    if k in ("clock", "time"):
        return [_circ(0, 100, 95, fill=(255, 255, 255)), _line([(0, 100), (0, 160)], w=7), _line([(0, 100), (45, 100)], w=7)]
    if k in ("lock", "safe", "security"):
        return [_r(-75, 0, 75, 120, fill=color), _line(arc_pts(0, 120, 50, math.pi, 0), w=10), _circ(0, 60, 12, fill=INK, w=3)]
    if k in ("chart_up", "growth", "up"):
        return [_line([(-120, 200), (-120, 0), (130, 0)], w=5), _line([(-100, 30), (-40, 80), (10, 60), (110, 170)], w=9, c=(70, 165, 100)),
                _poly([(110, 170), (80, 165), (105, 140)], fill=(70, 165, 100), w=3)]
    if k in ("chart_down", "fall", "down", "loss"):
        return [_line([(-120, 200), (-120, 0), (130, 0)], w=5), _line([(-100, 170), (-40, 110), (10, 130), (110, 30)], w=9, c=(214, 72, 62)),
                _poly([(110, 30), (85, 50), (110, 60)], fill=(214, 72, 62), w=3)]
    if k in ("document", "paper", "bill", "receipt", "contract", "loan_paper"):
        s = [_poly([(-70, 0), (70, 0), (70, 150), (40, 190), (-70, 190)], fill=(255, 255, 255))]
        for i in range(5):
            s.append(_line([(-45, 150 - i * 25), (45, 150 - i * 25)], w=3, c=MUTED))
        return s
    if k in ("gift", "offer", "discount"):
        return [_r(-80, 0, 80, 110, fill=color), _r(-90, 110, 90, 145, fill=color), _r(-12, 0, 12, 145, fill=(245, 200, 70), w=3),
                _line([(0, 145), (-40, 185), (-10, 150)], w=5), _line([(0, 145), (40, 185), (10, 150)], w=5)]
    if k in ("plate", "food", "thali"):
        return [([(x, -y) for x, y in ellipse_pts(0, 40, 120, 40)], (255, 255, 255), 5, None), _circ(-40, 55, 22, fill=(236, 150, 40), w=3),
                _circ(20, 55, 22, fill=(214, 72, 62), w=3), _circ(60, 48, 16, fill=(110, 180, 100), w=3)]
    if k in ("fuel", "petrol", "petrol_pump"):
        return [_r(-60, 0, 60, 170, fill=color), _r(-40, 110, 40, 150, fill=(255, 255, 255), w=3), _line([(60, 120), (95, 110), (95, 40)], w=7)]
    if k in ("plane", "flight"):
        return [_poly([(-130, 80), (120, 100), (140, 90), (120, 75), (-120, 60)], fill=(255, 255, 255)), _poly([(-10, 85), (40, 150), (60, 150), (40, 82)], fill=color),
                _poly([(-110, 72), (-125, 120), (-105, 120), (-90, 75)], fill=color)]
    if k in ("gold", "jewellery"):
        return [_poly([(-90, 0), (90, 0), (60, 60), (-60, 60)], fill=(245, 200, 70)), _poly([(-50, 60), (50, 60), (30, 110), (-30, 110)], fill=(245, 200, 70))]
    if k in ("government", "parliament", "rbi"):
        s = [_poly([(-120, 140), (0, 200), (120, 140)], fill=(255, 255, 255)), _r(-125, 0, 125, 20, fill=color)]
        for i in range(6):
            x = -105 + i * 40
            s.append(_r(x, 20, x + 18, 138, fill=(255, 255, 255), w=4))
        return s
    if k in ("rocket", "launch"):
        return [_poly([(-30, 30), (30, 30), (30, 190), (0, 250), (-30, 190)], fill=(255, 255, 255)),
                _circ(0, 165, 14, fill=(150, 200, 235), w=3), _poly([(-30, 30), (-60, 0), (-30, 90)], fill=color),
                _poly([(30, 30), (60, 0), (30, 90)], fill=color), _poly([(-18, 30), (0, -30), (18, 30)], fill=(245, 160, 50), w=3)]
    if k in ("satellite", "starlink"):
        return [_r(-25, 70, 25, 130, fill=(200, 200, 205)), _r(-140, 85, -40, 115, fill=(90, 130, 200), w=3),
                _r(40, 85, 140, 115, fill=(90, 130, 200), w=3), _line([(-40, 100), (-25, 100)], w=4), _line([(25, 100), (40, 100)], w=4),
                _line([(0, 130), (0, 165)], w=4), _circ(0, 172, 9, fill=color, w=3)]
    if k in ("planet", "mars", "moon", "earth"):
        fill = {"mars": (214, 110, 70), "moon": (210, 210, 215), "earth": (110, 160, 220)}.get(k, color)
        s = [_circ(0, 100, 85, fill=fill)]
        if k == "earth":
            s.append(_poly([(-40, 130), (0, 150), (20, 110), (-20, 90)], fill=(110, 180, 100), w=3))
        elif k in ("moon", "mars"):
            s += [_circ(-30, 120, 14, w=3, c=MUTED), _circ(25, 70, 10, w=3, c=MUTED)]
        else:
            s.append(([(x, -y) for x, y in ellipse_pts(0, 100, 140, 28)], None, 5, None))
        return s
    if k in ("telescope",):
        return [_poly([(-90, 120), (60, 190), (75, 160), (-75, 92)], fill=color), _line([(-10, 140), (-50, 0)], w=6), _line([(-10, 140), (30, 0)], w=6)]
    if k in ("credit_card", "card", "debit_card"):
        return [_r(-110, 20, 110, 160, fill=color), _r(-110, 110, 110, 135, fill=INK, w=3), _r(-85, 45, -40, 80, fill=(245, 200, 70), w=3)]
    if k in ("piggy_bank", "savings"):
        return [([(x, -y) for x, y in ellipse_pts(0, 90, 100, 70)], (240, 170, 190), 5, None), _circ(95, 100, 22, fill=(240, 170, 190), w=4),
                _r(-60, 0, -35, 30, fill=(240, 170, 190), w=4), _r(35, 0, 60, 30, fill=(240, 170, 190), w=4), _r(-20, 155, 20, 162, fill=INK, w=3)]
    if k in ("wallet", "purse"):
        return [_r(-100, 0, 100, 130, fill=(150, 100, 70)), _r(30, 45, 110, 90, fill=(120, 80, 55), w=4), _circ(55, 67, 8, fill=(245, 200, 70), w=3),
                _r(-80, 125, 60, 150, fill=NOTE_GREEN, w=3)]
    if k in ("question", "?"):
        return []
    # default: a labelled box
    return [_r(-90, 0, 90, 130, fill=light)]


def person_strokes(color, mood: str = "neutral", hat: bool = False) -> list:
    skin = (236, 196, 160)
    face = (40, 32, 30)  # eyes and mouth stay dark on every board colour
    s = [_poly([(-60, 0), (60, 0), (60, 95), (35, 125), (-35, 125), (-60, 95)], fill=color),
         _circ(0, 170, 40, fill=skin, c=face)]
    s += [_circ(-14, 178, 3, fill=face, w=4, c=face), _circ(14, 178, 3, fill=face, w=4, c=face)]
    if mood == "happy":
        s.append(([(x, -y) for x, y in arc_pts(0, 166, 16, math.pi * 1.15, math.pi * 1.85)], None, 4, face))
    elif mood in ("worried", "sad"):
        s.append(([(x, -y) for x, y in arc_pts(0, 145, 16, math.pi * 0.2, math.pi * 0.8)], None, 4, face))
    elif mood in ("shocked", "surprised"):
        s.append(_circ(0, 155, 8, fill=face, w=3, c=face))
    else:
        s.append(_line([(-12, 156), (12, 156)], w=4, c=face))
    if hat:
        s.append(_poly([(-48, 192), (-40, 222), (0, 232), (40, 222), (48, 192)], fill=(245, 200, 70)))
    return s


# ------------------------------------------------------------------ board elements
class El:
    def __init__(self, ev: dict, t0: float):
        self.ev = ev
        self.type = ev.get("type")
        self.id = ev.get("id")
        self.t0 = t0
        self.x = self.y = 0.0
        self.scale = 1.0
        self.strokes: list = []  # screen coordinates after layout
        self.label = None
        self.seed = (hash(str(ev)) % 1000) / 10.0
        self.bbox = (0, 0, 0, 0)

    def place(self, strokes, x, y, scale):
        self.x, self.y, self.scale = x, y, scale
        out = []
        for i, (pts, fill, w, c) in enumerate(strokes):
            sp = [(x + px * scale, y + py * scale) for px, py in pts]
            out.append((wobble(sp, self.seed + i), fill, max(2, int(w * min(1.0, scale + 0.15))), c))
        self.strokes = out
        xs = [p[0] for s in out for p in s[0]] or [x]
        ys = [p[1] for s in out for p in s[0]] or [y]
        self.bbox = (min(xs), min(ys), max(xs), max(ys))


def _parse_num(v) -> float:
    try:
        return float(str(v).replace(",", "").strip())
    except ValueError:
        return 0.0


def fmt_value(v: float, unit: str = "", prefix: str = "₹") -> str:
    u = (unit or "").strip()
    num = f"{v:,.0f}" if abs(v) >= 10 or float(v).is_integer() else f"{v:,.1f}"
    if u == "%":
        return f"{num}%"
    if prefix and prefix in u:  # unit "₹/महीना" already carries the symbol: no "₹3,138 ₹/महीना"
        prefix = ""
    if prefix == "$" and u in ("K", "M", "B", "T"):  # US style: $67M
        return f"${num}{u}"
    return f"{prefix}{num}{(' ' + u) if u else ''}"


class Board:
    """Lays out one scene and draws any moment of it."""

    SLOTS = {"left": 400, "center": 960, "right": 1520, "left2": 680, "right2": 1240}
    ORDER = ["left", "right", "center", "left2", "right2"]

    def __init__(self, fonts_dir: Path, cast: dict, events: list[dict], sent_times: list[tuple], duration: float,
                 currency: str = "₹", sent_texts: list[str] | None = None):
        self.currency = currency
        self.hand = Hand(fonts_dir)
        self.cast = cast
        self.duration = duration
        self.els: list[El] = []
        self.by_id: dict[str, El] = {}
        n = max(1, len(sent_times))
        for ev in events:
            at = int(clamp(_parse_num(ev.get("at", 0)), 0, n - 1))
            t0 = sent_times[at][0] + float(ev.get("delay", 0) or 0)
            word = str(ev.get("word") or "").strip().lower()
            if word and sent_texts and at < len(sent_texts) and not ev.get("delay"):
                # appear when the word is spoken: position of the word in the sentence, at the speaking rate
                txt = str(sent_texts[at] or "").lower()
                pos = txt.find(word)
                if pos < 0:
                    pos = txt.find(word.split()[0]) if word.split() else -1
                if pos > 0 and len(txt) > 0:
                    s0, s1 = sent_times[at]
                    t0 = max(s0, s0 + (s1 - s0) * pos / len(txt) - 0.15)

            self.els.append(El(ev, t0))
        self.els.sort(key=lambda e: e.t0)
        self.sent_times = sent_times
        # never an empty board: whatever is drawn first starts right away, even if its word comes later
        drawn = [e for e in self.els if e.type not in ("arrow", "circle", "cross", "flow")] or self.els
        if drawn:
            first = min(drawn, key=lambda e: e.t0)
            start = sent_times[0][0] if sent_times else 0.0
            if first.t0 > start + 0.4:
                first.t0 = start + 0.2
        self._layout()

    # ---------------------------------------------------------------- layout
    def _layout(self):
        has_chart = any(e.type in ("stack", "compare") for e in self.els)
        has_top = any(e.type in ("counter", "text", "bubble") for e in self.els)
        # no chart and nothing above: bring the row up and draw bigger, so the board never looks empty
        row_y = 560 if has_chart else (880 if has_top else 840)
        row_scale = 0.75 if has_chart else (1.3 if has_top else 1.5)
        used: set[str] = set()
        stacks = [e for e in self.els if e.type == "stack"]
        # slots above the bar chart / comparison stay free, so drawings and their labels never sit on the bars
        if stacks:
            n_st = len(stacks)
            gap_st = min(360, 1400 / n_st)
            span = (960 - gap_st * (n_st - 1) / 2 - 180, 960 + gap_st * (n_st - 1) / 2 + 180)
        elif any(e.type == "compare" for e in self.els):
            span = (520, 1460)
        else:
            span = None
        if span:
            blocked = {k for k, x in self.SLOTS.items() if span[0] <= x <= span[1]}
            if len(blocked) < len(self.SLOTS):
                used |= blocked
        for e in self.els:
            t = e.type
            if t in ("person", "object"):
                pos = str(e.ev.get("pos") or "").lower()
                if pos not in self.SLOTS or pos in used:
                    pos = next((p for p in self.ORDER if p not in used), "center")
                used.add(pos)
                x = self.SLOTS[pos]
                if t == "person":
                    who = self.cast.get(e.ev.get("who"), {})
                    col = PALETTE.get(str(who.get("color", "blue")), PALETTE["blue"])
                    st = person_strokes(col, str(e.ev.get("mood", "neutral")), bool(who.get("hat") or e.ev.get("hat")))
                    e.label = e.ev.get("label") or who.get("name") or ""
                    e.place(st, x, row_y, 1.25 * row_scale)
                else:
                    col = PALETTE.get(str(e.ev.get("color", "blue")), PALETTE["blue"])
                    e.place(doodle(str(e.ev.get("kind", "box")), col), x, row_y, 1.15 * row_scale)
                    e.label = e.ev.get("label") or ""
                    if e.ev.get("value") not in (None, ""):
                        e.label = (e.label + " " + str(e.ev["value"])).strip()
            if e.id:
                self.by_id[str(e.id)] = e
        # stacks: a hand-drawn bar chart along the bottom
        if stacks:
            mx = max([_parse_num(s.ev.get("value")) for s in stacks] + [1e-9])
            n = len(stacks)
            gap = min(360, 1400 / n)
            x0 = 960 - gap * (n - 1) / 2
            for i, s in enumerate(stacks):
                s.x, s.y = x0 + i * gap, 930
                s.val = _parse_num(s.ev.get("value"))
                s.h = 300 * s.val / mx if mx > 0 else 0
                s.bw = min(170, gap * 0.55)
                s.bbox = (s.x - s.bw / 2, s.y - s.h, s.x + s.bw / 2, s.y)
                if s.id:
                    self.by_id[str(s.id)] = s
        has_row = any(e.type in ("person", "object") for e in self.els)
        top = 120
        for e in self.els:  # stack text/counters in the free band above the drawings, in order of appearance
            if e.type == "counter":
                e.ty = top + 95
                top += 215
            elif e.type == "text":
                big = str(e.ev.get("size", "normal")) == "big"
                h = 140 if big else 95
                pos = str(e.ev.get("pos", "top"))
                if not has_row and not has_chart and pos in ("center", "bottom"):
                    e.ty = {"center": 520, "bottom": 880}[pos]
                else:
                    e.ty = top + h / 2
                    top += h + 20
        for e in self.els:
            if e.type == "compare":
                L, R = e.ev.get("left") or {}, e.ev.get("right") or {}
                lv, rv = _parse_num(L.get("value")), _parse_num(R.get("value"))
                mx = max(lv, rv, 1e-9)
                e.bars = [(700, lv, L.get("label", ""), PALETTE["grey"]), (1220, rv, R.get("label", ""), PALETTE["red"])]
                e.mx = mx

    # ---------------------------------------------------------------- drawing
    def _p(self, e: El, t: float, dur: float = DRAW_SEC) -> float:
        return clamp((t - e.t0) / dur)

    def _strokes(self, d, e: El, p: float, pen: list):
        total = sum(path_len(s[0]) for s in e.strokes) or 1
        done = total * clamp(p / 0.85)
        for pts, fill, w, c in e.strokes:
            L = path_len(pts)
            if done <= 0:
                break
            q = clamp(done / L) if L else 1
            if fill is not None and p > 0.85 and len(pts) > 2:
                d.polygon(pts, fill=mix(BG, fill, clamp((p - 0.85) / 0.15)))
            seg = partial(pts, q)
            if len(seg) > 1:
                d.line(seg, fill=c or INK, width=w, joint="curve")
            if q < 1:
                pen.append(seg[-1])
            done -= L
        if fill_pass := (p >= 1):
            for pts, fill, w, c in e.strokes:  # redraw outlines on top of fills
                if fill is not None and len(pts) > 2:
                    d.line(pts, fill=c or INK, width=w, joint="curve")
        return fill_pass

    def _write(self, img, cx, cy, text, size, color, p, max_w=600, lines=2):
        if p <= 0 or not text:
            return
        rows = self.hand.wrap(text, size, max_w, lines)
        n_words = len(clean_text(str(text)).split())
        floor = int(size * 0.6)
        while len(" ".join(rows).split()) < n_words and size > floor:  # shrink instead of cutting words off
            size = max(floor, int(size * 0.9))
            rows = self.hand.wrap(text, size, max_w, lines)
        if getattr(self, "_boxes", None) is not None:  # inspection: where every text lands on the board
            bw = max(self.hand.width(r, size) for r in rows)
            lh = size * 1.15
            top = cy - lh * (len(rows) - 1) / 2 - size * 0.55
            self._boxes.append({"text": str(text), "box": (cx - bw / 2, top, cx + bw / 2, top + lh * len(rows)),
                                "cut": len(" ".join(rows).split()) < len(clean_text(str(text)).split())})
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        lh = size * 1.15
        y0 = cy - lh * (len(rows) - 1) / 2
        for i, r in enumerate(rows):
            self.hand.draw(ld, cx, y0 + i * lh, r, size, color)
        if p < 1:  # reveal left to right like handwriting
            bw = max(self.hand.width(r, size) for r in rows)
            cut = int(cx - bw / 2 + bw * p)
            layer.paste((0, 0, 0, 0), (max(0, cut), 0, W, H))
        img.alpha_composite(layer)

    def _wtime(self, text) -> float:
        return clamp(len(str(text)) / WRITE_CPS, 0.5, 1.4)

    def _note(self, d, cx, cy, sc=1.0, a=1.0, rot=0.0):
        w, h = 80 * sc, 42 * sc
        pts = [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]
        c, s = math.cos(rot), math.sin(rot)
        pts = [(cx + x * c - y * s, cy + x * s + y * c) for x, y in pts]
        d.polygon(pts, fill=mix(BG, NOTE_GREEN, a), outline=mix(BG, INK, a))
        d.line(pts + [pts[0]], fill=mix(BG, INK, a), width=3)

    def _center_of(self, ref) -> tuple | None:
        e = self.by_id.get(str(ref)) if ref is not None else None
        if not e:
            return None
        x0, y0, x1, y1 = e.bbox
        return ((x0 + x1) / 2, (y0 + y1) / 2)

    def inspect(self) -> list[str]:
        """Problems a viewer would see on the fully drawn board: text cut off, text off the screen, or two
        texts on top of each other. Used by the inspector before upload."""
        self._boxes = []
        try:
            self.render(max(e.t0 for e in self.els) + 3.0 if self.els else 0.0)
            boxes = self._boxes
        finally:
            self._boxes = None
        problems = []
        for b in boxes:
            x0, y0, x1, y1 = b["box"]
            if b["cut"]:
                problems.append(f"text cut (too long for its space): {b['text']!r}")
            if x0 < 10 or y0 < 10 or x1 > W - 10 or y1 > H - 10:
                problems.append(f"text goes off the screen: {b['text']!r}")
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, c = boxes[i]["box"], boxes[j]["box"]
                ix = min(a[2], c[2]) - max(a[0], c[0])
                iy = min(a[3], c[3]) - max(a[1], c[1])
                if ix > 0 and iy > 0:
                    small = min((a[2] - a[0]) * (a[3] - a[1]), (c[2] - c[0]) * (c[3] - c[1])) or 1
                    if ix * iy / small > 0.12 and boxes[i]["text"] != boxes[j]["text"]:
                        problems.append(f"texts overlap: {boxes[i]['text']!r} / {boxes[j]['text']!r}")
        return problems

    def render(self, t: float) -> Image.Image:
        img = Image.new("RGBA", (W, H), BG + (255,))
        d = ImageDraw.Draw(img)
        pen: list = []
        for e in self.els:
            if t < e.t0:
                continue
            ty = e.type
            p = self._p(e, t)
            if ty in ("person", "object"):
                self._strokes(d, e, p, pen)
                if e.label:
                    lp = clamp((t - e.t0 - DRAW_SEC * 0.6) / self._wtime(e.label))
                    self._write(img, e.x, e.y + 55 * max(e.scale, 0.7), e.label, int(46 if e.scale > 0.9 else 38), INK, lp, max_w=420)
                    d = ImageDraw.Draw(img)
            elif ty == "stack":
                grow = ease(clamp((t - e.t0) / 1.2))
                h = e.h * grow
                col = PALETTE.get(str(e.ev.get("color", "green")), PALETTE["green"])
                x0, x1 = e.x - e.bw / 2, e.x + e.bw / 2
                if h > 2:
                    pts = wobble(rect_pts(x0, e.y - h, x1, e.y), e.seed)
                    d.polygon(pts, fill=mix(BG, col, 0.75))
                    for yy in range(int(e.y - 14), int(e.y - h), -24):
                        d.line([(x0 + 4, yy), (x1 - 4, yy)], fill=mix(col, INK, 0.25), width=2)
                    d.line(pts, fill=INK, width=5, joint="curve")
                unit = str(e.ev.get("unit", ""))
                prefix = "" if unit == "%" else str(e.ev.get("prefix", self.currency))
                self._write(img, e.x, e.y - h - 45, fmt_value(e.val * grow, unit, prefix), 52, INK, clamp((t - e.t0) / 0.4))
                self._write(img, e.x, e.y + 60, str(e.ev.get("label", "")), 38, INK,
                            clamp((t - e.t0 - 0.3) / self._wtime(e.ev.get("label", ""))), max_w=e.bw + 160)
                d = ImageDraw.Draw(img)
            elif ty == "compare":
                grow = ease(clamp((t - e.t0) / 1.3))
                unit = str(e.ev.get("unit", ""))
                cmp_prefix = e.ev.get("prefix", self.currency)
                for x, v, lab, col in e.bars:
                    h = 420 * v / e.mx * grow
                    pts = wobble(rect_pts(x - 90, 900 - h, x + 90, 900), e.seed + x)
                    if h > 2:
                        d.polygon(pts, fill=mix(BG, col, 0.75))
                        d.line(pts, fill=INK, width=5, joint="curve")
                    self._write(img, x, 900 - h - 45, fmt_value(v * grow, unit, "" if unit == "%" else str(cmp_prefix)), 56, INK, clamp((t - e.t0) / 0.4))
                    self._write(img, x, 960, str(lab), 42, INK, clamp((t - e.t0 - 0.3) / self._wtime(lab)), max_w=440)
                    d = ImageDraw.Draw(img)
            elif ty == "flow":
                a, b = self._center_of(e.ev.get("from")), self._center_of(e.ev.get("to"))
                if a and b:
                    ap = clamp((t - e.t0) / 0.4)
                    n = 7
                    below = any(x.type == "arrow" for x in self.els)  # keep clear of an arrow drawn above
                    mx_, my_ = (a[0] + b[0]) / 2, min(a[1], b[1]) - 230
                    band = [getattr(x, "ty", 0) + (70 if x.type == "counter" else 55)
                            for x in self.els if x.type in ("counter", "text") and getattr(x, "ty", 0)]
                    if band and my_ < max(band) + 45:  # label must not sit on the numbers in the top band:
                        my_ = max(band) + 45           # move it down and send the notes under the label
                        below = True
                    for k in range(n):
                        q = ((t - e.t0) * 0.55 + k / n) % 1 * 0.9
                        x = a[0] + (b[0] - a[0]) * q
                        y = a[1] + (b[1] - a[1]) * q + (110 if below else -140) * math.sin(math.pi * q / 0.9)
                        fade = 1 if q < 0.7 else max(0.0, (0.9 - q) / 0.2)
                        self._note(d, x, y, 0.9, a=ap * fade, rot=q * 2.5)
                    if e.ev.get("label"):
                        self._write(img, mx_, my_, str(e.ev["label"]), 46, PALETTE["green"], clamp((t - e.t0) / self._wtime(e.ev["label"])))
                        d = ImageDraw.Draw(img)
            elif ty == "arrow":
                a, b = self._center_of(e.ev.get("from")), self._center_of(e.ev.get("to"))
                if a and b:
                    ang = math.atan2(b[1] - a[1], b[0] - a[0])
                    a2 = (a[0] + 130 * math.cos(ang), a[1] + 130 * math.sin(ang) - 60)
                    b2 = (b[0] - 130 * math.cos(ang), b[1] - 130 * math.sin(ang) - 60)
                    pts = wobble([a2, ((a2[0] + b2[0]) / 2, (a2[1] + b2[1]) / 2 - 40), b2], e.seed)
                    seg = partial(pts, p)
                    col = PALETTE.get(str(e.ev.get("color", "blue")), PALETTE["blue"])
                    d.line(seg, fill=col, width=8, joint="curve")
                    if p >= 1:
                        ang2 = math.atan2(pts[-1][1] - pts[-2][1], pts[-1][0] - pts[-2][0])
                        tip = pts[-1]
                        d.polygon([(tip[0] + 18 * math.cos(ang2), tip[1] + 18 * math.sin(ang2)),
                                   (tip[0] + 22 * math.cos(ang2 + 2.5), tip[1] + 22 * math.sin(ang2 + 2.5)),
                                   (tip[0] + 22 * math.cos(ang2 - 2.5), tip[1] + 22 * math.sin(ang2 - 2.5))], fill=col)
                    else:
                        pen.append(seg[-1])
                    if e.ev.get("label"):
                        mid = pts[1]
                        self._write(img, mid[0], mid[1] - 50, str(e.ev["label"]), 46, col, clamp((t - e.t0 - 0.4) / self._wtime(e.ev["label"])))
                        d = ImageDraw.Draw(img)
            elif ty == "bubble":
                c = self._center_of(e.ev.get("who") or e.ev.get("target"))
                bx, by = (c[0] + 150, c[1] - 330) if c else (960, 300)
                bx = clamp(bx, 260, W - 260)
                by = clamp(by, 170, H - 300)
                rows = self.hand.wrap(str(e.ev.get("text", "")), 40, 300, 3)
                r = max(120, 26 + max(self.hand.width(x, 40) for x in rows) / 2) if rows else 120
                pts = wobble([(bx + r * 1.15 * math.cos(2 * math.pi * i / 40), by + r * 0.8 * math.sin(2 * math.pi * i / 40)) for i in range(41)], e.seed)
                seg = partial(pts, clamp(p / 0.7))
                if p > 0.7:
                    d.polygon(pts, fill=CARD)
                if len(seg) > 1:
                    d.line(seg, fill=INK, width=4, joint="curve")
                if c and p > 0.7:
                    for k, rr in enumerate((16, 10)):
                        cx_ = bx + (c[0] - bx) * (0.55 + 0.2 * k)
                        cy_ = by + r * 0.8 + 30 + k * 40
                        d.ellipse([cx_ - rr, cy_ - rr, cx_ + rr, cy_ + rr], fill=CARD, outline=INK, width=3)
                self._write(img, bx, by, str(e.ev.get("text", "")), 40, INK, clamp((t - e.t0 - 0.5) / self._wtime(e.ev.get("text", ""))), max_w=300, lines=3)
                d = ImageDraw.Draw(img)
            elif ty == "counter":
                span = max(1.5, self._sentence_end(e) - e.t0)
                q = ease(clamp((t - e.t0) / span))
                v0, v1 = _parse_num(e.ev.get("from", 0)), _parse_num(e.ev.get("to", 0))
                unit = str(e.ev.get("unit", ""))
                prefix = "" if unit == "%" else str(e.ev.get("prefix", self.currency))
                col = PALETTE.get(str(e.ev.get("color", "red")), PALETTE["red"])
                ytop = getattr(e, "ty", 300)
                if e.ev.get("years"):
                    ys = e.ev["years"]
                    try:
                        yv = int(_parse_num(ys[0]) + (_parse_num(ys[1]) - _parse_num(ys[0])) * q)
                        self._write(img, 960, ytop - 95, str(yv), 54, MUTED, 1)
                    except Exception:
                        pass
                lab = str(e.ev.get("label", ""))
                txt = (lab + ": " if lab else "") + fmt_value(v0 + (v1 - v0) * q, unit, prefix)
                self._write(img, 960, ytop, txt, 92, col, clamp((t - e.t0) / 0.3), max_w=1500, lines=1)
                d = ImageDraw.Draw(img)
            elif ty == "text":
                big = str(e.ev.get("size", "normal")) == "big"
                y = getattr(e, "ty", 150)
                col = PALETTE.get(str(e.ev.get("color", "")), INK)
                txt = str(e.ev.get("text", ""))
                self._write(img, 960, y, txt, 110 if big else 66, col, clamp((t - e.t0) / self._wtime(txt)), max_w=1600, lines=2)
                d = ImageDraw.Draw(img)
            elif ty == "cross":
                c = self.by_id.get(str(e.ev.get("target")))
                if c:
                    x0, y0, x1, y1 = c.bbox
                    l1 = partial([(x0 - 10, y0 - 10), (x1 + 10, y1 + 10)], clamp(p * 2))
                    l2 = partial([(x1 + 10, y0 - 10), (x0 - 10, y1 + 10)], clamp(p * 2 - 1))
                    for seg in (l1, l2):
                        if len(seg) > 1:
                            d.line(seg, fill=PALETTE["red"], width=12)
            elif ty == "circle":  # highlight ring around an element (and its value label)
                c = self.by_id.get(str(e.ev.get("target")))
                if c:
                    x0, y0, x1, y1 = c.bbox
                    if c.type == "stack":
                        y0 -= 85
                    cx_, cy_ = (x0 + x1) / 2, (y0 + y1) / 2
                    pts = wobble([(cx_ + ((x1 - x0) / 2 + 40) * math.cos(2 * math.pi * i / 40), cy_ + ((y1 - y0) / 2 + 40) * math.sin(2 * math.pi * i / 40)) for i in range(42)], e.seed)
                    seg = partial(pts, p)
                    if len(seg) > 1:
                        d.line(seg, fill=PALETTE["red"], width=7, joint="curve")
        if pen:
            self._marker(d, pen[-1])
        return img.convert("RGB")

    def _sentence_end(self, e: El) -> float:
        for s0, s1 in self.sent_times:
            if s0 <= e.t0 + 0.01 < s1 + 0.4:
                return s1
        return e.t0 + 2.0

    def _marker(self, d, tip):
        x, y = tip
        body = [(x + 8, y - 8), (x + 95, y - 95), (x + 115, y - 75), (x + 28, y + 12)]
        d.polygon(body, fill=(40, 40, 46))
        d.polygon([(x, y), (x + 8, y - 8), (x + 28, y + 12)], fill=INK)
        d.polygon([(x + 70, y - 70), (x + 95, y - 95), (x + 115, y - 75), (x + 90, y - 50)], fill=PALETTE["blue"])


# ------------------------------------------------------------------ scene clip
SFX_KIND = {"person": "pop", "object": "pop", "text": "tick", "bubble": "tick", "counter": "ding", "stack": "ding",
            "compare": "ding", "cross": "buzz", "arrow": "swish", "circle": "swish"}


def camera_path(board, duration: float):
    """A gentle camera that drifts toward what is being drawn: (time, centre x, centre y, zoom) keyframes.
    Numbers get a small punch-in. The last second pulls back so the whole board is seen before the wipe."""
    keys = [(0.0, W / 2, H / 2, 1.0)]
    for e in board.els:
        if e.type in ("arrow", "circle", "cross"):
            continue
        x0, y0, x1, y1 = e.bbox
        cx, cy = ((x0 + x1) / 2, (y0 + y1) / 2) if x1 > x0 else (e.x, e.y)
        if not (cx or cy):
            continue
        z = 1.15 if e.type in ("counter", "stack", "compare") else 1.08
        # move only part of the way, so the rest of the board stays in view
        tx, ty = W / 2 + (cx - W / 2) * 0.45, H / 2 + (cy - H / 2) * 0.45
        if len(keys) > 1 and e.t0 - keys[-1][0] < 0.5:  # elements close together: one move
            keys[-1] = (keys[-1][0], tx, ty, max(keys[-1][3], z))
        else:
            keys.append((e.t0, tx, ty, z))
    if duration > 3:
        keys.append((max(keys[-1][0] + 0.8, duration - 1.3), W / 2, H / 2, 1.0))
    return keys


def camera_at(keys, t: float, move: float = 0.8):
    cx, cy, z = keys[0][1], keys[0][2], keys[0][3]
    for k in keys[1:]:
        if t < k[0]:
            break
        q = ease(clamp((t - k[0]) / move))
        cx, cy, z = cx + (k[1] - cx) * q, cy + (k[2] - cy) * q, z + (k[3] - z) * q
    return cx, cy, z


def render_scene_clip(fonts_dir: Path, cast: dict, events: list[dict], sent_times: list[tuple], duration: float,
                      out: Path, fps: int = 30, encode_args: list[str] | None = None, wipe: bool = True,
                      currency: str = "₹", sent_texts: list[str] | None = None, camera: bool = True) -> Path:
    board = Board(fonts_dir, cast, events, sent_times, duration, currency, sent_texts)
    n = max(1, int(round(duration * fps)))
    enc = encode_args or ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"]
    proc = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                             "-r", str(fps), "-i", "-", *enc, "-r", str(fps), str(out)], stdin=subprocess.PIPE)
    keys = camera_path(board, duration) if camera else [(0.0, W / 2, H / 2, 1.0)]
    for i in range(n):
        t = i / fps
        img = board.render(t)
        cx, cy, z = camera_at(keys, t)
        z *= 1 + 0.02 * (t / max(duration, 0.1))  # slow push-in keeps the board alive
        if z > 1.001:
            cw, ch = W / z, H / z
            x0 = clamp(cx - cw / 2, 0, W - cw)
            y0 = clamp(cy - ch / 2, 0, H - ch)
            img = img.resize((W, H), Image.BILINEAR, box=(x0, y0, x0 + cw, y0 + ch))
        if wipe and t > duration - 0.3:  # eraser wipe into the next board
            q = (t - (duration - 0.3)) / 0.3
            ImageDraw.Draw(img).rectangle([0, 0, int(W * q), H], fill=BG)
        proc.stdin.write(img.tobytes())
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError(f"ffmpeg failed writing {out}")
    # when each element appears, for the sound effects track (editor)
    sfx = [{"t": round(e.t0, 3), "kind": SFX_KIND[e.type]} for e in board.els if e.type in SFX_KIND and e.t0 < duration - 0.2]
    Path(str(out) + ".sfx.json").write_text(json.dumps(sfx), encoding="utf-8")
    return out


def sentence_texts(scene_voice: dict) -> list[str]:
    return [str(s.get("text", "")) for s in scene_voice.get("sentences") or []]


def sentence_times(scene_voice: dict, n_events_max: int = 0) -> list[tuple]:
    sents = scene_voice.get("sentences") or []
    if not sents:
        return [(0.0, float(scene_voice.get("duration", 1)))]
    return [(float(s.get("start", 0)), float(s.get("end", 0))) for s in sents]
