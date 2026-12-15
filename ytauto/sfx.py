"""Sound effects made in code (no samples, so no licence questions): a soft pop when something is drawn, a tick
for words, a small ding for numbers, a low buzz for a red cross, a swish for arrows and a whoosh between scenes.
They sit quietly under the voice, like the small sounds good explainer channels use."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import soundfile as sf

SR = 48000


def _env(n: int, attack: float, decay: float) -> np.ndarray:
    t = np.arange(n) / SR
    a = np.clip(t / max(attack, 1e-4), 0, 1)
    return a * np.exp(-t / max(decay, 1e-4))


def _noise(n: int, seed: int) -> np.ndarray:
    return np.random.default_rng(seed).standard_normal(n).astype(np.float32)


def _lowpass(x: np.ndarray, a: float) -> np.ndarray:
    y = np.empty_like(x)
    acc = 0.0
    for i, v in enumerate(x):  # one-pole filter; sounds are short, so this is fast enough
        acc += a * (v - acc)
        y[i] = acc
    return y


def make(kind: str, seed: int = 0) -> np.ndarray:
    if kind == "pop":
        n = int(0.09 * SR)
        t = np.arange(n) / SR
        f = 700 - 350 * t / t[-1]
        x = np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(n, 0.002, 0.025)
        return 0.55 * x
    if kind == "tick":
        n = int(0.04 * SR)
        x = _lowpass(_noise(n, seed), 0.35) * _env(n, 0.001, 0.008)
        return 0.5 * x / (np.abs(x).max() + 1e-6)
    if kind == "ding":
        n = int(0.6 * SR)
        t = np.arange(n) / SR
        x = (np.sin(2 * np.pi * 1318 * t) + 0.5 * np.sin(2 * np.pi * 1976 * t)) * _env(n, 0.003, 0.18)
        return 0.28 * x
    if kind == "buzz":
        n = int(0.18 * SR)
        t = np.arange(n) / SR
        x = np.sign(np.sin(2 * np.pi * 140 * t)) * _env(n, 0.005, 0.06)
        return 0.18 * _lowpass(x.astype(np.float32), 0.2)
    if kind == "swish":
        n = int(0.22 * SR)
        x = _lowpass(_noise(n, seed), 0.25) * np.hanning(n)
        return 0.22 * x / (np.abs(x).max() + 1e-6)
    if kind == "whoosh":
        n = int(0.42 * SR)
        x = _noise(n, seed)
        out = np.empty_like(x)
        acc = 0.0
        for i, v in enumerate(x):  # filter opens and closes = the air moving past
            a = 0.04 + 0.3 * np.sin(np.pi * i / n)
            acc += a * (v - acc)
            out[i] = acc
        out *= np.hanning(n)
        return 0.32 * out / (np.abs(out).max() + 1e-6)
    if kind == "chaching":
        # 16 Dec: the running total ticks up = a small cash register: two bright pings + a short bell-like ring
        n = int(0.55 * SR)
        t = np.arange(n) / SR
        x = np.zeros(n, dtype=np.float64)
        for t0, f in ((0.0, 2093), (0.07, 2637)):
            m = t >= t0
            tt = t[m] - t0
            x[m] += np.sin(2 * np.pi * f * tt) * np.exp(-tt / 0.06)
        ring = (np.sin(2 * np.pi * 1568 * t) + 0.4 * np.sin(2 * np.pi * 3136 * t)) * _env(n, 0.01, 0.22)
        x = 0.6 * x + 0.5 * ring
        return (0.24 * x / (np.abs(x).max() + 1e-6)).astype(np.float32)
    if kind == "react":
        # a soft low "bloop" under the host's reaction face (not a cartoon boing)
        n = int(0.16 * SR)
        t = np.arange(n) / SR
        f = 320 + 260 * t / t[-1]
        x = np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(n, 0.004, 0.05)
        return (0.30 * x).astype(np.float32)
    return np.zeros(1, dtype=np.float32)


def build_track(scene_clips: list[tuple[Path, float]], total: float, out: Path) -> Path | None:
    """scene_clips: (clip path, scene duration) in order. Reads each clip's .sfx.json, adds a whoosh at every scene
    change, never two sounds within 0.3 s. Returns the wav, or None when nothing to add."""
    track = np.zeros(int((total + 1) * SR), dtype=np.float32)
    cache: dict[str, np.ndarray] = {}
    events: list[tuple[float, str]] = []
    offset = 0.0
    for i, (clip, dur) in enumerate(scene_clips):
        side = Path(str(clip) + ".sfx.json")
        if side.exists():
            try:
                events += [(offset + float(e["t"]), str(e["kind"])) for e in json.loads(side.read_text(encoding="utf-8"))]
            except (ValueError, KeyError, TypeError):
                pass
        if i > 0:
            events.append((max(0.0, offset - 0.18), "whoosh"))
        offset += float(dur)
    if not events:
        return None
    last = -1.0
    for t, kind in sorted(events):
        if t - last < 0.3 or t >= total:
            continue
        last = t
        snd = cache.setdefault(kind, make(kind, seed=len(cache)).astype(np.float32))
        a = int(t * SR)
        b = min(len(track), a + len(snd))
        track[a:b] += snd[: b - a]
    np.clip(track, -0.95, 0.95, out=track)
    sf.write(out, track, SR, subtype="PCM_16")
    return out
