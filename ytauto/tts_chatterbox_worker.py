"""Chatterbox Multilingual (MIT) voice worker. Runs in its own Python environment (torch + chatterbox-tts +
faster-whisper), because its packages conflict with the main pipeline. No imports from ytauto.

    python tts_chatterbox_worker.py job.json

job.json: {"out_dir": "...", "language": "hi", "items": [{"id": "s0001", "text": "..."}],
           "params": {"exaggeration": 0.5, "cfg_weight": 0.5, "temperature": 0.7}, "attempts": 3,
           "asr_model": "small", "min_similarity": 0.80}

For every sentence: generate, transcribe with Whisper, compare with the text. A take that misses words
(Chatterbox sometimes stops early) or babbles past the end is generated again with another seed; the best take
is kept. The kept take is cut at Whisper's first/last word (removes stray sounds before/after the speech) and
written as <id>.wav (24 kHz mono 16-bit). report.json lists every take's score.
"""
from __future__ import annotations

import difflib
import json
import re
import sys
import time
import unicodedata
from pathlib import Path

import numpy as np
import soundfile as sf

SR = 24000
_KEEP = re.compile(r"[\w]", re.UNICODE)


def norm(text: str) -> str:
    text = unicodedata.normalize("NFC", text or "").lower()
    # nukta forms and chandrabindu/anusvara are often written either way: compare without them
    text = text.replace("़", "").replace("ँ", "ं")
    return "".join(ch for ch in text if _KEEP.match(ch) and ch != "_")


def similarity(a: str, b: str) -> float:
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def tts_text(text: str, language: str) -> str:
    """Chatterbox adds "." when a sentence does not end with . ! ? , - and does not know "।"."""
    t = " ".join(text.split())
    if language == "hi":
        t = t.replace("।", ".")
    return t


def cut_to_words(wav: np.ndarray, words: list, pad_start: float = 0.06, pad_end: float = 0.18) -> np.ndarray:
    if not words:
        return wav
    s = max(0, int((words[0][0] - pad_start) * SR))
    e = min(len(wav), int((words[-1][1] + pad_end) * SR))
    if e - s < int(0.3 * SR):
        return wav
    out = wav[s:e].copy()
    n = min(len(out) // 4, int(0.012 * SR))
    if n > 0:  # short fades: no clicks at the cut
        out[:n] *= np.linspace(0, 1, n)
        out[-n:] *= np.linspace(1, 0, n)
    return out


def main(job_path: str) -> int:
    import torch
    from chatterbox.mtl_tts import ChatterboxMultilingualTTS
    from faster_whisper import WhisperModel

    job = json.loads(Path(job_path).read_text(encoding="utf-8"))
    out = Path(job["out_dir"])
    out.mkdir(parents=True, exist_ok=True)
    lang = job.get("language", "hi")
    params = {"exaggeration": 0.5, "cfg_weight": 0.5, "temperature": 0.7, **(job.get("params") or {})}
    attempts = int(job.get("attempts", 3))
    min_sim = float(job.get("min_similarity", 0.80))
    torch.set_num_threads(max(1, int(job.get("threads", 0)) or torch.get_num_threads()))
    t0 = time.time()
    model = ChatterboxMultilingualTTS.from_pretrained(device="cpu")
    asr = WhisperModel(job.get("asr_model", "small"), device="cpu", compute_type="int8")
    print(f"models loaded in {time.time() - t0:.0f}s", flush=True)
    report = []
    for n, item in enumerate(job["items"], 1):
        target = out / f"{item['id']}.wav"
        if target.exists():  # resume after an interrupted run
            continue
        text = item["text"]
        takes = []
        for k in range(attempts):
            torch.manual_seed(1000 * n + k)
            g = time.time()
            wav = model.generate(tts_text(text, lang), language_id=lang, **params).squeeze(0).numpy().astype(np.float32)
            segs, _ = asr.transcribe(wav, language=lang, beam_size=1, word_timestamps=True, vad_filter=False)
            segs = list(segs)
            heard = " ".join(s.text for s in segs)
            words = [(w.start, w.end) for s in segs for w in (s.words or [])]
            sim = similarity(text, heard)
            takes.append({"seed": 1000 * n + k, "similarity": round(sim, 3), "heard": heard.strip(),
                          "seconds": round(len(wav) / SR, 2), "gen_seconds": round(time.time() - g, 1),
                          "_wav": wav, "_words": words})
            if sim >= min_sim:
                break
        best = max(takes, key=lambda x: x["similarity"])
        clean = cut_to_words(best["_wav"], best["_words"])
        peak = float(np.max(np.abs(clean))) or 1.0
        clean = clean * min(1.0, 0.89 / peak)
        sf.write(target, clean, SR, subtype="PCM_16")
        report.append({"id": item["id"], "text": text, "ok": best["similarity"] >= min_sim,
                       "takes": [{k: v for k, v in t.items() if not k.startswith("_")} for t in takes]})
        print(f"[{n}/{len(job['items'])}] {item['id']} sim={best['similarity']:.2f} takes={len(takes)}", flush=True)
        prev = json.loads((out / "report.json").read_text(encoding="utf-8")) if (out / "report.json").exists() else []
        (out / "report.json").write_text(json.dumps(prev + report[-1:], ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"done in {time.time() - t0:.0f}s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
