"""Cinema engine (production.visual: cinema, Prasad 13 Dec): a new AI illustration for every sentence (sometimes two),
the camera never stops (slow push-in, pull-out, pans), and one shot dissolves into the next like a film. Numbers,
charts, lists and stamps from the motion engine are drawn over the picture, which dims while they are on screen.

A shot = one beat of the script that has a picture (`beat["img"]`, made by ytauto/aiart.py in the visuals step).
A beat without a picture continues the previous picture with a new camera move. A scene where no picture could be
made at all falls back to the motion engine (dark branded background), so a video never fails because of art."""
from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from . import motion

OVERLAY_TYPES = {"number", "bars", "line", "versus", "list", "stamp"}
MOVES = ("push-in", "pan-right", "pull-out", "pan-left", "rise", "push-in-left")
CLOSE = ("close-left", "close-right", "close-center")
XFADE = 0.5          # dissolve between shots, seconds
# 2.5D camera (15 Dec): needs <picture>_depth.png from ytauto/depth.py; per move: (sideways, zoom, up/down) strength
PARALLAX = True
PAR_SHIFT = 0.022    # near vs far shift over a whole shot, share of the view width
PAR_ZOOM = -0.06     # push-in: near things grow up to 6% more than far things (negative = magnify near)
PAR_MOVES = {"pan-right": (1.0, 0.0, 0.0), "pan-left": (-1.0, 0.0, 0.0), "push-in": (0.35, 1.0, 0.0),
             "push-in-left": (-0.6, 0.8, 0.0), "pull-out": (0.35, -1.0, 0.0), "rise": (0.0, 0.0, -1.0)}
OVER = 1.16          # picture is drawn this much larger than the frame so the camera can move inside it


def _ease(q: float) -> float:
    q = min(1.0, max(0.0, q))
    return 0.5 - 0.5 * math.cos(math.pi * q)


def _camera(move: str, q: float) -> tuple[float, float, float]:
    """zoom (1 = picture fills frame at OVER), x/y offset in -1..1 of the free margin, for progress q 0..1."""
    e = _ease(q)
    if move == "pull-out":
        return 1.12 - 0.12 * e, 0.0, 0.0
    if move == "pan-right":
        return 1.04, -0.9 + 1.8 * e, 0.0
    if move == "pan-left":
        return 1.04, 0.9 - 1.8 * e, 0.0
    if move == "rise":
        return 1.06, 0.0, 0.8 - 1.6 * e
    if move == "push-in-left":
        return 1.0 + 0.12 * e, -0.5 * e, -0.2 * e
    # close-ups of a picture already seen (a film cut to a detail): different part, slow drift
    # (kept in the upper part of the picture: that is where faces are; 14 Dec test cut heads off at -0.15)
    if move == "close-left":
        return 1.4 + 0.08 * e, -0.65 + 0.15 * e, -0.7
    if move == "close-right":
        return 1.4 + 0.08 * e, 0.65 - 0.15 * e, -0.7
    if move == "close-center":
        return 1.45 + 0.08 * e, 0.0, -0.8 + 0.15 * e
    return 1.0 + 0.12 * e, 0.0, 0.0                       # push-in


class Shot:
    def __init__(self, img: Path | None, t0: float, move: str, overlay: dict | None):
        self.img, self.t0, self.t1, self.move, self.overlay = img, t0, t0, move, overlay
        self.src = None                                   # prepared numpy picture (lazy)
        self.beat = None
        self.kind = ""                                    # "", "reaction" or "return" (back after a reaction)


REACT_AFTER = 1.5     # the number card is on screen this long before the host's reaction cuts in
REACT_LEN = 1.5       # how long the reaction face stays
REACT_MIN = 0.9
CARD_MIN = 3.0        # a number card stays at least this long (over the next picture too)


