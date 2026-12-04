"""A calm background pad made from code (no copyright: we generate it ourselves).
Used only when assets/music has no tracks. Real YouTube Audio Library tracks are better and replace it
automatically as soon as they are added to assets/music."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

SR = 44100
# A minor - F - C - G, a common, calm loop (chords are not copyrightable)
CHORDS = [(220.0, 261.63, 329.63), (174.61, 220.0, 261.63), (261.63, 329.63, 392.0), (196.0, 246.94, 293.66)]


def _pad(freqs, seconds: float, rng: np.random.Generator) -> np.ndarray:
    t = np.arange(int(SR * seconds)) / SR
    out = np.zeros_like(t)
    for f in freqs:
        for detune in (-0.6, 0.0, 0.7):  # three slightly detuned voices = soft chorus
            ph = rng.uniform(0, 2 * np.pi)
            out += np.sin(2 * np.pi * (f + detune) * t + ph) + 0.25 * np.sin(2 * np.pi * 2 * (f + detune) * t + ph)
    env = np.minimum(1, t / 1.2) * np.minimum(1, (seconds - t) / 1.2)
    return out * env


def generate(path: Path, minutes: float = 2.0, seed: int = 7) -> Path:
    rng = np.random.default_rng(seed)
    seg = 4.0
    n = int(minutes * 60 / seg)
    parts = [_pad(CHORDS[i % len(CHORDS)], seg + 1.2, rng) for i in range(n)]
    total = np.zeros(int(SR * (seg * n + 1.2)))
    for i, p in enumerate(parts):  # overlap each chord by 1.2 s for smooth changes
        s = int(i * seg * SR)
        total[s:s + len(p)] += p
    k = np.ones(64) / 64  # gentle low-pass
    total = np.convolve(total, k, mode="same")
    total = total / (np.max(np.abs(total)) + 1e-9) * 0.5
    stereo = np.stack([total, np.roll(total, 441)], axis=1).astype(np.float32)
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(path, stereo, SR)
    return path


def ensure_music(cfg) -> None:
    d = cfg.music_dir
    real = [p for p in d.glob("*") if p.suffix.lower() in (".mp3", ".wav", ".m4a", ".ogg") and not p.name.startswith("_gen")]
    if not real and not (d / "_generated_pad.wav").exists():
        generate(d / "_generated_pad.wav")
