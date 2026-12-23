"""Voice-over agent: Kokoro-82M (Apache-2.0, runs offline on CPU) Hindi voices.

To sound less robotic: synthesis is done sentence by sentence with natural pauses, questions get a slightly
livelier speed, numbers become Hindi words, a pronunciation lexicon fixes acronyms, and the final mix is
EQ'd, compressed and loudness-normalised in the editor.
Output per scene: audio/scene_XXX.wav + timings (for exact subtitles).
"""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf

from ..hindi_numbers import numbers_to_hindi
from ..llm import read_json, write_json
from ..log import get_logger

log = get_logger("voice")
SR = 24000
_SENT = re.compile(r"(?<=[।?!.])\s+")


@lru_cache(maxsize=2)
def _kokoro(model_path: str, voices_path: str):
    from kokoro_onnx import Kokoro
    if not Path(model_path).exists() or not Path(voices_path).exists():
        raise FileNotFoundError(f"Kokoro model files missing ({model_path}). Run the setup script again.")
    return Kokoro(model_path, voices_path)


def prepare_text(text: str, lexicon: dict, language: str = "hi") -> str:
    for k, val in sorted(lexicon.items(), key=lambda kv: -len(kv[0])):
        if re.match(r"^\w+$", k):
            text = re.sub(rf"\b{re.escape(k)}\b", val, text)
        else:
            text = text.replace(k, val)
    if language == "hi":
        text = numbers_to_hindi(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in _SENT.split(text) if p.strip()]
    out: list[str] = []
    for p in parts:  # split very long sentences at commas for steadier prosody
        if len(p.split()) > 28 and "," in p:
            chunks = [c.strip() for c in p.split(",") if c.strip()]
            for i, c in enumerate(chunks):
                out.append(c + ("," if i < len(chunks) - 1 else ""))
        else:
            out.append(p)
    return out