class CinemaScene:
    def __init__(self, fonts_dir, theme_name: str, beats: list[dict], sent_times: list[tuple], duration: float,
                 sent_texts: list[str] | None = None, size=(1920, 1080), seed: int = 0, title: str = "",
                 words: list[dict] | None = None, overlays: bool = True):
        self.overlays = overlays     # 23 Dec: False = clean pictures only; HyperFrames draws the cards on top
        self.w, self.h = size
        self.vertical = self.h > self.w
        self.duration = max(0.5, float(duration))
        # the motion scene gives us beat timing (sentence + word), merging and the overlay drawing code
        self.ms = motion.MotionScene(fonts_dir, theme_name, beats, sent_times, duration, sent_texts, size, seed, title,
                                     words)
        # 14 Dec (Prasad: full-screen numbers look weird in the story): numbers and charts are drawn small, on a
        # glass card in a corner, while the picture keeps playing. The same beats drawn on a small canvas:
        # a single number gets a small card, a chart / list / comparison a bigger one
        self.card_sizes = {
            "small": (int(self.w * (0.30 if not self.vertical else 0.80)), int(self.h * (0.24 if not self.vertical else 0.16))),
            "big": (int(self.w * (0.42 if not self.vertical else 0.86)), int(self.h * (0.40 if not self.vertical else 0.24)))}
        self.card_ms = {k: motion.MotionScene(fonts_dir, theme_name, beats, sent_times, duration, sent_texts, sz,
                                              seed, title, words) for k, sz in self.card_sizes.items()}
        self.shots: list[Shot] = []
        last_img = None
        for i, b in enumerate(self.ms.beats):
            img = b.ev.get("img")
            img = Path(img) if img and Path(img).exists() else None
            if img is None:
                img = last_img                            # keep the picture, new camera move
            last_img = img or last_img
            mv = str(b.ev.get("camera") or "")
            if mv not in MOVES:
                mv = MOVES[(i + seed) % len(MOVES)]
            ov = b if b.type in OVERLAY_TYPES else None
            s = Shot(img, b.t0, mv, b.ev if ov else None)
            s.beat = ov
            s.hook = bool(b.ev.get("hook")) and i > 0
            kind = "small" if b.type in ("number", "stamp") else "big"
            cms = self.card_ms[kind]
            s.card_beat = cms.beats[i] if ov is not None and i < len(cms.beats) else None
            s.card_size = self.card_sizes[kind]
            # lower left first, then upper left: faces are usually in the middle or on the right.
            # 16 Dec: the running total always sits in the same place (top left), so viewers learn to watch it;
            # the other cards then stay bottom left
            if ov is not None and b.ev.get("tally"):
                s.card_side = "top-left"
            elif self._has_tally(beats):
                s.card_side = "bottom-left"
            else:
                s.card_side = ("bottom-left", "top-left")[sum(1 for x in self.shots if x.beat is not None) % 2]
            self.shots.append(s)
        # shots before the first picture borrow it (never an empty screen)
        first = next((s.img for s in self.shots if s.img is not None), None)
        for s in self.shots:
            if s.img is None:
                s.img = first
        for a, b in zip(self.shots, self.shots[1:]):
            a.t1 = b.t0
        if self.shots:
            self.shots[-1].t1 = self.duration
        self._hold_cards()
        self._insert_reactions()
        # shots in a row with the same picture: one camera move over all of them (no cut, no cropped repeat);
        # a long hold pans across the picture so it keeps moving
        k = 0
        while k < len(self.shots):
            j = k
            while j + 1 < len(self.shots) and self.shots[j + 1].img == self.shots[k].img:
                j += 1
            g0, g1, mv = self.shots[k].t0, self.shots[j].t1, self.shots[k].move
            if g1 - g0 > 9 and mv not in ("pan-left", "pan-right"):
                mv = ("pan-right", "pan-left")[(k + seed) % 2]
            for s in self.shots[k:j + 1]:
                s.g0, s.g1, s.move = g0, g1, mv
            k = j + 1
        self.has_art = first is not None
        self._cache: dict[str, np.ndarray] = {}
        self._depth: dict[str, np.ndarray | None] = {}
        hw, hh = self.w // 2, self.h // 2                 # parallax maps are built at half size, then scaled up
        self._grid = np.meshgrid(np.arange(hw, dtype=np.float32) * 2 + 0.5, np.arange(hh, dtype=np.float32) * 2 + 0.5)

    @staticmethod
    def _has_tally(beats) -> bool:
        return any(isinstance(b, dict) and b.get("tally") and b.get("type") == "number" for b in beats or [])

    def holds(self) -> dict:
        """How long one picture stays on screen without a cut (a reaction cut counts as a cut). The inspector fails
        a video where one picture stays too long (16 Dec: the last 1.5 minutes showed one picture)."""
        spans, cur, t0 = [], None, 0.0
        for s in self.shots:
            key = str(s.img)
            if key != cur:
                if cur is not None:
                    spans.append((cur, t0, s.t0))
                cur, t0 = key, s.t0
        if cur is not None:
            spans.append((cur, t0, self.duration))
        if not spans:
            return {"longest": 0.0, "at": 0.0, "first": "", "first_len": 0.0, "last": "", "last_len": 0.0}
        lo = max(spans, key=lambda x: x[2] - x[1])
        return {"longest": round(lo[2] - lo[1], 2), "at": round(lo[1], 2),
                "first": spans[0][0], "first_len": round(spans[0][2] - spans[0][1], 2),
                "last": spans[-1][0], "last_len": round(spans[-1][2] - spans[-1][1], 2)}

    def _hold_cards(self) -> None:
        """16 Dec: a card cut off by the next picture after 1.7 s can't be read. Keep it on screen for at least
        CARD_MIN seconds, over the next picture(s) too, unless another card comes first."""
        for i, s in enumerate(self.shots):
            if s.beat is None or getattr(s, "card_t0", None) is not None:
                continue
            card_t0 = max(s.t0, float(getattr(s.beat, "spoken", s.t0)))
            s.card_t0 = card_t0
            for nxt in self.shots[i + 1:]:
                if nxt.t0 >= card_t0 + CARD_MIN or nxt.beat is not None:
                    break
                nxt.beat, nxt.overlay, nxt.card_t0, nxt.held = s.beat, s.overlay, card_t0, True
                nxt.card_until = max(card_t0 + CARD_MIN, s.t1)   # then it fades away on the new picture
                for k in ("card_beat", "card_size", "card_side"):
                    setattr(nxt, k, getattr(s, k, None))

    def _insert_reactions(self) -> None:
        """16 Dec (Prasad: hold the viewer, not only camera moves): after a big number the host's face reacts for
        ~1.5 s (shock, laugh, raised eyebrow...), like a friend reacting, then the story picture comes back.
        The number card stays on screen through the cut. Needs beat["react_img"] (set by aiart.prepare_beats).
        The room for it runs until the picture really changes (shots that only continue the same picture count)."""
        shots, out, i = self.shots, [], 0
        while i < len(shots):
            s = shots[i]
            ev = s.beat.ev if s.beat is not None and not getattr(s, "held", False) else {}
            rimg = ev.get("react_img")
            rimg = Path(rimg) if rimg and Path(rimg).exists() else None
            j = i + 1
            while j < len(shots) and shots[j].img == s.img and (shots[j].beat is None or getattr(shots[j], "held", False)):
                j += 1                                     # same picture continues (keep beats)
            room_end = shots[j].t0 if j < len(shots) else self.duration
            card_t0 = max(s.t0, float(getattr(s.beat, "spoken", s.t0))) if s.beat is not None else s.t0
            tr = card_t0 + REACT_AFTER
            if rimg is None or s.img is None or room_end - tr < REACT_MIN:
                out.append(s)                              # no reaction (or no room: never squeeze it)
                i += 1
                continue
            end = min(room_end, tr + REACT_LEN)
            if room_end - end < 1.0:
                end = room_end                             # a tiny return shot would flicker: stay on the face
            s.card_t0, s.t1 = card_t0, tr
            r = Shot(rimg, tr, "push-in", s.overlay)
            r.kind, r.t1, r.card_t0 = "reaction", end, card_t0
            for k in ("beat", "card_beat", "card_size", "card_side"):
                setattr(r, k, getattr(s, k, None))
            out += [s, r]
            if end < room_end:                             # back to the story picture, card still on
                back = Shot(s.img, end, "pull-out", s.overlay)
                back.kind, back.t1, back.card_t0 = "return", room_end, card_t0
                for k in ("beat", "card_beat", "card_size", "card_side"):
                    setattr(back, k, getattr(s, k, None))
                out.append(back)
            i = j                                          # the continuation shots are covered by r / back
        self.shots = out

    # ---- pictures
    def _prepared(self, path: Path) -> np.ndarray:
        key = str(path)
        if key not in self._cache:
            if len(self._cache) > 3:
                self._cache.pop(next(iter(self._cache)))
            im = cv2.cvtColor(cv2.imread(key, cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
            if self.vertical:
                im = self._vertical_canvas(im)
            W, H = int(self.w * OVER), int(self.h * OVER)
            s = max(W / im.shape[1], H / im.shape[0])
            im = cv2.resize(im, (round(im.shape[1] * s), round(im.shape[0] * s)), interpolation=cv2.INTER_LANCZOS4)
            if s > 1.3:  # upscaled cartoon: a light unsharp mask keeps the outlines crisp
                blur = cv2.GaussianBlur(im, (0, 0), 1.2)
                im = cv2.addWeighted(im, 1.35, blur, -0.35, 0)
            y, x = (im.shape[0] - H) // 2, (im.shape[1] - W) // 2
            self._cache[key] = np.ascontiguousarray(im[y:y + H, x:x + W])
            self._depth[key] = None
            dp = path.with_name(path.stem + "_depth.png")
            if PARALLAX and not self.vertical and dp.exists():
                d = cv2.imread(str(dp), cv2.IMREAD_GRAYSCALE)
                if d is not None:
                    d = cv2.resize(d, (im.shape[1], im.shape[0]), interpolation=cv2.INTER_LINEAR)
                    self._depth[key] = np.ascontiguousarray(d[y:y + H, x:x + W]).astype(np.float32) / 255.0 - 0.5
        return self._cache[key]

    def _vertical_canvas(self, im: np.ndarray) -> np.ndarray:
        """9:16 from a wide picture: the picture across the middle, a blurred dark copy fills above and below."""
        W, H = self.w, self.h
        bg = cv2.resize(im, (round(im.shape[1] * H / im.shape[0]), H))
        x = (bg.shape[1] - W) // 2
        bg = cv2.GaussianBlur(bg[:, x:x + W], (0, 0), 25)
        bg = cv2.convertScaleAbs(bg, alpha=0.45)
        fh = round(im.shape[0] * W * 1.25 / im.shape[1])
        fg = cv2.resize(im, (round(W * 1.25), fh), interpolation=cv2.INTER_LANCZOS4)
        fx = (fg.shape[1] - W) // 2
        y = int(H * 0.44 - fh / 2)
        bg[max(0, y):y + fh, :] = fg[max(0, -y):max(0, -y) + min(fh, H - max(0, y)), fx:fx + W]
        return bg

    def _shot_frame(self, s: Shot, t: float) -> np.ndarray:
        src = self._prepared(s.img)
        g0, g1 = getattr(s, "g0", s.t0), getattr(s, "g1", s.t1)
        span = max(0.5, g1 - g0 + XFADE)
        q = (t - g0 + XFADE / 2) / span
        z, ox, oy = _camera(s.move, q)
        H, W = src.shape[:2]
        cw, ch = W / OVER / z, H / OVER / z               # source window that maps to the output frame
        cx = W / 2 + ox * (W - cw) / 2
        cy = H / 2 + oy * (H - ch) / 2
        sx = self.w / cw
        dep = self._depth.get(str(s.img))
        if dep is not None:
            return self._parallax(src, dep, s.move, q, cx, cy, cw, sx)
        m = np.float32([[sx, 0, -(cx - cw / 2) * sx], [0, sx, -(cy - ch / 2) * sx]])
        return cv2.warpAffine(src, m, (self.w, self.h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)

    def _parallax(self, src, dep, move, q, cx, cy, cw, sx) -> np.ndarray:
        """2.5D: near things (people) shift / grow a little more than far things while the camera moves."""
        lat, zk, vert = PAR_MOVES.get(move, (0.3, 0.0, 0.0))
        e = _ease(q) - 0.5
        ch = self.h / sx
        U, V = self._grid
        X0 = (cx - cw / 2) + U / sx
        Y0 = (cy - ch / 2) + V / sx
        D = cv2.remap(dep, X0, Y0, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        k = zk * (e + 0.5) * PAR_ZOOM
        X = X0 + D * (lat * e * PAR_SHIFT * cw + k * (X0 - cx))
        Y = Y0 + D * (vert * e * PAR_SHIFT * ch + k * (Y0 - cy))
        X = cv2.resize(X, (self.w, self.h), interpolation=cv2.INTER_LINEAR)
        Y = cv2.resize(Y, (self.w, self.h), interpolation=cv2.INTER_LINEAR)
        return cv2.remap(src, X, Y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)

    def _card(self, s: Shot, lt: float) -> Image.Image:
        """Glass card: dark translucent rounded box, thin light border, soft shadow; the beat drawn inside."""
        cw, ch = getattr(s, "card_size", self.card_sizes["big"])
        pad = max(10, cw // 40)
        card = Image.new("RGBA", (cw + 2 * pad, ch + 2 * pad), (0, 0, 0, 0))
        from PIL import ImageDraw, ImageFilter
        sh = Image.new("RGBA", card.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle([pad, pad + 6, cw + pad, ch + pad + 6], radius=ch // 9,
                                             fill=(0, 0, 0, 120))
        card.alpha_composite(sh.filter(ImageFilter.GaussianBlur(pad // 2 + 2)))
        ImageDraw.Draw(card).rounded_rectangle([pad, pad, cw + pad, ch + pad], radius=ch // 9,
                                               fill=(14, 16, 22, 205), outline=(255, 255, 255, 70), width=2)
        inner = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        b = s.card_beat if s.card_beat is not None else s.beat
        b.draw(inner, lt)
        card.alpha_composite(inner, (pad, pad))
        return card

    def _with_overlay(self, frame: np.ndarray, s: Shot, t: float) -> np.ndarray:
        if s.beat is None or not self.overlays:
            return frame
        # the overlay (number, chart) starts exactly when its word is spoken, even if the shot started earlier
        lt = t - float(getattr(s, "card_t0", None) or max(s.t0, float(getattr(s.beat, "spoken", s.t0))))
        if lt < 0:
            return frame
        e = _ease(min(1.0, lt / 0.35))
        until = getattr(s, "card_until", None)
        if until is not None:                              # a held card fades out after its minimum time
            e *= _ease(min(1.0, max(0.0, (until + 0.35 - t) / 0.35)))
            if e <= 0.001:
                return frame
        if s.kind != "reaction":
            frame = cv2.convertScaleAbs(frame, alpha=1.0 - 0.18 * e)    # the picture stays visible
        card = self._card(s, lt)
        a = card.split()[3].point(lambda v: int(v * e))
        card.putalpha(a)
        m = int(self.w * 0.035)
        if self.vertical:
            x, y = (self.w - card.width) // 2, int(self.h * 0.70)
        elif getattr(s, "card_side", "bottom-left") == "bottom-left":
            x, y = m, self.h - card.height - m
        else:
            x, y = m, m
        y += int((1 - e) * 30)                                              # slides up a little as it appears
        base = Image.fromarray(frame).convert("RGBA")
        base.alpha_composite(card, (max(0, x), max(0, y)))
        return np.asarray(base.convert("RGB"))

    def frame_array(self, t: float) -> np.ndarray:
        if not self.has_art:
            return np.asarray(self.ms.frame(t))
        i = 0
        for k, s in enumerate(self.shots):
            if s.t0 <= t:
                i = k
        cur = self.shots[i]
        out = self._with_overlay(self._shot_frame(cur, t), cur, t)
        if i > 0 and t - cur.t0 < XFADE / 2 and cur.img != self.shots[i - 1].img:
            # dissolve: the previous shot fades out over the first half of the cross-fade window
            prev = self.shots[i - 1]
            a = 0.5 + (t - cur.t0) / XFADE
            old = self._with_overlay(self._shot_frame(prev, t), prev, t)
            out = cv2.addWeighted(out, a, old, 1 - a, 0)
        elif i + 1 < len(self.shots) and self.shots[i + 1].t0 - t < XFADE / 2 \
                and self.shots[i + 1].img != cur.img:
            nxt = self.shots[i + 1]
            a = 0.5 - (nxt.t0 - t) / XFADE
            new = self._shot_frame(nxt, t)
            out = cv2.addWeighted(new, a, out, 1 - a, 0)
        return out

    def frame(self, t: float) -> Image.Image:
        return Image.fromarray(self.frame_array(t))

    def sfx_events(self) -> list[dict]:
        out, seen = [], set()
        for s in self.shots:
            if s.kind == "reaction":
                out.append({"t": round(s.t0, 3), "kind": "react"})
            elif s.beat is None and s.overlay is None and getattr(s, "hook", False):
                out.append({"t": round(s.t0, 3), "kind": "swish"})   # fast hook cuts: a soft swish each
            if s.beat is not None and id(s.beat) not in seen:
                seen.add(id(s.beat))                                   # a card split by a reaction sounds once
                evs = [e for e in s.beat.sfx() if e["kind"] != "swish" and e["t"] < self.duration - 0.2]
                if s.beat.ev.get("tally"):
                    evs = [dict(e, kind="chaching") if e["kind"] == "ding" else e for e in evs]
                out += evs
        return sorted(out, key=lambda e: e["t"])


def render_scene_clip(fonts_dir, theme_name: str, beats: list[dict], sent_times: list[tuple], duration: float,
                      out: Path, fps: int = motion.FPS, encode_args: list[str] | None = None, sent_texts=None,
                      size=(1920, 1080), seed: int = 0, title: str = "", words=None, overlays: bool = True) -> Path:
    sc = CinemaScene(fonts_dir, theme_name, beats, sent_times, duration, sent_texts, size, seed, title, words,
                     overlays=overlays)
    w, h = size
    n = max(1, int(round(sc.duration * fps)))
    enc = encode_args or ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"]
    proc = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
                             "-r", str(fps), "-i", "-", *enc, "-r", str(fps), str(out)], stdin=subprocess.PIPE)
    for i in range(n):
        proc.stdin.write(np.ascontiguousarray(sc.frame_array(i / fps)).tobytes())
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError(f"ffmpeg failed writing {out}")
    if sc.has_art:
        Path(str(out) + ".holds.json").write_text(json.dumps(sc.holds()), encoding="utf-8")
    Path(str(out) + ".sfx.json").write_text(json.dumps(sc.sfx_events() if sc.has_art else sc.ms.sfx_events()),
                                            encoding="utf-8")
    return out
