"""Channel language. "hi" = the original Hinglish pipeline (Devanagari narration). "en" = English channels
(US audience). Only the whiteboard style (v3) is supported for English channels."""
from __future__ import annotations

import re

DEVANAGARI = re.compile(r"[ऀ-ॿ]")
LATIN = re.compile(r"[A-Za-z]")

REGION = {"hi": "IN", "en": "US"}


def lang(cfg) -> str:
    return (str(cfg.get("channel.language", "hi") or "hi").strip().lower()[:2]) or "hi"


def is_en(cfg) -> bool:
    return lang(cfg) == "en"


def region(cfg) -> str:
    return str(cfg.get("channel.region", "") or REGION.get(lang(cfg), "US"))


def caption_language(cfg) -> str:
    return "en" if is_en(cfg) else "hi"


def ai_disclosure(cfg) -> str:
    if is_en(cfg):
        return "The narration in this video uses an AI voice. For education only, not financial advice."
    return "इस वीडियो की आवाज़ AI वॉइस से बनी है। केवल शिक्षा के लिए, निवेश सलाह नहीं।"


def full_video_line(cfg, yid: str) -> str:
    return (f"Full video: https://youtu.be/{yid}" if is_en(cfg) else f"पूरा वीडियो देखें: https://youtu.be/{yid}")


def currency_symbol(cfg) -> str:
    """Money prefix drawn on the whiteboard (stacks, counters, compare): channel.currency or by language."""
    return str(cfg.get("channel.currency", "") or ("$" if is_en(cfg) else "₹"))
