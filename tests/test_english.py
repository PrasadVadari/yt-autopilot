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
    assert "AI voice" in lang.ai_disclosure(cfg)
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
