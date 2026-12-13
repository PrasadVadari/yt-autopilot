"""Exact word times from the finished narration (Prasad 13 Dec: a number on screen must appear exactly when the
voice says it, not 2-3 seconds later).

faster-whisper (MIT, runs on CPU) listens to each scene's audio and returns every spoken word with its start time.
The engines then put a beat on the moment its "word" is actually spoken, instead of guessing from the position of
the word in the sentence. If whisper is missing or fails, everything works as before (estimated times)."""
from __future__ import annotations

import re
from pathlib import Path

from .log import get_logger

log = get_logger("wordtime")
_MODEL = None

ONES = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
        "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
        "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
        "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100, "thousand": 1000,
        "million": 10 ** 6, "billion": 10 ** 9}


def norm(w: str) -> str:
    w = str(w).lower().strip()
    w = re.sub(r"[\$€£₹,]", "", w)
    return re.sub(r"[^\w%.]+", "", w).strip(".")


def _model(name: str):
    global _MODEL
    if _MODEL is None:
        from faster_whisper import WhisperModel
        _MODEL = WhisperModel(name, device="cpu", compute_type="int8")
    return _MODEL


def load_16k(wav: Path):
    """Mono float32 at 16 kHz as a numpy array (faster-whisper's own file reader breaks with new PyAV versions)."""
    import wave

    import numpy as np
    with wave.open(str(wav), "rb") as w:
        sr, ch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    dt = {2: np.int16, 4: np.int32}.get(sw, np.int16)
    a = np.frombuffer(raw, dtype=dt).astype(np.float32) / float(np.iinfo(dt).max)
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    if sr != 16000:
        n = int(round(len(a) * 16000 / sr))
        a = np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a).astype(np.float32)
    return a


def transcribe_words(wav: Path, lang: str = "en", model: str = "base.en", prompt: str = "") -> list[dict]:
    """[{"w": word, "s": start, "e": end}] for one audio file (seconds from its start). [] on any failure."""
    try:
        segs, _ = _model(model).transcribe(load_16k(wav), language=lang, word_timestamps=True, beam_size=1,
                                           vad_filter=False, condition_on_previous_text=False)
        # (no initial_prompt: giving whisper the script made it skip most words in the 13 Dec test)
        out = []
        for seg in segs:
            for w in seg.words or []:
                out.append({"w": w.word.strip(), "s": round(float(w.start), 3), "e": round(float(w.end), 3)})
        return out
    except Exception as e:  # never break a video over timing
        log.warning("word timing failed for %s: %s", wav, e)
        return []


TENS = {2: "twenty", 3: "thirty", 4: "forty", 5: "fifty", 6: "sixty", 7: "seventy", 8: "eighty", 9: "ninety"}
SMALL = {v: k for k, v in ONES.items() if v < 20}