class Voice:
    def __init__(self, cfg):
        self.cfg = cfg
        self.voice = cfg.get("voice.voice", "hm_omega")
        self.speed = float(cfg.get("voice.speed", 0.95))
        self.q_speed = float(cfg.get("voice.question_speed", 1.0))
        self.sent_pause = int(cfg.get("voice.sentence_pause_ms", 260)) / 1000
        self.scene_pause = int(cfg.get("voice.scene_pause_ms", 600)) / 1000   # 15 Dec: a calm breath between parts
        self.lexicon = cfg.get("voice.lexicon", {}) or {}
        self.mock = bool(cfg.get("voice.mock", False))
        from ..lang import lang
        self.language = lang(cfg)
        self.kokoro_lang = "en-us" if self.language == "en" else "hi"
        self.engine = str(cfg.get("voice.engine", "kokoro")).lower()
        if self.engine == "chatterbox":
            self.voice = "chatterbox-multilingual"
        if self.engine == "gemini":
            self.gemini_voice = str(cfg.get("voice.gemini_voice", "Charon"))
            self.voice = f"gemini:{self.gemini_voice}"
        self.cache: dict[str, Path] = {}

    # ---------------------------------------------------------------- Chatterbox (Hindi voice "B")
    def sentences_for(self, narration: str) -> list[str]:
        text = prepare_text(narration, self.lexicon, self.language)
        return split_sentences(text) or [text]

    def pregenerate(self, narrations: list[str], cache_dir: Path) -> dict:
        """Chatterbox is slow to load, so every sentence of the video is made in one worker run (own Python
        environment). Very short sentences are spoken together with their neighbour (alone, Chatterbox tends to
        babble after them) and the audio is split back at the pause between them. Returns a report summary."""
        import hashlib
        import subprocess
        if self.mock:
            return {}
        if self.engine == "gemini":
            return self._gemini_pregenerate(narrations, cache_dir)
        if self.engine != "chatterbox":
            return {}
        cache_dir.mkdir(parents=True, exist_ok=True)
        min_words = int(self.cfg.get("voice.chatterbox_min_words", 5))
        units: list[list[str]] = []
        for nar in narrations:
            group: list[str] = []
            sents = self.sentences_for(nar)
            for i, sent in enumerate(sents):
                group.append(sent)
                words = sum(len(x.split()) for x in group)
                if words >= min_words or i == len(sents) - 1:
                    units.append(group)
                    group = []
            if len(units) >= 2 and len(units[-1]) == 1 and len(units[-1][0].split()) < min_words \
                    and units[-2] and units[-2][-1] in sents:  # a short last sentence joins the previous unit
                last = units.pop()
                units[-1] = units[-1] + last
        wanted = [x for nar in narrations for x in self.sentences_for(nar)]
        covered = {x for g in units for x in g}
        missing = [x for x in wanted if x not in covered]
        if missing:  # checked before the long generation starts
            raise RuntimeError(f"voice units lost {len(missing)} sentence(s): {missing[0][:60]}")
        items, seen = [], set()
        for g in units:
            text = " ".join(g)
            uid = "u_" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]
            if uid not in seen:
                seen.add(uid)
                items.append({"id": uid, "text": text, "_parts": g})
        todo = [it for it in items if not (cache_dir / f"{it['id']}.wav").exists()]
        if todo:
            job = {"out_dir": str(cache_dir), "language": self.language,
                   "items": [{"id": it["id"], "text": it["text"]} for it in todo],
                   "params": dict(self.cfg.get("voice.chatterbox_params", {}) or {}),
                   "attempts": int(self.cfg.get("voice.chatterbox_attempts", 3)),
                   "asr_model": str(self.cfg.get("voice.asr_model", "") or "")}
            job_path = cache_dir / "job.json"
            job_path.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
            py = os.environ.get("CHATTERBOX_PYTHON") or str(self.cfg.get("voice.chatterbox_python", "/tmp/cb/bin/python"))
            worker = Path(__file__).resolve().parents[1] / "tts_chatterbox_worker.py"
            log.info("chatterbox: %d speech units to make", len(todo))
            subprocess.run([py, str(worker), str(job_path)], check=True)
        for it in items:  # one wav per sentence, as the rest of the pipeline expects
            wav, sr = sf.read(cache_dir / f"{it['id']}.wav", dtype="float32")
            parts = it["_parts"]
            if len(parts) == 1:
                self.cache[parts[0]] = cache_dir / f"{it['id']}.wav"
                continue
            for k, (sent, piece) in enumerate(zip(parts, split_at_pauses(wav, sr, parts))):
                path = cache_dir / f"{it['id']}_{k}.wav"
                sf.write(path, piece, sr, subtype="PCM_16")
                self.cache[sent] = path
        report = json.loads((cache_dir / "report.json").read_text(encoding="utf-8")) if (cache_dir / "report.json").exists() else []
        weak = [r for r in report if not r.get("ok")]
        return {"sentences": sum(len(it["_parts"]) for it in items), "units": len(items), "weak": len(weak),
                "weak_examples": [{"text": r["text"], "verdict": r["takes"][-1].get("verdict"),
                                   "heard": r.get("heard", "")} for r in weak[:10]]}

    # ---------------------------------------------------------------- Gemini TTS (free tier: 3 calls/min, 10/day)
    def _gemini_call(self, model: str, text: str) -> np.ndarray:
        import base64
        import io
        import requests
        key = os.environ.get("GEMINI_API_KEY", "")
        if not key:
            raise RuntimeError("GEMINI_API_KEY missing")
        # 23 Dec (growth plan): Gemini TTS takes a plain-language delivery note before the text ("Say in a warm,
        # unhurried documentary storyteller voice: ..."); without it every video was read in one flat tone.
        direction = str(self.cfg.get("voice.gemini_direction", "") or "").strip().rstrip(":")
        if direction:
            text = f"{direction}: {text}"
        body = {"contents": [{"parts": [{"text": text}]}],
                "generationConfig": {"responseModalities": ["AUDIO"],
                                     "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self.gemini_voice}}}}}
        r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                          headers={"x-goog-api-key": key, "Content-Type": "application/json"}, json=body, timeout=300)
        if r.status_code == 429:
            raise GeminiQuota(r.text[:300])
        if r.status_code != 200:
            raise RuntimeError(f"Gemini TTS HTTP {r.status_code}: {r.text[:300]}")
        data = base64.b64decode(r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])
        if data[:4] == b"RIFF":
            a, sr = sf.read(io.BytesIO(data), dtype="float32")
        else:
            a, sr = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0, 24000
        if sr != SR:
            raise RuntimeError(f"unexpected Gemini sample rate {sr}")
        return a if a.ndim == 1 else a.mean(axis=1)

    def _gemini_chunk(self, text: str) -> np.ndarray:
        import time
        models = [str(self.cfg.get("voice.gemini_model", "gemini-3.8-flash-tts")),
                  str(self.cfg.get("voice.gemini_fallback_model", "gemini-3.8-flash-lite-tts"))]
        last = None
        for model in models:
            for attempt in range(3):
                try:
                    return self._gemini_call(model, text)
                except GeminiQuota as e:  # per-minute limit: wait; a second 429 = daily limit, try the next model
                    last = e
                    if attempt == 0:
                        time.sleep(65)
                        continue
                    break
                except Exception as e:
                    last = e
                    time.sleep(10)
        raise RuntimeError(f"Gemini TTS failed: {last}")

    def _gemini_pregenerate(self, narrations: list[str], cache_dir: Path) -> dict:
        """Few big requests (the free tier gives only 10 a day): sentences joined with <long pause>, the audio is cut
        back into sentences at the longest pauses and every piece is checked against its text length. Any problem
        -> the WHOLE video falls back to Kokoro (never two voices in one video)."""
        import time
        cache_dir.mkdir(parents=True, exist_ok=True)
        sents: list[str] = []
        for nar in narrations:
            for x in self.sentences_for(nar):
                if x not in sents:
                    sents.append(x)
        max_chars = int(self.cfg.get("voice.gemini_chunk_chars", 1400))
        chunks, cur = [], []
        for x in sents:
            if cur and sum(len(y) for y in cur) + len(x) > max_chars:
                chunks.append(cur)
                cur = []
            cur.append(x)
        if cur:
            chunks.append(cur)
        takes = []                       # (piece files, words per second) per Gemini request
        try:
            english = str(self.cfg.get("channel.language", "hi")).startswith("en") and \
                self.cfg.get("voice.word_timing", True)
            parts = []
            for ci, chunk in enumerate(chunks):
                if ci:
                    time.sleep(21)  # 3 requests per minute
                parts += self._clean_takes(chunk, english, depth=0)
            chunks = [c for c, _ in parts]
            for ci, (chunk, audio) in enumerate(parts):
                pieces = None
                if english:
                    from ..wordtime import split_by_words
                    pieces = split_by_words(audio, SR, chunk,
                                            model=str(self.cfg.get("voice.word_timing_model", "base.en")))
                    log.info("gemini chunk %d: cut by %s", ci, "word times" if pieces else "pauses (fallback)")
                if pieces is None:
                    pieces = split_by_longest_pauses(audio, SR, chunk)
                paths, secs = [], 0.0
                for k, (sent, piece) in enumerate(zip(chunk, pieces)):
                    path = cache_dir / f"g{ci:02d}_{k:03d}.wav"
                    piece = _trim(piece)
                    sf.write(path, piece, SR, subtype="PCM_16")
                    self.cache[sent] = path
                    paths.append(path)
                    secs += len(piece) / SR
                takes.append((paths, sum(len(x.split()) for x in chunk) / max(secs, 0.1)))
            even_pace(takes, log)
            log.info("gemini voice %s: %d sentences in %d requests", self.gemini_voice, len(sents), len(chunks))
            return {"engine": "gemini", "voice": self.gemini_voice, "requests": len(chunks), "sentences": len(sents)}
        except Exception as e:
            log.warning("Gemini voice failed (%s); the whole video uses Kokoro", e)
            self.engine = "kokoro"
            self.voice = str(self.cfg.get("voice.fallback_voice", "hm_psi"))
            self.cache.clear()
            return {"engine": "kokoro (fallback)", "gemini_error": str(e)[:400]}

    def _clean_takes(self, chunk: list[str], english: bool, depth: int) -> list[tuple[list[str], np.ndarray]]:
        """One Gemini recording per chunk. 14-17 Dec: Gemini sometimes reads a passage again and again (the Gym
        video's first chunk came back at 411% and 302% of its words, twice, and was cut in the wrong places).
        Ask once more; if it still repeats, split the chunk in two and record the halves separately (max 2 levels).
        Returns [(sentences, audio)] in order."""
        import time
        audio = self._gemini_chunk(" <long pause> ".join(chunk))
        if not english:
            return [(chunk, audio)]
        from ..wordtime import heard_ratio
        wmodel = str(self.cfg.get("voice.word_timing_model", "base.en"))
        ratio = heard_ratio(audio, SR, chunk, model=wmodel)
        if ratio > 1.2:
            log.warning("gemini: %.0f%% of the words heard (repeated passage) - asking again", ratio * 100)
            time.sleep(21)
            again = self._gemini_chunk(" <long pause> ".join(chunk))
            r2 = heard_ratio(again, SR, chunk, model=wmodel)
            if abs(r2 - 1) < abs(ratio - 1):
                audio, ratio = again, r2
        if ratio > 1.2 and len(chunk) >= 4 and depth < 2:
            half = len(chunk) // 2
            log.warning("gemini: still %.0f%% - recording the chunk in two halves", ratio * 100)
            time.sleep(21)
            first = self._clean_takes(chunk[:half], english, depth + 1)
            time.sleep(21)
            return first + self._clean_takes(chunk[half:], english, depth + 1)
        if ratio > 1.2:
            log.warning("gemini: chunk still at %.0f%% after splitting - the inspector will check it", ratio * 100)
        return [(chunk, audio)]

    def synth(self, sentence: str) -> np.ndarray:
        if self.engine in ("chatterbox", "gemini") and not self.mock:
            path = self.cache.get(sentence)
            if not path or not path.exists():
                raise RuntimeError(f"{self.engine} audio missing for: {sentence[:60]}")
            a, sr = sf.read(path, dtype="float32")
            if sr != SR:
                raise RuntimeError(f"unexpected sample rate {sr}")
            return a if a.ndim == 1 else a.mean(axis=1)
        if self.mock:  # test mode: soft tone, ~0.065s per character
            dur = max(0.6, 0.065 * len(sentence))
            t = np.linspace(0, dur, int(SR * dur), endpoint=False)
            return (0.05 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
        k = _kokoro(str(self.cfg.path(self.cfg.get("voice.model_path"))),
                    str(self.cfg.path(self.cfg.get("voice.voices_path"))))
        speed = self.q_speed if sentence.endswith("?") else self.speed
        samples, sr = k.create(sentence, voice=self.voice, speed=speed, lang=self.kokoro_lang)
        if sr != SR:
            raise RuntimeError(f"unexpected sample rate {sr}")
        return _trim(np.asarray(samples, dtype=np.float32))

    def scene(self, narration: str, out_wav: Path) -> dict:
        text = prepare_text(narration, self.lexicon, self.language)
        sentences = split_sentences(text) or [text]
        orig = split_sentences(re.sub(r"\s+", " ", narration).strip()) or [narration]
        if len(orig) != len(sentences):
            orig = sentences  # fall back to spoken text for subtitles
        pieces, timings, t = [], [], 0.0
        for i, s in enumerate(sentences):
            audio = self.synth(s)
            d = len(audio) / SR
            timings.append({"text": orig[i], "start": round(t, 3), "end": round(t + d, 3)})
            pieces.append(audio)
            pause = self.sent_pause * (1.4 if s.endswith("?") else 1.0)
            if i < len(sentences) - 1:
                pieces.append(np.zeros(int(SR * pause), dtype=np.float32))
                t += d + pause
            else:
                t += d
        pieces.append(np.zeros(int(SR * self.scene_pause), dtype=np.float32))
        t += self.scene_pause
        audio = np.concatenate(pieces)
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        sf.write(out_wav, audio, SR, subtype="PCM_16")
        return {"wav": out_wav.name, "duration": round(len(audio) / SR, 3), "sentences": timings}


class GeminiQuota(RuntimeError):
    pass


def split_by_longest_pauses(wav: np.ndarray, sr: int, parts: list[str], min_gap: float = 0.15) -> list[np.ndarray]:
    """Cuts one recording of len(parts) sentences at its len(parts)-1 longest pauses. Raises when the pieces do not
    match the sentences (a piece far shorter or longer than its share of the text)."""
    n = len(parts)
    if n == 1:
        return [wav]
    hop = int(sr * 0.01)
    frames = len(wav) // hop
    rms = np.sqrt(np.mean(wav[:frames * hop].reshape(frames, hop) ** 2, axis=1) + 1e-12)
    thr = max(0.01, float(np.percentile(rms, 95)) * 0.06)
    silent = rms < thr
    gaps, i = [], 0
    while i < frames:
        if silent[i]:
            j = i
            while j < frames and silent[j]:
                j += 1
            if (j - i) * 0.01 >= min_gap and i > 0 and j < frames:
                gaps.append((j - i, (i + j) // 2))
            i = j
        else:
            i += 1
    if len(gaps) < n - 1:
        raise RuntimeError(f"found {len(gaps)} pauses for {n} sentences")
    cuts = _align_cuts(gaps, parts, frames * 0.01)
    bounds = [0] + [c * hop for c in cuts] + [len(wav)]
    pieces = [wav[bounds[k]:bounds[k + 1]] for k in range(n)]
    total_chars = sum(len(p) for p in parts)
    total_sec = len(wav) / sr
    for p, piece in zip(parts, pieces):
        expect = total_sec * len(p) / total_chars
        got = len(piece) / sr
        if got < max(0.2, expect * 0.25) or got > expect * 4 + 1.5:
            raise RuntimeError(f"piece {got:.1f}s does not fit its sentence (~{expect:.1f}s): {p[:40]}")
    return pieces


def _align_cuts(gaps: list[tuple[int, int]], parts: list[str], total_sec: float) -> list[int]:
    """Pick one pause per sentence boundary: the pauses whose places best match where each boundary should be by
    the share of characters, preferring longer pauses (dynamic programming; cuts stay in order). Choosing just the
    longest pauses failed when the speaker paused longer inside a sentence than between two short ones."""
    n = len(parts)
    total_chars = sum(len(p) for p in parts) or 1
    exp, acc = [], 0
    for p in parts[:-1]:
        acc += len(p)
        exp.append(total_sec * acc / total_chars)
    sigma = max(0.6, 0.3 * total_sec / n)
    cand = sorted((c, ln) for ln, c in gaps)
    m = len(cand)

    def cost(k, j):
        t, ln = cand[j][0] * 0.01, cand[j][1] * 0.01
        return ((t - exp[k]) / sigma) ** 2 - 1.5 * min(ln, 1.0)

    INF = float("inf")
    dp = [[INF] * m for _ in range(n - 1)]
    back = [[-1] * m for _ in range(n - 1)]
    for j in range(m):
        dp[0][j] = cost(0, j)
    for k in range(1, n - 1):
        best, arg = INF, -1
        for j in range(m):
            if j > 0 and dp[k - 1][j - 1] < best:
                best, arg = dp[k - 1][j - 1], j - 1
            if arg >= 0:
                dp[k][j], back[k][j] = best + cost(k, j), arg
    j = min(range(m), key=lambda x: dp[n - 2][x])
    cuts = []
    for k in range(n - 2, -1, -1):
        cuts.append(cand[j][0])
        j = back[k][j]
    return cuts[::-1]


def split_at_pauses(wav: np.ndarray, sr: int, parts: list[str]) -> list[np.ndarray]:
    """Cut audio of several sentences into one piece per sentence: start from the point given by the share of
    characters, then move to the quietest 40 ms within 0.45 s (the pause between the sentences)."""
    total = sum(len(p) for p in parts) or 1
    cuts, acc = [], 0
    win, reach = int(0.04 * sr), int(0.45 * sr)
    for p in parts[:-1]:
        acc += len(p)
        guess = int(len(wav) * acc / total)
        lo, hi = max(win, guess - reach), min(len(wav) - win, guess + reach)
        best, best_e = guess, None
        for c in range(lo, hi, win // 2):
            e = float(np.mean(wav[c - win // 2:c + win // 2] ** 2))
            if best_e is None or e < best_e:
                best, best_e = c, e
        cuts.append(best)
    pieces, prev = [], 0
    for c in cuts + [len(wav)]:
        pieces.append(_trim(wav[prev:c].astype(np.float32), 0.005) if c > prev else np.zeros(int(0.2 * sr), np.float32))
        prev = c
    return pieces


def pace_factors(rates: list[float], lo: float = 0.88, hi: float = 1.12) -> list[float]:
    """Speed factor per Gemini take so every take speaks at the median pace (>1 = faster). Small gaps stay as they
    are; big corrections are capped so the voice never sounds stretched."""
    if len(rates) < 2:
        return [1.0] * len(rates)
    target = float(np.median(rates))
    out = []
    for r in rates:
        f = target / r if r > 0 else 1.0
        out.append(1.0 if abs(f - 1) < 0.04 else min(hi, max(lo, f)))
    return out


def even_pace(takes, log_=None) -> list[float]:
    """15 Dec (Prasad: the joins between parts don't feel smooth): each Gemini request is a separate take, and one
    take spoke 4.0 words/s while the next spoke 2.9. Time-stretch every take (pitch kept, ffmpeg atempo) to one pace."""
    import subprocess
    fs = pace_factors([r for _, r in takes])
    for (paths, rate), f in zip(takes, fs):
        if f == 1.0:
            continue
        for p in paths:
            tmp = p.with_name(p.stem + "_pace.wav")
            r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(p), "-filter:a", f"atempo={f:.3f}",
                                "-ar", str(SR), "-ac", "1", str(tmp)], capture_output=True)
            if r.returncode == 0 and tmp.exists():
                tmp.replace(p)
        (log_ or log).info("voice pace: take at %.2f words/s sped by x%.2f", rate, f)
    return fs


def _trim(a: np.ndarray, thresh: float = 0.01) -> np.ndarray:
    idx = np.where(np.abs(a) > thresh)[0]
    if len(idx) == 0:
        return a
    lo = max(0, idx[0] - int(0.03 * SR))
    hi = min(len(a), idx[-1] + int(0.08 * SR))
    return a[lo:hi]


def run(cfg, db, vid: int) -> dict:
    v = db.get_video(vid)
    wd = cfg.path(v["workdir"])
    out = wd / "voice.json"
    if out.exists():
        return read_json(out)
    script = read_json(wd / "script.json")
    voice = Voice(cfg)
    hooks = [sh["hook_narration"] for sh in script.get("shorts", []) if sh.get("hook_narration")]
    tts_report = voice.pregenerate([sc["narration"] for sc in script["scenes"]] + hooks, wd / "audio" / "tts")
    scenes = []
    # 13 Dec: exact word times (numbers on screen exactly when they are spoken); English for now - whisper's
    # Hindi timing is weaker, and Dhande is paused
    word_timing = bool(cfg.get("voice.word_timing", str(cfg.get("channel.language", "hi")).startswith("en")))
    for sc in script["scenes"]:
        wav = wd / "audio" / f"scene_{sc['id']:03d}.wav"
        info = voice.scene(sc["narration"], wav)
        info["id"] = sc["id"]
        if word_timing:  # exact word times; logged as "timed words" vs words in the narration
            from ..wordtime import transcribe_words
            info["words"] = transcribe_words(wav, lang="en", model=str(cfg.get("voice.word_timing_model", "base.en")),
                                             prompt=sc["narration"])
        scenes.append(info)
        log.info("voice scene %d: %.1fs, %d/%d timed words", sc["id"], info["duration"], len(info.get("words") or []),
                 len(sc["narration"].split()))
    for sh_i, sh in enumerate(script.get("shorts", [])):
        if sh.get("hook_narration"):
            info = voice.scene(sh["hook_narration"], wd / "audio" / f"short_hook_{sh_i + 1}.wav")
            sh["hook_audio"] = info
    write_json(wd / "script.json", script)
    total = sum(s["duration"] for s in scenes)
    result = {"voice": voice.voice, "total_seconds": round(total, 2), "scenes": scenes}
    if tts_report:
        result["tts_report"] = tts_report
    write_json(out, result)
    log.info("voice total: %.1f min", total / 60)
    return result


SAMPLE = ("क्या आपने कभी सोचा है कि दस मिनट में सामान पहुँचाने वाली कंपनियाँ पैसा कैसे कमाती हैं? "
          "हर ऑर्डर पर डिलीवरी, गोदाम और डिस्काउंट का खर्च आता है। दो हज़ार चौबीस में यह बाज़ार तेज़ी से बढ़ा, "
          "लेकिन मुनाफ़ा अभी भी एक बड़ा सवाल है। आज हम इसे आसान भाषा में समझेंगे।")


def voice_test(cfg, out_dir: Path) -> list[Path]:
    """Render the same paragraph with every Hindi voice at two speeds, so you can pick the most natural."""
    out_dir.mkdir(parents=True, exist_ok=True)
    files = []
    for name in ("hf_alpha", "hf_beta", "hm_omega", "hm_psi"):
        for speed in (0.9, 1.0):
            c = cfg.with_overrides({"voice.voice": name, "voice.speed": speed, "voice.question_speed": speed + 0.05})
            p = out_dir / f"{name}_speed{speed}.wav"
            Voice(c).scene(SAMPLE, p)
            files.append(p)
            log.info("voice sample: %s", p.name)
    return files
