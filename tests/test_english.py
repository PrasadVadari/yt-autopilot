"""English channels (channel.language: en): prompts, checks and voice text stay English; Hindi is unchanged."""
from ytauto.config import load_config


def _en(monkeypatch):
    cfg = load_config()
    return cfg.with_overrides({"channel": {**cfg.get("channel"), "language": "en", "name": "Launch Ledger",
                                           "audience": "US adults", "niche": "space economy"},
                               "production": {**cfg.get("production"), "style": "v3"}})


def test_lang_helpers(monkeypatch):
    from ytauto import lang
    cfg = _en(monkeypatch)
    assert lang.is_en(cfg) and lang.region(cfg) == "US" and lang.caption_language(cfg) == "en"
    assert "financial advice" in lang.ai_disclosure(cfg) and "AI" not in lang.ai_disclosure(cfg)
    hi = load_config()
    assert not lang.is_en(hi) and lang.region(hi) == "IN" and lang.caption_language(hi) == "hi"


def test_english_prompts(monkeypatch):
    from ytauto.agents import package, script_en
    cfg = _en(monkeypatch)
    p = script_en.build_prompt_v3_en(cfg, {"topic": "T"}, "S", {}, [], "shop, bank")
    assert "Launch Ledger" in p and "Devanagari" not in p and "Hinglish" not in p and "shop, bank" in p
    seo = package.seo_prompt(cfg, {"summary": "s"}, [], {})
    assert "English YouTube channel" in seo and "Hinglish" not in seo


def test_english_narration_check(monkeypatch):
    from ytauto.agents.quality import check_script
    cfg = _en(monkeypatch)
    sc = {"scenes": [{"id": 1, "narration": "A rocket costs more than you think.", "board": []},
                     {"id": 2, "narration": "यह हिंदी है।", "board": []}]}
    probs = check_script(cfg, sc, [])
    assert any("scene 2: narration must be English only" in x for x in probs)
    assert not any("scene 1: narration" in x for x in probs)


def test_english_voice_text_keeps_numbers(monkeypatch):
    from ytauto.agents.voice import prepare_text
    assert prepare_text("It cost 40 dollars.", {}, "en") == "It cost 40 dollars."
    assert "40" not in prepare_text("कीमत 40 रुपये।", {}, "hi")


def test_currency_on_board(monkeypatch):
    from ytauto import whiteboard as wb
    from ytauto.lang import currency_symbol
    assert currency_symbol(_en(monkeypatch)) == "$" and currency_symbol(load_config()) == "₹"
    assert wb.fmt_value(67, "M", "$") == "$67M"
    assert wb.fmt_value(40, "L") == "₹40 L"  # Hindi default unchanged
    assert wb.fmt_value(8.5, "%", "$") == "8.5%"


def test_no_double_currency():
    from ytauto import whiteboard as wb
    assert wb.fmt_value(3138, "₹/महीना") == "3,138 ₹/महीना"
    assert wb.fmt_value(2400, "$/month", "$") == "2,400 $/month"


def test_chatterbox_worker_helpers():
    from ytauto import tts_chatterbox_worker as w
    import numpy as np
    assert w.tts_text("सिर्फ़ तीस लाख।", "hi") == "सिर्फ़ तीस लाख."
    t = "रोहित ने एक करोड़ रुपये का फ़्लैट बुक किया."
    assert 90 <= w.expected_tokens(t) <= 120
    assert w.judge(100, 180, t) == "ok" and w.judge(179, 180, t) == "too_long" and w.judge(30, 180, t) == "too_short"
    wav = np.concatenate([np.zeros(12000), 0.3 * np.ones(24000), np.zeros(24000)]).astype(np.float32)
    assert abs(len(w.trim_silence(wav)) / 24000 - 1.16) < 0.05


def test_split_at_pauses():
    import numpy as np
    from ytauto.agents.voice import split_at_pauses
    sr = 24000
    wav = np.concatenate([0.3 * np.ones(sr), np.zeros(int(0.3 * sr)), 0.3 * np.ones(sr)]).astype(np.float32)
    a, b = split_at_pauses(wav, sr, ["एक दो तीन", "चार पाँच छह"])
    assert 0.9 < len(a) / sr < 1.25 and 0.9 < len(b) / sr < 1.25


def test_chatterbox_voice_uses_pregenerated_audio(tmp_path, monkeypatch):
    import numpy as np, soundfile as sf, subprocess
    from ytauto.agents.voice import Voice
    cfg = load_config().with_overrides({"voice": {**load_config().get("voice"), "engine": "chatterbox"}})
    v = Voice(cfg)

    def fake_run(cmd, check):  # stands in for the worker: writes one wav per job item
        import json
        job = json.loads(open(cmd[2], encoding="utf-8").read())
        for it in job["items"]:
            sf.write(f"{job['out_dir']}/{it['id']}.wav", np.zeros(12000, dtype=np.float32), 24000)
        open(f"{job['out_dir']}/report.json", "w").write("[]")
    monkeypatch.setattr(subprocess, "run", fake_run)
    rep = v.pregenerate(["पहला वाक्य। दूसरा वाक्य?"], tmp_path / "tts")
    assert rep["sentences"] == 2 and rep["units"] == 1 and rep["weak"] == 0  # two short ones spoken together
    info = v.scene("पहला वाक्य। दूसरा वाक्य?", tmp_path / "s.wav")
    assert len(info["sentences"]) == 2 and info["duration"] > 1.0


def test_chatterbox_units_keep_every_sentence(tmp_path, monkeypatch):
    """6 Dec pilot bug: a short last sentence merged into the wrong unit, so a sentence had no audio."""
    import json, subprocess, numpy as np, soundfile as sf
    from ytauto.agents.voice import Voice
    cfg = load_config().with_overrides({"voice": {**load_config().get("voice"), "engine": "chatterbox"}})
    v = Voice(cfg)
    def fake_run(cmd, check):
        job = json.loads(open(cmd[2], encoding="utf-8").read())
        for it in job["items"]:
            sf.write(f"{job['out_dir']}/{it['id']}.wav", 0.2 * np.ones(48000, dtype=np.float32), 24000)
    monkeypatch.setattr(subprocess, "run", fake_run)
    nar = ["पहला लंबा वाक्य जिसमें कई शब्द हैं यहाँ। दूसरा भी लंबा वाक्य है जिसमें शब्द हैं। ठीक है।",
           "तीसरा दृश्य का लंबा वाक्य है जिसमें पाँच से ज़्यादा शब्द हैं। हाँ।"]
    v.pregenerate(nar, tmp_path / "tts")
    for n in nar:
        for s in v.sentences_for(n):
            assert s in v.cache and v.cache[s].exists(), s
