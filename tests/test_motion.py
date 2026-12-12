from ytauto.agents import motion_prompt as mp
from ytauto.agents.quality import _sentence_count


def test_check_beats():
    sc = {"id": 1, "narration": "One. Two. Three.", "beats": [
        {"at": 0, "type": "headline", "text": "x"}, {"at": 1, "type": "number", "value": "41,630"},
        {"at": 2, "type": "bars", "items": [{"label": "a", "value": 1}, {"label": "b", "value": 2}]}]}
    assert mp.check_beats(sc, _sentence_count(sc["narration"])) == []
    bad = {"id": 2, "narration": "One. Two. Three.", "beats": [{"at": 5, "type": "chart"}]}
    probs = mp.check_beats(bad, 3)
    assert any("unknown type" in x for x in probs) and any("only 1 beats" in x for x in probs)


def test_motionize_replaces_board_docs():
    from ytauto.agents import script, script_en
    from ytauto.config import load_config
    p = mp.motionize(script.build_prompt_v3(load_config(channel="dhande"), {"topic": "t"}, "s", {}, []), "hi")
    assert "BEATS =" in p and '"beats"' in p and "BOARD = what the pen" not in p
    p = mp.motionize(script_en.build_prompt_v3_en(load_config(channel="receipt-math"), {"topic": "t"}, "s", {}, [],
                                                  "person"), "en")
    assert "board" not in p.lower()


def test_motion_scene_renders_every_type(tmp_path):
    from ytauto import motion
    from ytauto.config import load_config
    cfg = load_config(channel="money-behind-brands")
    beats = [{"at": i, "type": t} for i, t in enumerate(["headline", "number", "bars", "line", "icons", "versus",
                                                          "list", "stamp", "unknown"])]
    beats[0]["text"] = "Hello world"
    beats[1]["value"] = 12
    st = [(i * 2.0, i * 2.0 + 1.8) for i in range(9)]
    sc = motion.MotionScene(cfg.fonts_dir, "kraft", beats, st, 18.0)
    for t in (0.5, 2.5, 4.5, 6.5, 8.5, 10.5, 12.5, 14.5, 16.5):
        img = sc.frame(t)
        assert img.size == (1920, 1080)
    v = motion.MotionScene(cfg.fonts_dir, "kraft", beats[:2], st[:2], 4.0, size=(1080, 1920))
    assert v.frame(1.0).size == (1080, 1920)
