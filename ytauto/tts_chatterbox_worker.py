"""Chatterbox Multilingual (MIT) voice worker. Runs in its own Python environment (torch + chatterbox-tts),
because its packages conflict with the main pipeline. No imports from ytauto.

    python tts_chatterbox_worker.py job.json

job.json: {"out_dir": "...", "language": "hi", "items": [{"id": "u0001", "text": "..."}],
           "params": {"exaggeration": 0.5, "cfg_weight": 0.5, "temperature": 0.7}, "attempts": 3,
           "asr_model": ""}

What went wrong in the first test (6 Dec, run 47557155609): after short sentences Chatterbox kept talking
gibberish ("सिर्फ़ तीस लाख" + nonsense) - that was the strange background voice Prasad heard - and the Whisper
"small" check could not read Hindi well enough to judge takes, so it re-made good takes for nothing (~60 s each).

Now:
- the speech length is capped from the text length (Chatterbox speaks ~10 characters/s, 25 speech tokens/s),
  so it cannot babble on after the sentence; this also saves time;
- a take is re-made only if it is clearly too short (stopped early) or hit the cap (still talking);
- the kept take is trimmed at the silence after the speech, with short fades;
- Whisper is optional (asr_model) and only reported, never used to cut.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf

SR = 24000
TOKENS_PER_SEC = 25.0
CHARS_PER_SEC = 10.0  # measured on the 5 Dec Hindi sample (42 chars -> 99 tokens -> 4.0 s)


def tts_text(text: str, language: str) -> str:
    """Chatterbox adds "." when a sentence does not end with . ! ? , - and does not know "।"."""
    t = " ".join(text.split())
    if language == "hi":
        t = t.replace("।", ".")
    return t


def expected_tokens(text: str) -> float:
    return max(12.0, len(text.strip()) / CHARS_PER_SEC * TOKENS_PER_SEC)


def trim_silence(wav: np.ndarray, thresh_db: float = -40.0, pad_start: float = 0.04, pad_end: float = 0.12) -> np.ndarray:
    if len(wav) == 0:
        return wav
    win = int(0.02 * SR)
    n = max(1, len(wav) // win)
    rms = np.sqrt((wav[: n * win].reshape(n, win) ** 2).mean(axis=1) + 1e-12)
    db = 20 * np.log10(rms / (rms.max() + 1e-9) + 1e-9)
    loud = np.where(db > thresh_db)[0]
    if len(loud) == 0:
        return wav
    s = max(0, int(loud[0] * win - pad_start * SR))
    e = min(len(wav), int((loud[-1] + 1) * win + pad_end * SR))
    out = wav[s:e].astype(np.float32).copy()
    f = min(len(out) // 4, int(0.012 * SR))
    if f > 0:
        out[:f] *= np.linspace(0, 1, f)
        out[-f:] *= np.linspace(1, 0, f)
    return out


def judge(n_tokens: int, cap: int, text: str) -> str:
    exp = expected_tokens(text)
    if n_tokens >= cap - 1:
        return "too_long"  # still talking when the cap stopped it
    if n_tokens < 0.55 * exp:
        return "too_short"  # stopped early, words missing
    return "ok"


TIMES = {"t3": 0.0, "s3gen": 0.0}


def generate(model, text: str, language: str, max_new_tokens: int, exaggeration=0.5, cfg_weight=0.5,
             temperature=0.7, repetition_penalty=2.0, min_p=0.05, top_p=1.0, cfm_steps=None):
    """ChatterboxMultilingualTTS.generate (MIT) with a max_new_tokens limit (the library fixes it at 1000)."""
    import torch
    import torch.nn.functional as F
    import chatterbox.mtl_tts as M

    if float(exaggeration) != float(model.conds.t3.emotion_adv[0, 0, 0].item()):
        c = model.conds.t3
        model.conds.t3 = M.T3Cond(speaker_emb=c.speaker_emb, cond_prompt_speech_tokens=c.cond_prompt_speech_tokens,
                                  emotion_adv=exaggeration * torch.ones(1, 1, 1)).to(device=model.device)
    tokens = model.tokenizer.text_to_tokens(M.punc_norm(text), language_id=language).to(model.device)
    tokens = torch.cat([tokens, tokens], dim=0)
    tokens = F.pad(tokens, (1, 0), value=model.t3.hp.start_text_token)
    tokens = F.pad(tokens, (0, 1), value=model.t3.hp.stop_text_token)
    t_a = time.time()
    with torch.inference_mode():
        speech = model.t3.inference(t3_cond=model.conds.t3, text_tokens=tokens, max_new_tokens=max_new_tokens,
                                    temperature=temperature, cfg_weight=cfg_weight,
                                    repetition_penalty=repetition_penalty, min_p=min_p, top_p=top_p)
        speech = M.drop_invalid_tokens(speech[0]).to(model.device)
        n = int(speech.shape[-1])
        t_b = time.time()
        wav, _ = model.s3gen.inference(speech_tokens=speech, ref_dict=model.conds.gen,
                                       n_cfm_timesteps=int(cfm_steps) if cfm_steps else None)
        TIMES["t3"] += t_b - t_a
        TIMES["s3gen"] += time.time() - t_b
        wav = wav.squeeze(0).detach().cpu().numpy()
        wav = model.watermarker.apply_watermark(wav, sample_rate=model.sr)  # keep the built-in AI watermark
    return np.asarray(wav, dtype=np.float32), n


def main(job_path: str) -> int:
    import torch
    from chatterbox.mtl_tts import ChatterboxMultilingualTTS

    job = json.loads(Path(job_path).read_text(encoding="utf-8"))
    out = Path(job["out_dir"])
    out.mkdir(parents=True, exist_ok=True)
    lang = job.get("language", "hi")
    params = {"exaggeration": 0.5, "cfg_weight": 0.5, "temperature": 0.7, **(job.get("params") or {})}
    attempts = int(job.get("attempts", 3))
    t0 = time.time()
    model = ChatterboxMultilingualTTS.from_pretrained(device="cpu")
    asr = None
    if job.get("asr_model"):
        from faster_whisper import WhisperModel
        asr = WhisperModel(job["asr_model"], device="cpu", compute_type="int8")
    print(f"models loaded in {time.time() - t0:.0f}s", flush=True)
    report_path = out / "report.json"
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else []
    for n, item in enumerate(job["items"], 1):
        target = out / f"{item['id']}.wav"
        if target.exists():  # resume after an interrupted run
            continue
        text = tts_text(item["text"], lang)
        cap = int(expected_tokens(text) * 1.45 + 15)
        takes = []
        for k in range(attempts):
            torch.manual_seed(1000 * n + k)
            g = time.time()
            wav, ntok = generate(model, text, lang, cap, **params)
            verdict = judge(ntok, cap, text)
            takes.append({"seed": 1000 * n + k, "tokens": ntok, "expected": round(expected_tokens(text)),
                          "cap": cap, "verdict": verdict, "gen_seconds": round(time.time() - g, 1), "_wav": wav})
            if verdict == "ok":
                break
        exp = expected_tokens(text)
        best = next((t for t in takes if t["verdict"] == "ok"), None) or min(
            takes, key=lambda t: abs(t["tokens"] - exp))
        clean = trim_silence(best["_wav"])
        peak = float(np.max(np.abs(clean))) or 1.0
        sf.write(target, clean * min(1.0, 0.89 / peak), SR, subtype="PCM_16")
        entry = {"id": item["id"], "text": item["text"], "ok": best["verdict"] == "ok",
                 "takes": [{k: v for k, v in t.items() if not k.startswith("_")} for t in takes]}
        if asr is not None:
            segs, _ = asr.transcribe(clean, language=lang, beam_size=1)
            entry["heard"] = " ".join(s.text for s in segs).strip()
        report.append(entry)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"[{n}/{len(job['items'])}] {item['id']} {best['verdict']} tokens={best['tokens']}/{round(exp)} "
              f"takes={len(takes)} {sum(t['gen_seconds'] for t in takes):.0f}s", flush=True)
    print(f"done in {time.time() - t0:.0f}s (speech tokens {TIMES['t3']:.0f}s, vocoder {TIMES['s3gen']:.0f}s, "
          f"threads {torch.get_num_threads()})", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
