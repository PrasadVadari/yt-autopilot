"""Style v2 (shot list) unit tests: beat timing, shot-list checks, karaoke captions, demo shot list."""
from ytauto.agents.editor import build_karaoke_ass
from ytauto.agents.quality import _check_beats
from ytauto.agents.visuals import beat_durations
from ytauto.config import load_config
from ytauto.mock_llm import DEMO_SCRIPT, to_v2


def _voice_scene():
    return {"id": 1, "duration": 9.0, "sentences": [
        {"text": "पहला वाक्य यहाँ है।", "start": 0.0, "end": 3.0},
        {"text": "दूसरा थोड़ा लंबा वाक्य यहाँ पर है।", "start": 3.3, "end": 8.5}]}


def test_beat_durations_follow_sentences_and_sum_to_scene():
    beats = [{"text": "पहला वाक्य यहाँ है।"}, {"text": "दूसरा थोड़ा लंबा वाक्य यहाँ पर है।"}]
    d = beat_durations(_voice_scene(), beats)
    assert abs(sum(d) - 9.0) < 0.01
    assert 2.5 < d[0] < 3.6  # cut lands near the end of the first sentence


def test_single_beat_takes_whole_scene():
    assert beat_durations(_voice_scene(), [{"text": "x"}]) == [9.0]


def test_check_beats_flags_mismatch_and_bad_types():
    sc = {"id": 3, "narration": "एक दो तीन चार पाँच छह सात आठ।",
          "beats": [{"text": "एक दो", "visual": {"type": "image", "query": ""}},
                    {"text": "x", "visual": {"type": "stock"}}]}
    probs = " ".join(_check_beats(sc))
    assert "cover the narration" in probs and "needs a query" in probs and "unknown visual type" in probs


def test_demo_v2_script_passes_beat_checks():
    v2 = to_v2(DEMO_SCRIPT)
    for sc in v2["scenes"]:
        assert sc["beats"] and not _check_beats(sc), sc["id"]


def test_karaoke_ass_has_timed_words_and_emphasis():
    cfg = load_config()
    script = {"scenes": [{"id": 1, "emphasis": ["लंबा"]}]}
    ass = build_karaoke_ass(cfg, script, {"scenes": [_voice_scene()]}, 1920, 1080)
    assert "\\kf" in ass and "Dialogue:" in ass and "\\1c&H00" in ass
