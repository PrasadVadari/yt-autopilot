import json
from pathlib import Path

import numpy as np


def test_caption_chunks_split_on_count_pause_and_sentence():
    from ytauto.hf_short import caption_chunks
    words = [{"w": "Popcorn", "s": 0.0, "e": 0.4}, {"w": "pays", "s": 0.4, "e": 0.7}, {"w": "more", "s": 0.7, "e": 1.0},
             {"w": "than", "s": 1.0, "e": 1.2}, {"w": "tickets.", "s": 1.2, "e": 1.6}, {"w": "Really", "s": 1.7, "e": 2.0},
             {"w": "now", "s": 3.0, "e": 3.3}]
    ch = caption_chunks(words, 10.0)
    assert [[w["w"] for w in c["words"]] for c in ch] == [["Popcorn", "pays", "more"], ["than", "tickets."], ["Really"], ["now"]]
    assert ch[0]["t0"] == 10.0 and ch[0]["t1"] <= ch[1]["t0"]
    assert all(c["t1"] > c["t0"] for c in ch)


def test_number_text_matches_classic_card():
    from ytauto.hf_short import number_text
    assert number_text(19600, "$") == ("$19,600", 0)
    assert number_text(22.36, "", "%") == ("22.36%", 2)


def test_build_writes_composition(tmp_path):
    import cv2
    from ytauto.config import load_config
    from ytauto import hf_short
    cfg = load_config(channel="money-behind-brands")
    img = tmp_path / "a.jpg"
    cv2.imwrite(str(img), (np.random.rand(512, 1024, 3) * 255).astype("uint8"))
    words = [{"w": w, "s": i * 0.5, "e": i * 0.5 + 0.4} for i, w in enumerate("Popcorn pays more than the ticket.".split())]
    script = {"scenes": [{"id": 1, "narration": "Popcorn pays more than the ticket.",
                          "beats": [{"at": 0, "type": "scene", "scene": "x", "img": str(img)},
                                    {"at": 0, "type": "number", "value": 19600, "prefix": "$", "label": "Price",
                                     "word": "more", "tally": True, "from": 9810}]}]}
    voice = {"scenes": [{"id": 1, "duration": 3.5, "wav": "x.wav", "words": words,
                         "sentences": [{"text": "Popcorn pays more than the ticket.", "start": 0.0, "end": 2.9}]}]}
    short = {"hook_text": "POPCORN VS TICKET", "hook_audio": {"duration": 2.0, "wav": "h.wav",
             "sentences": [{"text": "Here is the math.", "start": 0.0, "end": 1.6}]}}
    out = hf_short.build(cfg, tmp_path, short, script, voice, [1], 2.0, 5.5)
    html = (out / "index.html").read_text()
    assert 'data-composition-id="short"' in html and "window.__timelines" in html
    assert "$9,810" in html and "POPCORN" in html and 'count("#n0", 9810.0, 19600.0, 0' in html
    plan = json.loads((out / "plan.json").read_text())
    assert plan["shots"][0]["t0"] == 0.0 and plan["shots"][-1]["t1"] >= 5.5
    assert plan["cards"][0]["t0"] >= 2.0                         # after the hook
    assert (out / "img" / "p000.jpg").exists() and (out / "img" / "p000_bg.jpg").exists()


def test_script_words_fix_mishearing_keep_digits():
    from ytauto.hf_short import script_words
    heard = [{"w": "the", "s": 0, "e": .1}, {"w": "arm,", "s": .1, "e": .2}, {"w": "fin", "s": .2, "e": .3},
             {"w": "dreams,", "s": .3, "e": .4}, {"w": "costs", "s": .4, "e": .5}, {"w": "$10,000.", "s": .5, "e": .9}]
    out = script_words(heard, "The arm and dreams, costs ten thousand dollars.")
    assert [w["w"] for w in out] == ["the", "arm,", "and", "dreams,", "costs", "$10,000."]
    assert out[2]["s"] == .2


