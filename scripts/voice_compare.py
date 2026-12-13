"""Voice test: the same Hindi and English lines in a few Gemini TTS voices (free tier) and in our Kokoro voices,
as mp3 files in research/voices/ for Prasad to listen. Prints how each Gemini call went (status, seconds)."""
import base64
import io
import json
import os
import subprocess
import sys
import time
import wave
from pathlib import Path

import requests

OUT = Path("research/voices")
OUT.mkdir(parents=True, exist_ok=True)
KEY = os.environ.get("GEMINI_API_KEY", "")
HI = ("ग्रोथ साढ़े सात प्रतिशत, फिर भी आरबीआई ने आपकी किस्त महँगी कर दी। ऐसा क्यों? "
      "जवाब छुपा है एक छोटे से नंबर में, जिसे ज़्यादातर लोग अनदेखा कर देते हैं।")
EN = ("The sticker says forty-one thousand dollars. But over five years, this Tesla really costs sixty-five "
      "thousand. So where does the other twenty-four thousand go?")
MODELS = ["gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview", "gemini-2.5-flash-preview-tts"]
VOICES = [v for v in os.environ.get("VOICES", "Charon,Puck,Kore,Orus").split(",") if v]
LANGS = [x for x in os.environ.get("LANGS", "hi,en").split(",") if x]
# 13 Dec: lines in each US channel's own style (both narrators are women)
EN_BY_VOICE = {}
MBB = ("Planet Fitness charges fifteen dollars a month, and it is happiest when you never come. "
       "Because the real business of a gym is not the people lifting weights. It is everyone who forgot they signed up.")
RM = ("The average American will spend about a thousand dollars this Christmas. Put it on a credit card at twenty-one "
      "percent, and by spring that holiday has quietly cost a lot more than the receipts say.")


def to_mp3(wav_bytes: bytes, name: str):
    p = OUT / f"{name}.wav"
    p.write_bytes(wav_bytes)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(p), "-b:a", "128k", str(OUT / f"{name}.mp3")], check=True)
    p.unlink()


def pcm_to_wav(pcm: bytes, rate=24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def gemini(model: str, voice: str, text: str) -> bytes:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {"contents": [{"parts": [{"text": text}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}}
    r = requests.post(url, headers={"x-goog-api-key": KEY, "Content-Type": "application/json"}, json=body, timeout=180)
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
    part = r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]
    data = base64.b64decode(part["data"])
    return data if data[:4] == b"RIFF" else pcm_to_wav(data)


def kokoro_samples():
    from ytauto.agents.voice import Voice
    from ytauto.config import load_config
    for ch, lang, text in (("dhande", "hi", HI), ("receipt-math", "en", RM), ("money-behind-brands", "en", MBB)):
        if lang not in LANGS:
            continue
        try:
            wav = OUT / f"kokoro_{ch}_{lang}.wav"
            Voice(load_config(channel=ch)).scene(text, wav)
            to_mp3(wav.read_bytes(), f"kokoro_{ch}_{lang}")
            print("kokoro", ch, "OK")
        except Exception as e:
            print("kokoro", ch, "FAILED", e)


kokoro_samples()
if not KEY:
    sys.exit("GEMINI_API_KEY missing")
model_ok = None
for m in MODELS:
    t = time.time()
    try:
        wav = gemini(m, "Charon", EN)
        print(f"model {m}: OK in {time.time() - t:.1f}s")
        model_ok = m
        to_mp3(wav, f"gemini_{m}_Charon_en")
        break
    except Exception as e:
        print(f"model {m}: FAILED {e}")
if not model_ok:
    sys.exit("no Gemini TTS model worked")
for v in VOICES:
    pairs = [("hi", HI)] if "hi" in LANGS else []
    if "en" in LANGS:
        pairs += [("en_mbb", MBB), ("en_rm", RM)] if os.environ.get("BOTH_EN") else [("en", EN)]
    for lang, text in pairs:
        if v == "Charon" and lang == "en":
            continue
        t = time.time()
        try:
            to_mp3(gemini(model_ok, v, text), f"gemini_{v}_{lang}")
            print(f"{v} {lang}: OK {time.time() - t:.1f}s")
        except Exception as e:
            print(f"{v} {lang}: FAILED {e}")
        time.sleep(21)  # free tier: 3 requests a minute
json.dump({"model": model_ok}, open(OUT / "result.json", "w"))
