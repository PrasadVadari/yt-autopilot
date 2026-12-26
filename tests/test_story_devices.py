"""16 Dec (Prasad: hold the viewer): fast hook, running total, host reactions, sounds."""
from pathlib import Path

import numpy as np
from PIL import Image

from ytauto import aiart, cinema, sfx
from ytauto.agents.motion_prompt import check_beats, shots_doc
from ytauto.config import load_config


def _img(tmp_path, name, color):
    p = tmp_path / name
    Image.new("RGB", (1024, 512), color).save(p)
    return str(p)


def test_running_total_counts_up_under_one_label_and_is_not_thinned():
    cfg = load_config(channel="receipt-math")
    beats = [{"at": 0, "type": "number", "tally": True, "value": 890, "label": "Maya's bill"},
             {"at": 1, "type": "number", "value": 4.2, "suffix": "%"},
             {"at": 2, "type": "number", "tally": True, "value": 1018, "label": "other label"},
             {"at": 3, "type": "scene", "tally": True, "scene": "x"}]
    script = {"scenes": [{"id": 1, "beats": beats}]}
    rep = aiart.prepare_beats(cfg, script)
    assert rep["tally"] == 2
    assert beats[2]["from"] == 890 and beats[2]["label"] == "MAYA'S BILL" and beats[0]["label"] == "MAYA'S BILL"
    assert "tally" not in beats[3]                                    # a tally must be a number
    many = {"scenes": [{"id": 1, "beats": [{"type": "number", "value": i} for i in range(12)]
                        + [{"type": "number", "value": 99, "tally": True}]}]}
    aiart.thin_overlays(many, 8)
    assert many["scenes"][0]["beats"][-1]["type"] == "number"           # running total survives thinning


def test_reaction_attached_only_when_picture_exists(tmp_path, monkeypatch):
    cfg = load_config(channel="receipt-math")
    monkeypatch.setattr(aiart, "reactions_dir", lambda c: tmp_path)
    _img(tmp_path, "shock.jpg", "white")
    beats = [{"type": "number", "value": 1, "react": "shock"}, {"type": "number", "value": 2, "react": "laugh"},
             {"type": "number", "value": 3, "react": "dance"}]
    rep = aiart.prepare_beats(cfg, {"scenes": [{"id": 1, "beats": beats}]})
    assert rep["react"] == 1 and beats[0]["react_img"].endswith("shock.jpg")
    assert "react_img" not in beats[1] and "react_img" not in beats[2]
    assert aiart.wanted_reactions({"scenes": [{"beats": beats}]}) == ["shock", "laugh"]
    art = tmp_path / "art"
    art.mkdir()
    _img(art, "react_laugh.jpg", "white")                               # made earlier in this run
    aiart.prepare_beats(cfg, {"scenes": [{"id": 1, "beats": beats}]}, art)
    assert beats[1]["react_img"].endswith("react_laugh.jpg")


def test_reaction_cut_keeps_the_card_and_comes_back(tmp_path):
    cfg = load_config(channel="dhande")
    a, b, r = _img(tmp_path, "a.jpg", "red"), _img(tmp_path, "b.jpg", "blue"), _img(tmp_path, "r.jpg", "white")
    beats = [{"at": 0, "type": "scene", "img": a},
             {"at": 1, "type": "number", "value": 890, "prefix": "$", "react": "shock", "react_img": r},
             {"at": 2, "type": "scene", "img": b}]
    sc = cinema.CinemaScene(cfg.fonts_dir, "paper", beats, [(0, 3), (3.2, 9), (9.2, 12)], 12.5, ["a", "b", "c"])
    kinds = [(s.kind, Path(s.img).name) for s in sc.shots]
    assert kinds == [("", "a.jpg"), ("", "a.jpg"), ("reaction", "r.jpg"), ("return", "a.jpg"), ("", "b.jpg")]
    card, react, back = sc.shots[1], sc.shots[2], sc.shots[3]
    assert abs(react.t0 - (card.card_t0 + cinema.REACT_AFTER)) < 1e-6 and react.t1 - react.t0 <= cinema.REACT_LEN + 1e-6
    f = sc.frame_array(react.t0 + 0.6)
    assert f[540, 1500].mean() > 200                                    # the white reaction face is on screen
    assert f[1000, 200].mean() < 200                                    # and the card is still drawn (dark glass)
    ev = sc.sfx_events()
    assert [e["kind"] for e in ev].count("react") == 1
    assert [e["kind"] for e in ev].count("ding") == 1                   # the card sounds once, not 3 times