def test_caption_fixes_unequal_mishearing_and_split_numbers():
    from ytauto.hf_short import script_words
    heard = [{"w": "Kelly", "s": 0, "e": .3}, {"w": "Bluebug", "s": .3, "e": .9}, {"w": "says", "s": .9, "e": 1.1},
             {"w": "$56", "s": 1.1, "e": 1.5}, {"w": ",221.", "s": 1.5, "e": 2.0}]
    out = script_words(heard, "Kelly Blue Book says fifty-six thousand two hundred twenty-one dollars.")
    assert [w["w"] for w in out] == ["Kelly", "Blue", "Book", "says", "$56,221."]
    assert out[1]["s"] == .3 and out[2]["e"] == .9 and out[-1]["e"] == 2.0


def test_longest_hold():
    from ytauto.hf_short import longest_hold
    sh = [{"img": "a", "t0": 0, "t1": 6}, {"img": "a", "t0": 6, "t1": 15}, {"img": "b", "t0": 15, "t1": 18}]
    assert longest_hold(sh) == 15


def test_fuzzy_fix_next_to_number():
    from ytauto.hf_short import script_words
    heard = [{"w": "In", "s": 0, "e": .2}, {"w": "October,", "s": .2, "e": .6}, {"w": "2026,", "s": .6, "e": 1.2},
             {"w": "Kelly", "s": 1.2, "e": 1.5}, {"w": "Bluebug", "s": 1.5, "e": 2.1}, {"w": "says", "s": 2.1, "e": 2.3}]
    out = script_words(heard, "In October twenty twenty-six, Kelley Blue Book says the average.")
    assert [w["w"] for w in out] == ["In", "October,", "2026,", "Kelley", "Blue", "Book", "says"]


def test_graphics_composition_over_clip(tmp_path):
    import cv2
    from ytauto.config import load_config
    from ytauto import hf_graphics
    cfg = load_config(channel="money-behind-brands")
    img = tmp_path / "a.jpg"
    cv2.imwrite(str(img), (np.random.rand(512, 1024, 3) * 255).astype("uint8"))
    clip = tmp_path / "clean.mp4"
    clip.write_bytes(b"x" * 100)
    words = [{"w": w, "s": i * 0.5, "e": i * 0.5 + 0.4} for i, w in enumerate("Wei pays nine thousand dollars today.".split())]
    sc = {"id": 3, "narration": "Wei pays nine thousand dollars today.",
          "beats": [{"at": 0, "type": "scene", "scene": "x", "img": str(img)},
                    {"at": 0, "type": "number", "value": 9810, "prefix": "$", "label": "Seagull price", "word": "nine",
                     "tally": True, "from": 0},
                    {"at": 0, "type": "versus", "title": "Price", "word": "today",
                     "left": {"label": "China", "value": "$9,810"}, "right": {"label": "US", "value": "$56,221"}}]}
    sv = {"id": 3, "duration": 4.0, "words": words, "sentences": [{"text": sc["narration"], "start": 0.0, "end": 3.0}]}
    assert hf_graphics.has_cards(sc)
    cards = hf_graphics.build(cfg, tmp_path / "hf", clip, sc, sv, 3)
    html = (tmp_path / "hf" / "index.html").read_text()
    assert 'src="clip.mp4"' in html and 'data-duration="4.000"' in html
    assert any(c["type"] == "number" and c["side"] == "top-left" for c in cards)
    assert "VS" in html and "$56,221" in html
    assert all(0 <= c["t0"] < c["t1"] <= 4.0 for c in cards)
    assert not hf_graphics.has_cards({"beats": [{"type": "scene"}]})


def test_hook_picture_differs_from_first_scene(tmp_path):
    from ytauto.agents.editor import _hook_picture
    a, b = tmp_path / "a.jpg", tmp_path / "b.jpg"
    a.write_bytes(b"x"); b.write_bytes(b"x")
    scenes = {1: {"beats": [{"type": "scene", "img": str(a)}]}, 2: {"beats": [{"type": "scene", "img": str(b)}]}}
    assert _hook_picture(scenes, [1, 2]) == str(b)
    assert _hook_picture({1: {"beats": [{"type": "scene", "img": str(a)}]}}, [1]) == str(a)
    assert _hook_picture({1: {"beats": [{"type": "number"}]}}, [1]) is None