def _number_words(value) -> set[str]:
    """How the start of a number may appear in the transcript: 65,854 -> {"65854", "65", "sixty"} (whisper writes
    "$65,854", "65,000" or "sixty-five thousand"); 15 -> {"15", "fifteen"}."""
    out = set()
    try:
        v = abs(float(value))
    except (TypeError, ValueError):
        return out
    out.add(str(int(v)) if v.is_integer() else f"{v:g}")
    lead = str(int(v))
    head = int(lead[: len(lead) - 3 * ((len(lead) - 1) // 3)]) if v >= 1 else 0
    out.add(str(head))
    if head < 20:
        out.add(SMALL.get(head, ""))
    elif head < 100:
        out.add(TENS[head // 10])
    else:
        out.add(SMALL.get(head // 100, ""))       # "one hundred..."
    out.discard("")
    return out


def find_word_time(words: list[dict], target: str, near: float, window: tuple[float, float],
                   number=None) -> float | None:
    """Start time of `target` (or of the beat's number) in the transcript, inside the time window, closest to
    `near` (the estimated time). None if not found."""
    if not words:
        return None
    lo, hi = window
    tnorm = norm(target) if target else ""
    nums = _number_words(number) if number is not None else set()
    cands = []
    for w in words:
        if not (lo - 0.6 <= w["s"] <= hi + 0.6):
            continue
        wn = norm(w["w"])
        if not wn:
            continue
        hit = False
        if tnorm and (wn == tnorm or (len(tnorm) > 3 and (wn.startswith(tnorm) or tnorm.startswith(wn) and len(wn) > 3))):
            hit = True
        if not hit and nums:
            hit = wn in nums or any(wn.startswith(n) for n in nums if len(n) >= 2) or \
                  (wn.replace(".", "").isdigit() and any(wn.startswith(n) for n in nums if n.isdigit()))
        if hit:
            cands.append(w["s"])
    if not cands:
        return None
    return min(cands, key=lambda s: abs(s - near))


def split_by_words(wav, sr: int, parts: list[str], lang: str = "en", model: str = "base.en"):
    """Cut one recording of several sentences exactly between them, using whisper's word times: the last word of
    sentence k and the first word of sentence k+1 are found in the transcript and the cut goes in the gap between
    them. Returns the pieces, or None when the transcript does not match the text well enough (then the caller
    uses the pause-based cut). 13 Dec: pause-based cuts put whole sentences 2-3 s into the wrong scene."""
    import difflib

    import numpy as np
    n = len(parts)
    if n <= 1:
        return [wav]
    try:
        a = np.asarray(wav, dtype=np.float32)
        if sr != 16000:
            m = int(round(len(a) * 16000 / sr))
            a16 = np.interp(np.linspace(0, len(a) - 1, m), np.arange(len(a)), a).astype(np.float32)
        else:
            a16 = a
        segs, _ = _model(model).transcribe(a16, language=lang, word_timestamps=True, beam_size=1,
                                           vad_filter=False, condition_on_previous_text=False)
        got = [(norm(w.word), float(w.start), float(w.end)) for s in segs for w in (s.words or []) if norm(w.word)]
    except Exception as e:
        log.warning("split_by_words: whisper failed (%s)", e)
        return None
    exp = [(norm(w), k) for k, p in enumerate(parts) for w in str(p).split() if norm(w)]
    if not exp or not got:
        return None
    sm = difflib.SequenceMatcher(None, [e[0] for e in exp], [g[0] for g in got], autojunk=False)
    match = {}
    for blk in sm.get_matching_blocks():
        for j in range(blk.size):
            match[blk.a + j] = blk.b + j
    if len(match) < 0.6 * len(exp):
        log.warning("split_by_words: only %d of %d words matched", len(match), len(exp))
        return None
    cuts = []
    for k in range(n - 1):
        last = [i for i, e in enumerate(exp) if e[1] == k and i in match]
        first = [i for i, e in enumerate(exp) if e[1] == k + 1 and i in match]
        if not last and not first:
            return None
        t_end = got[match[last[-1]]][2] if last else None
        t_start = got[match[first[0]]][1] if first else None
        # only trust the anchor if it is really the sentence's edge word (or close to it)
        if last and last[-1] != max(i for i, e in enumerate(exp) if e[1] == k):
            t_end = None if first else t_end
        if first and first[0] != min(i for i, e in enumerate(exp) if e[1] == k + 1):
            t_start = None if last else t_start
        if t_end is not None and t_start is not None:
            cut = (t_end + t_start) / 2 if t_start > t_end else t_start
        else:
            cut = (t_end + 0.12) if t_end is not None else max(0.0, t_start - 0.12)
        if cuts and cut <= cuts[-1] + 0.2:
            return None
        cuts.append(cut)
    bounds = [0] + [int(c * sr) for c in cuts] + [len(wav)]
    if any(b1 - b0 < int(0.2 * sr) for b0, b1 in zip(bounds, bounds[1:])):
        return None
    return [wav[bounds[k]:bounds[k + 1]] for k in range(n)]
