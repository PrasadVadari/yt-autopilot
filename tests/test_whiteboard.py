"""Whiteboard (style v3): board layout/rendering, board checks, plain captions."""
from pathlib import Path

from ytauto.agents.editor import build_plain_ass
from ytauto.agents.quality import _check_board
from ytauto.config import load_config
from ytauto.mock_llm import DEMO_SCRIPT, to_v3
from ytauto.whiteboard import Board, Hand, fmt_value

FONTS = Path(__file__).resolve().parents[1] / "assets" / "fonts"


def test_demo_board_passes_checks_and_renders():
    v3 = to_v3(DEMO_SCRIPT)
    cast = {c["id"]: c for c in v3["cast"]}
    for sc in v3["scenes"][:3]:
        assert not _check_board(sc, set(cast))
        b = Board(FONTS, cast, sc["board"], [(0, 2), (2.2, 4), (4.2, 6)], 6.5)
        img = b.render(5.0)
        assert img.size == (1920, 1080)
        assert img.getbbox() is not None


def test_board_check_catches_bad_refs():
    sc = {"id": 2, "narration": "एक वाक्य। दूसरा वाक्य।",
          "board": [{"at": 0, "type": "person", "who": "ghost", "id": "p"},
                    {"at": 5, "type": "flow", "from": "p", "to": "nope"},
                    {"at": 1, "type": "stack", "value": "abc"}]}
    probs = " ".join(_check_board(sc, {"rohit"}))
    assert "cast id" in probs and "sentence index" in probs and "not an element id" in probs and "number" in probs


def test_mixed_font_runs_and_values():
    h = Hand(FONTS)
    kinds = [k for _, k in h._runs("ब्याज: ₹87 लाख")]
    assert kinds == ["deva", "latin", "deva", "latin", "deva"]
    assert fmt_value(40, "L") == "₹40 L" and fmt_value(8.5, "%") == "8.5%"


def test_plain_captions_have_no_karaoke():
    cfg = load_config()
    voice = {"scenes": [{"duration": 4.0, "sentences": [{"text": "यह एक छोटा वाक्य है।", "start": 0.0, "end": 3.5}]}]}
    ass = build_plain_ass(cfg, voice, 1920, 1080)
    assert "Dialogue:" in ass and "\\kf" not in ass
