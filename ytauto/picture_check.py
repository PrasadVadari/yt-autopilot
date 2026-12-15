"""Free quality check for every AI picture (Prasad 15 Dec: a host with THREE hands; a phone full of gibberish text).

A free Gemini vision model looks at the picture and answers in JSON whether a person has extra/missing arms or hands,
broken fingers, or any writing that is not clean, real English. The caller redraws a flagged picture once.
If Gemini is not reachable (no key, quota), the check is skipped: the video is never blocked by it."""
from __future__ import annotations

import base64
import json
import logging
import os
import time
from pathlib import Path

import requests

log = logging.getLogger("ytauto.picture_check")

MODELS = ["gemini-flash-lite-latest", "gemini-2.5-flash-lite", "gemini-flash-latest", "gemini-2.5-flash"]
URL = "https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"
ASK = """You check one cartoon illustration before it goes into a YouTube video. Look very carefully.
Answer ONLY this JSON:
{"extra_limbs": true/false, "bad_hands": true/false, "gibberish_text": true/false, "people": <number>, "notes": "<short>"}
- extra_limbs: any person has more than two arms or more than two hands, a third hand anywhere, an arm or hand that
  belongs to nobody, or a missing arm that should be visible.
- bad_hands: a clearly deformed hand (merged or extra fingers, twisted wrist) that a viewer would notice.
- gibberish_text: ANY visible writing (phone or laptop screens, papers, signs, labels, calendars, receipts) that is not
  clean, correctly spelled English. Misspelled or made-up words = true. No writing at all = false."""

_dead: set[str] = set()


def enabled() -> bool:
    return bool(os.environ.get("GEMINI_API_KEY"))


def check(img: Path, session=None, pause: float = 4.0) -> dict | None:
    """{'ok': bool, 'problems': [...], 'raw': {...}} or None when no model answered."""
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        return None
    data = base64.b64encode(Path(img).read_bytes()).decode()
    body = {"contents": [{"parts": [{"inline_data": {"mime_type": "image/jpeg", "data": data}}, {"text": ASK}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}}
    for m in MODELS:
        if m in _dead:
            continue
        for attempt in range(2):
            try:
                r = (session or requests).post(URL.format(m=m), params={"key": key}, json=body, timeout=60)
            except requests.RequestException as e:
                log.warning("picture check %s: %s", m, e)
                break
            if r.status_code == 429 and attempt == 0:
                time.sleep(20)
                continue
            if r.status_code in (400, 403, 404, 429):
                _dead.add(m)               # not free for this key / used up today: try the next model
                log.info("picture check: %s unavailable (%s)", m, r.status_code)
                break
            if r.status_code != 200:
                break
            try:
                txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                raw = json.loads(txt[txt.index("{"):txt.rindex("}") + 1])
            except Exception:
                break
            time.sleep(pause)              # free tier: few requests per minute
            probs = [k for k in ("extra_limbs", "bad_hands", "gibberish_text") if raw.get(k) is True]
            return {"ok": not probs, "problems": probs, "raw": raw, "model": m}
    return None