def test_no_reaction_when_the_shot_is_too_short(tmp_path):
    cfg = load_config(channel="dhande")
    a, b, r = _img(tmp_path, "a.jpg", "red"), _img(tmp_path, "b.jpg", "blue"), _img(tmp_path, "r.jpg", "white")
    beats = [{"at": 0, "type": "scene", "img": a},
             {"at": 1, "type": "number", "value": 5, "react": "shock", "react_img": r},
             {"at": 2, "type": "scene", "img": b}]
    sc = cinema.CinemaScene(cfg.fonts_dir, "paper", beats, [(0, 3), (3.2, 5.0), (5.2, 8)], 8.5, ["a", "b", "c"])
    assert all(s.kind == "" for s in sc.shots)


def test_tally_sits_top_left_and_rings_the_register(tmp_path):
    cfg = load_config(channel="dhande")
    a = _img(tmp_path, "a.jpg", "red")
    beats = [{"at": 0, "type": "scene", "img": a}, {"at": 1, "type": "number", "value": 890, "tally": True,
                                                    "label": "MAYA'S BILL"},
             {"at": 2, "type": "number", "value": 4}]
    sc = cinema.CinemaScene(cfg.fonts_dir, "paper", beats, [(0, 3), (3.2, 6), (6.2, 9)], 9.5, ["a", "b", "c"])
    sides = [s.card_side for s in sc.shots if s.beat is not None]
    assert sides == ["top-left", "bottom-left"]
    kinds = [e["kind"] for e in sc.sfx_events()]
    assert "chaching" in kinds and kinds.count("ding") == 1
    for k in ("chaching", "react"):
        x = sfx.make(k)
        assert 0.05 < np.abs(x).max() <= 0.35                              # quiet, under the voice


def test_hook_pictures_are_drawn_first_and_rules_are_in_the_prompt(tmp_path):
    d = shots_doc("en", 110)
    assert "FAST HOOK" in d and "RUNNING TOTAL" in d and "HOST REACTIONS" in d
    sc = {"id": 1, "beats": [{"at": 0, "type": "number", "value": 5, "tally": True},
                             {"at": 0, "type": "number", "value": 5, "react": "dance"}]}
    probs = check_beats(sc, 1, cinema=True)
    assert any("react must be" in p for p in probs)


def test_reaction_uses_the_time_the_same_picture_keeps_going(tmp_path):
    cfg = load_config(channel="dhande")
    a, b, r = _img(tmp_path, "a.jpg", "red"), _img(tmp_path, "b.jpg", "blue"), _img(tmp_path, "r.jpg", "white")
    beats = [{"at": 0, "type": "scene", "img": a},
             {"at": 1, "type": "number", "value": 5, "react": "shock", "react_img": r},
             {"at": 2, "type": "scene", "keep": True},
             {"at": 3, "type": "scene", "img": b}]
    sc = cinema.CinemaScene(cfg.fonts_dir, "paper", beats, [(0, 3), (3.2, 5.0), (5.2, 9), (9.2, 12)], 12.5,
                            ["a", "b", "c", "d"])
    r_shot = [s for s in sc.shots if s.kind == "reaction"][0]
    assert abs((r_shot.t1 - r_shot.t0) - cinema.REACT_LEN) < 1e-6         # full length, not squeezed to 0.9 s
    assert [s.kind for s in sc.shots][-2:] == ["return", ""]


def test_make_shots_plans_hook_first_makes_reactions_once_and_redraws_flagged(tmp_path, monkeypatch):
    from ytauto import picture_check
    cfg = load_config(channel="receipt-math")
    made = []

    def fake_generate(prompt, out, **k):
        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 32), "white").save(out)
        made.append((out.name, prompt))
        k["budget"].add(aiart.cost(aiart.KLEIN, 1024, 512, 1)) if hasattr(k.get("budget"), "add") else None
        return out
    monkeypatch.setattr(aiart, "enabled", lambda: True)
    monkeypatch.setattr(aiart, "generate", fake_generate)
    monkeypatch.setattr(aiart, "reactions_dir", lambda c: tmp_path / "none")
    monkeypatch.setattr(picture_check, "enabled", lambda: True)
    calls = {"n": 0}

    def fake_check(p, **k):
        calls["n"] += 1
        bad = Path(p).name == "s002_00.jpg"                              # first look at this one: third hand
        return {"ok": not bad, "problems": ["extra_limbs"] if bad else [], "raw": {}, "model": "x"}
    monkeypatch.setattr(picture_check, "check", fake_check)
    beats1 = [{"at": i, "type": "scene", "scene": f"normal shot number {i} of the story in a room"} for i in range(6)]
    beats1 += [{"at": i, "type": "scene", "hook": True, "word": "x", "scene": f"hook shot {i} quick cut in a room"}
               for i in range(6)]
    beats2 = [{"at": 0, "type": "scene", "scene": "second scene first picture in a kitchen with a woman"},
              {"at": 1, "type": "number", "value": 890, "tally": True, "react": "shock"}]
    script = {"scenes": [{"id": 1, "beats": beats1}, {"id": 2, "beats": beats2}]}
    # budget for only 9 pictures: the 6 hook cuts + scene firsts must win
    monkeypatch.setattr(aiart, "Budget", lambda path, limit: _B(9 * aiart.cost(aiart.KLEIN, 1024, 512, 1) + 1))
    rep = aiart.make_shots(cfg, script, tmp_path)
    names = [n for n, _ in made]
    assert "react_shock.jpg" in names and names.count("react_shock.jpg") == 1
    assert all(b.get("img") for b in beats1 if b.get("hook"))         # every hook cut got its own picture
    assert beats2[0].get("img") and beats2[1]["react_img"].endswith("react_shock.jpg")
    # budget too small for every shot: pictures first, no redraws (16 Dec: 27 redraws starved the ending)
    assert rep["redrawn"] == 0 and rep["still_bad"] == 1
    # plenty of budget: the flagged picture is redrawn once
    for b in beats1 + beats2:
        b.pop("img", None)
    for f in tmp_path.glob("art/*.jpg"):
        f.unlink()
    made.clear()
    monkeypatch.setattr(aiart, "Budget", lambda path, limit: _B(40 * aiart.cost(aiart.KLEIN, 1024, 512, 1)))
    rep = aiart.make_shots(cfg, script, tmp_path)
    assert rep["redrawn"] == 1 and any(n == "s002_00_v2.jpg" for n in [n for n, _ in made])


