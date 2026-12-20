"""Run: python -m pytest -q"""
import json
import os
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ytauto.config import load_config  # noqa: E402
from ytauto.db import DB  # noqa: E402
from ytauto.hindi_numbers import int_to_hindi, numbers_to_hindi  # noqa: E402
from ytauto.llm import Claude, LLMError, UsageLimitError, extract_json  # noqa: E402
from ytauto import mock_llm  # noqa: E402


@pytest.fixture()
def cfg():
    return load_config()


def test_hindi_numbers():
    assert int_to_hindi(2024) == "दो हज़ार चौबीस"
    assert int_to_hindi(120000) == "एक लाख बीस हज़ार"
    assert int_to_hindi(35000000) == "तीन करोड़ पचास लाख"
    out = numbers_to_hindi("₹500 करोड़ और 12.5% बढ़त")
    assert "पाँच सौ करोड़ रुपये" in out and "बारह दशमलव पाँच प्रतिशत" in out
    assert numbers_to_hindi("1,20,000 लोग") == "एक लाख बीस हज़ार लोग"


def test_extract_json():
    assert extract_json('Here you go:\n```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('blah {"a": {"b": "x}"}} trailing') == {"a": {"b": "x}"}}
    with pytest.raises(LLMError):
        extract_json("no json here")


def _fake_claude(tmp_path: Path, payload: dict) -> Path:
    """Creates a fake `claude` executable that prints a Claude Code JSON result."""
    script = tmp_path / ("claude.py")
    script.write_text("import sys, json\nsys.stdin.read()\nprint(json.dumps(%r))\n" % (payload,), encoding="utf-8")
    if os.name == "nt":
        exe = tmp_path / "claude.bat"
        exe.write_text(f'@"{sys.executable}" "{script}" %*\n')
    else:
        exe = tmp_path / "claude"
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    return exe


def test_claude_wrapper_parses_cli_output(cfg, tmp_path, monkeypatch):
    exe = _fake_claude(tmp_path, {"type": "result", "subtype": "success", "is_error": False,
                                  "result": 'Sure!\n```json\n{"ok": true, "n": 3}\n```'})
    monkeypatch.setenv("ANTHROPIC_API_KEY", "should-be-removed")
    c = Claude(cfg.with_overrides({"claude.binary": str(exe), "claude.mock": False}))
    assert c.ask("t", "prompt") == {"ok": True, "n": 3}


def test_claude_wrapper_detects_usage_limit(cfg, tmp_path):
    exe = _fake_claude(tmp_path, {"type": "result", "subtype": "error", "is_error": True,
                                  "result": "Claude AI usage limit reached|1764000000"})
    c = Claude(cfg.with_overrides({"claude.binary": str(exe), "claude.mock": False, "claude.max_retries": 0}))
    with pytest.raises(UsageLimitError):
        c.ask("t", "prompt")


def test_quality_gate(cfg):
    from ytauto.agents.quality import check_script, similarity
    demo = cfg.with_overrides(mock_llm.DEMO_OVERRIDES)
    assert check_script(demo, mock_llm.DEMO_SCRIPT, []) == []
    bad = json.loads(json.dumps(mock_llm.DEMO_SCRIPT))
    bad["scenes"][0]["visual"]["text"] = "हिंदी टेक्स्ट"
    bad["scenes"][1]["narration"] += " buy now"
    probs = check_script(demo, bad, [])
    assert any("Devanagari" in p for p in probs) and any("Roman" in p for p in probs)
    from ytauto.agents.quality import narration_text
    t = narration_text(mock_llm.DEMO_SCRIPT)
    assert similarity(t, t) == 1.0
    assert check_script(cfg.with_overrides({**mock_llm.DEMO_OVERRIDES, "quality.max_similarity": 0.3}),
                        mock_llm.DEMO_SCRIPT, [t])


def test_publish_slots(cfg, tmp_path):
    from ytauto.agents.publisher import next_long_slot, short_slots
    db = DB(tmp_path / "t.db")
    now = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)  # Tuesday
    s1 = next_long_slot(cfg, db, now)
    assert s1.isoformat() == "2026-12-02T13:00:00+00:00"  # Wed 18:30 IST
    vid = db.create_video(status="scheduled", publish_at=s1.isoformat())
    s2 = next_long_slot(cfg, db, now)
    assert s2.isoformat() == "2026-12-05T13:00:00+00:00"  # Sat 18:30 IST
    shorts = short_slots(cfg, db, s1, 2)
    assert [s.isoformat() for s in shorts] == [s1.isoformat(), "2026-12-03T07:30:00+00:00"]  # first Short goes with its long video
    assert vid


def test_srt_and_chapters():
    from ytauto.agents.editor import build_chapters, build_srt
    voice = {"scenes": [{"duration": 15.0, "sentences": [{"text": "एक दो तीन", "start": 0, "end": 3}]},
                        {"duration": 20.0, "sentences": [{"text": "चार पाँच", "start": 1, "end": 4}]},
                        {"duration": 30.0, "sentences": [{"text": "छह", "start": 0, "end": 2}]}]}
    srt, starts = build_srt(voice)
    assert starts == [0.0, 15.0, 35.0]
    assert "00:00:16,000 --> 00:00:19,000" in srt
    script = {"scenes": [{"section": "A"}, {"section": "B"}, {"section": "C"}]}
    assert build_chapters(script, starts, 65.0) == [(0.0, "A"), (15.0, "B"), (35.0, "C")]


def test_dashboard_routes(cfg, tmp_path):
    from ytauto.dashboard import create_app
    c2 = cfg.with_overrides({})
    c2.root = tmp_path
    (tmp_path / "data").mkdir()
    db = DB(tmp_path / "data" / "ytauto.db")
    vid = db.create_video(status="awaiting_review", workdir="work/video_0001", topic="Test topic")
    app = create_app(c2)
    cl = app.test_client()
    assert cl.get("/").status_code == 200
    assert cl.get(f"/video/{vid}").status_code == 200
    assert cl.get("/errors").status_code == 200
    r = cl.post(f"/video/{vid}/decide", data={"d": "approve"})
    assert r.status_code == 302 and db.get_video(vid)["status"] == "approved"
    assert cl.get(f"/file/{vid}/../../secrets/token.json").status_code == 404


def test_first_short_goes_with_long(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from ytauto.agents import publisher

    class Cfg:
        def __init__(self, d): self.d = d
        def get(self, k, default=None): return self.d.get(k, default)

    class FakeDB:
        def list_videos(self, *a, **k): return []
    monkeypatch.setattr(publisher, "_used_slots", lambda db, extra=None: set())
    long_at = datetime(2026, 12, 21, 17, 0, tzinfo=timezone.utc)
    s = publisher.short_slots(Cfg({"publishing.timezone": "America/New_York", "publishing.shorts_time": "10:00"}), FakeDB(), long_at, 2)
    assert s[0] == long_at and s[1] > long_at
    old = publisher.short_slots(Cfg({"publishing.shorts_with_long": False, "publishing.shorts_time": "10:00"}), FakeDB(), long_at, 1)
    assert old[0] > long_at
