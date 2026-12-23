"""Growth plan, week 1 (23 Dec): fixed schedule with a gap, documentary scripts, channel lengths in the prompts,
no-host thumbnails, Gemini delivery notes."""
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ytauto.config import load_config  # noqa: E402
from ytauto.db import DB  # noqa: E402


def test_long_videos_keep_a_gap(tmp_path):
    from ytauto.agents.publisher import next_long_slot
    cfg = load_config(channel="money-behind-brands").with_overrides({
        "publishing.long_video_days": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        "publishing.min_days_between_long": 2})
    db = DB(tmp_path / "t.db")
    now = datetime(2026, 12, 21, 6, 0, tzinfo=timezone.utc)  # Monday
    s1 = next_long_slot(cfg, db, now)
    db.create_video(status="scheduled", publish_at=s1.isoformat())
    s2 = next_long_slot(cfg, db, now)
    assert (s2 - s1).days >= 2
    # without the setting, the next free day is taken as before
    s3 = next_long_slot(cfg.with_overrides({"publishing.min_days_between_long": 0}), db, now)
    assert (s3 - s1).days == 1


def test_channel_schedules_are_fixed():
    for ch, days in (("money-behind-brands", ["Tue", "Thu", "Sat"]), ("receipt-math", ["Mon", "Wed", "Fri"])):
        cfg = load_config(channel=ch)
        assert cfg.get("publishing.long_video_days") == days
        assert cfg.get("publishing.min_days_between_long") == 2
        assert cfg.get("limits.max_long_videos_per_week") == 3


def test_documentary_prompt_and_lengths():
    from ytauto.agents import script_en
    doc = load_config(channel="money-behind-brands")
    assert script_en.is_documentary(doc)
    p = script_en.build_prompt_v3_en(doc, {"topic": "Costco"}, "s", {}, [], "shop")
    assert "COLD OPEN" in p and "time order" in p and "1250-1550 narration words" in p and "750-900" not in p
    calc = load_config(channel="receipt-math")
    assert not script_en.is_documentary(calc)
    p2 = script_en.build_prompt_v3_en(calc, {"topic": "t"}, "s", {}, [], "shop")
    assert "COLD OPEN" not in p2 and "1200-1500 narration words" in p2 and "about 8-10 minutes" in p2
    r = script_en.retention_prompt_v3_en({"scenes": []}, doc)
    assert "INSIDE one real, dated moment" in r and "no background history yet" not in r and "1250-1550" in r
    c = script_en.critic_prompt_en({"scenes": []}, calc)
    assert "1200-1500 narration words" in c
    # old callers without a config keep the old wording
    assert "750-900" in script_en.critic_prompt_en({"scenes": []})


def test_documentary_thumbnail_rule_and_retention_opening():
    from ytauto.agents import motion_prompt as mp
    from ytauto.agents import script_en
    doc = load_config(channel="money-behind-brands")
    base = mp.motionize(script_en.build_prompt_v3_en(doc, {"topic": "t"}, "s", {}, [], "shop"), "en", True, 100)
    assert "the host ACTING" in base
    out = script_en.documentary_thumb(base, doc)
    assert "the host ACTING" not in out and "NO host" in out and "open inside the real dated moment" in out
    calc = load_config(channel="receipt-math")
    assert script_en.documentary_thumb(base, calc) == base


def test_thumbnail_without_host():
    from ytauto import thumb_cinema
    doc = load_config(channel="money-behind-brands")
    calc = load_config(channel="receipt-math")
    assert not thumb_cinema.thumb_host(doc) and thumb_cinema.thumb_host(calc)
    assert "NO narrator or host" in thumb_cinema.thumb_scene_prompt(doc, {"scene": "a warehouse in 1983"})
    assert "the host is in the RIGHT third" in thumb_cinema.thumb_scene_prompt(calc, {"scene": "a car lot"})


def test_gemini_delivery_note(monkeypatch):
    import base64
    import numpy as np
    from ytauto.agents import voice as vmod
    sent = {}

    class R:
        status_code = 200

        def json(self):
            pcm = (np.zeros(2400, dtype="<i2")).tobytes()
            return {"candidates": [{"content": {"parts": [{"inlineData": {"data": base64.b64encode(pcm).decode()}}]}}]}

    def fake_post(url, headers=None, json=None, timeout=None):
        sent["text"] = json["contents"][0]["parts"][0]["text"]
        return R()

    import requests
    monkeypatch.setattr(requests, "post", fake_post)
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    v = vmod.Voice.__new__(vmod.Voice)
    v.cfg = load_config(channel="money-behind-brands")
    v.gemini_voice = "Kore"
    v._gemini_call("m", "Hello there.")
    assert sent["text"].startswith("Say this as a warm, unhurried documentary storyteller") and \
        sent["text"].endswith(": Hello there.")
    v.cfg = v.cfg.with_overrides({"voice.gemini_direction": ""})
    v._gemini_call("m", "Hello there.")
    assert sent["text"] == "Hello there."


def test_art_style_per_channel():
    from ytauto import aiart
    doc = load_config(channel="money-behind-brands")
    calc = load_config(channel="receipt-math")
    assert "watercolor" in aiart.channel_style(doc) and "no text" in aiart.channel_style(doc)
    assert aiart.channel_style(calc) == aiart.STYLE