def test_generation_order_spreads_a_shortage():
    order = aiart.generation_order(set(range(20)), hooks=[0, 1], firsts=[0, 10])
    assert order[:3] == [0, 1, 10]
    tail = order[3:]
    first_half = sorted(tail[:len(tail) // 2])
    assert max(b - a for a, b in zip(first_half, first_half[1:])) <= 4   # what gets drawn first covers the video


class _B:
    def __init__(self, left):
        self._left, self._used = left, 0.0

    def left(self):
        return self._left - self._used

    def _load(self):
        return {"used": self._used}

    def add(self, n):
        self._used += n


def test_depth_gives_up_after_one_failed_download(tmp_path, monkeypatch):
    from ytauto import depth
    calls = {"n": 0}

    def boom(*a, **k):
        calls["n"] += 1
        raise OSError("no network")
    import requests
    monkeypatch.setattr(depth, "MODEL", tmp_path / "m.onnx")
    monkeypatch.setattr(depth, "_sess", None)
    monkeypatch.setattr(depth, "_broken", "")
    monkeypatch.setattr(requests, "get", boom)
    for i in range(5):
        p = Path(_img(tmp_path, f"p{i}.jpg", "red"))
        assert depth.estimate(p) is None
    assert calls["n"] == 1


def test_a_card_right_after_a_picture_is_never_dropped_and_stays_readable(tmp_path):
    # 16 Dec: the $1,018 running total came 0.7 s after the scene's first picture and was merged away
    cfg = load_config(channel="dhande")
    a, b = _img(tmp_path, "a.jpg", "red"), _img(tmp_path, "b.jpg", "blue")
    beats = [{"at": 0, "type": "scene", "img": a},
             {"at": 0, "type": "number", "value": 1018, "tally": True, "word": "thousand"},
             {"at": 1, "type": "scene", "img": b}]
    words = [{"w": "She", "s": 0.0, "e": 0.2}, {"w": "$1", "s": 0.6, "e": 0.8}, {"w": ",018", "s": 0.8, "e": 1.0},
             {"w": "Next", "s": 2.2, "e": 2.5}]
    sc = cinema.CinemaScene(cfg.fonts_dir, "paper", beats, [(0, 2.0), (2.2, 8)], 8.5, ["She paid 1018.", "Next."],
                            words=words)
    cards = [s for s in sc.shots if s.beat is not None]
    assert cards and abs(cards[0].t0 - 1.2) < 1e-6                     # moved, not dropped
    held = [s for s in cards if getattr(s, "held", False)]
    assert held and abs(held[0].card_until - (cards[0].card_t0 + cinema.CARD_MIN)) < 1e-6
    f_on, f_off = sc.frame_array(cards[0].card_t0 + 2.5), sc.frame_array(cards[0].card_t0 + cinema.CARD_MIN + 1.0)
    assert f_on[1000, 150].mean() < 100 and f_off[1000, 150, 2] > 200  # card over blue, then gone (blue again)


def test_inspector_fails_one_picture_that_stays_too_long(tmp_path):
    # 16 Dec: the last 1.5 minutes of the Christmas video showed one picture; this must never reach Prasad
    import json as _j
    from ytauto.agents.inspector import picture_hold
    cfg = load_config(channel="receipt-math")
    a, b = _img(tmp_path, "a.jpg", "red"), _img(tmp_path, "b.jpg", "blue")
    scenes = []
    for sid, beats, dur in ((1, [{"at": 0, "type": "scene", "img": a}, {"at": 1, "type": "scene", "img": b}], 8.0),
                            (2, [{"at": 0, "type": "scene", "img": b}, {"at": 1, "type": "scene", "img": b,
                                                                        "reuse": True}], 12.0)):
        sc = cinema.CinemaScene(cfg.fonts_dir, "paper", beats, [(0, dur / 2 - 0.2), (dur / 2, dur)], dur, ["x", "y"])
        clip = f"clips/scene_{sid:03d}.mp4"
        (tmp_path / "clips").mkdir(exist_ok=True)
        (tmp_path / (clip + ".holds.json")).write_text(_j.dumps(sc.holds()))
        scenes.append({"id": sid, "clip": clip, "duration": dur})
    (tmp_path / "visuals.json").write_text(_j.dumps({"scenes": scenes}))
    hold, prob = picture_hold(cfg, tmp_path)
    assert hold > 14 and "one picture stays" in prob                  # b: 4 s at the end of 1 + 12 s of scene 2
    scenes[1]["clip"] = "none.mp4"
    (tmp_path / "visuals.json").write_text(_j.dumps({"scenes": scenes}))
    assert picture_hold(cfg, tmp_path)[1] == ""


def test_hold_gate_works_after_the_clips_are_deleted(tmp_path):
    # 17 Dec: editor.cleanup_intermediates removes visuals/ before the inspector -> the gate saw nothing (0.0 s)
    import json as _j
    from ytauto.agents.inspector import picture_hold
    cfg = load_config(channel="receipt-math")
    h = {"longest": 30.0, "at": 2.0, "first": "a", "first_len": 2.0, "last": "a", "last_len": 30.0}
    (tmp_path / "visuals.json").write_text(_j.dumps({"scenes": [{"id": 1, "clip": "visuals/gone.mp4",
                                                                 "duration": 32.0, "holds": h}]}))
    hold, prob = picture_hold(cfg, tmp_path)
    assert hold == 30.0 and prob


def test_gemini_repeating_chunk_is_split_in_halves(monkeypatch):
    import numpy as np
    from ytauto import wordtime
    from ytauto.agents import voice as V
    cfg = load_config(channel="money-behind-brands")
    vb = V.Voice.__new__(V.Voice)
    vb.cfg = cfg
    calls = []

    def fake_chunk(text):
        calls.append(text.count("<long pause>") + 1)
        return np.full(1000, len(calls), dtype=np.float32)
    vb._gemini_chunk = fake_chunk
    # whole chunk (6 sentences) keeps repeating; the 3-sentence halves are fine
    monkeypatch.setattr(wordtime, "heard_ratio", lambda a, sr, chunk, model=None: 3.0 if len(chunk) > 3 else 1.0)
    monkeypatch.setattr(V.time if hasattr(V, "time") else __import__("time"), "sleep", lambda s: None)
    import time as _t
    monkeypatch.setattr(_t, "sleep", lambda s: None)
    parts = vb._clean_takes([f"Sentence {i}." for i in range(6)], True, 0)
    assert [len(c) for c, _ in parts] == [3, 3]
    assert calls == [6, 6, 3, 3]                                        # ask, ask again, then two halves


def test_window_blocker_waits_24h_after_heavy_run():
    from datetime import datetime, timezone
    from ytauto import aiart
    runs = [
        {"status": "completed", "run_started_at": "2026-12-21T16:40:19Z", "updated_at": "2026-12-21T17:38:16Z"},  # heavy
        {"status": "completed", "run_started_at": "2026-12-20T23:44:16Z", "updated_at": "2026-12-20T23:46:00Z"},  # skip night
        {"status": "in_progress", "run_started_at": "2026-12-22T16:40:00Z", "updated_at": "2026-12-22T16:41:00Z"},
    ]
    at = lambda s: datetime.fromisoformat(s).replace(tzinfo=timezone.utc)
    assert aiart.window_blocker(at("2026-12-22T15:00:00"), runs)          # far less than a day after the start: wait
    assert aiart.window_blocker(at("2026-12-22T16:40:00"), runs) is None  # next night's 22:10 IST try: go
    # 26 Dec: a run that started late (02:56 IST) must not cost the next night: 22:10 waits, 00:10 goes
    late = [{"status": "completed", "run_started_at": "2026-12-25T21:26:00Z", "updated_at": "2026-12-25T22:18:00Z"}]
    assert aiart.window_blocker(at("2026-12-26T16:40:00"), late)
    assert aiart.window_blocker(at("2026-12-26T21:00:00"), late) is None
    assert aiart.window_blocker(at("2026-12-22T16:40:00"), []) is None
