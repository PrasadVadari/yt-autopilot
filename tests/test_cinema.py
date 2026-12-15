from pathlib import Path

from PIL import Image

from ytauto import aiart, cinema
from ytauto.agents.motion_prompt import check_beats, motionize, shots_doc
from ytauto.config import load_config


def _imgs(tmp_path):
    out = []
    for i, c in enumerate(["red", "blue", "green"]):
        p = tmp_path / f"i{i}.jpg"
        Image.new("RGB", (1024, 512), c).save(p)
        out.append(str(p))
    return out


def test_cinema_shots_dissolve_overlay_and_vertical(tmp_path):
    cfg = load_config(channel="dhande")
    a, b, c = _imgs(tmp_path)
    beats = [{"at": 0, "type": "scene", "img": a}, {"at": 1, "type": "number", "value": 6, "suffix": "%", "img": a},
             {"at": 2, "type": "scene", "img": b}, {"at": 3, "type": "scene"}]
    st = [(0, 3), (3.2, 6), (6.2, 9), (9.2, 12)]
    sc = cinema.CinemaScene(cfg.fonts_dir, "paper", beats, st, 12.5, ["a", "b", "c", "d"])
    assert sc.has_art and [s.img.name for s in sc.shots] == ["i0.jpg", "i0.jpg", "i1.jpg", "i1.jpg"]
    f0 = sc.frame_array(1.0)
    assert f0.shape == (1080, 1920, 3) and f0[540, 960, 0] > 200            # red picture
    assert sc.frame_array(4.5).mean() < f0.mean()                            # dimmed under the number
    mid = sc.frame_array(6.2)                                                # half way red -> blue
    assert mid[540, 960, 0] > 30 and mid[540, 960, 2] > 90   # old shot was dimmed under its number
    v = cinema.CinemaScene(cfg.fonts_dir, "paper", beats, st, 12.5, size=(1080, 1920))
    assert v.frame_array(1.0).shape == (1920, 1080, 3)


def test_cinema_without_pictures_falls_back_to_motion(tmp_path):
    cfg = load_config(channel="dhande")
    sc = cinema.CinemaScene(cfg.fonts_dir, "paper", [{"at": 0, "type": "scene", "scene": "x"}], [(0, 2)], 2)
    assert not sc.has_art and sc.frame_array(0.5).shape == (1080, 1920, 3)


def test_shot_prompts_and_checks():
    doc = shots_doc("hi")
    assert '"scene"' in doc and "narrator" in doc and "India" in doc
    sc = {"id": 1, "beats": [{"at": 0, "type": "scene", "scene": "wide shot of a busy bank branch counter in Mumbai with customers queuing", "char": False},
                             {"at": 1, "type": "headline", "text": "x"}, {"at": 1, "type": "scene", "scene": "a bank"},
                             {"at": 1, "type": "number", "value": 5}]}
    p = check_beats(sc, 2, cinema=True)
    assert not any("beat 4" in x for x in p)   # overlays need no picture description
    assert any("type must be scene" in x for x in p) and any("'scene' must describe" in x for x in p)
    nar = Path("/x/n.jpg")
    cast = {"neha": ("Neha", "a woman in a teal kurti", Path("/x/neha.jpg"))}
    prompt, refs = aiart.shot_prompt({"scene": "the narrator explains a bill to Neha", "char": True, "cast": ["neha"]},
                                     "a man", nar, cast)
    assert refs == [nar, Path("/x/neha.jpg")] and "the host explains" in prompt
    assert "image 0 (a man)" in prompt and "Neha is the person in image 1" in prompt
    assert aiart.shot_prompt({"scene": "a busy port"}, "a man", nar, cast) == (f"a busy port. {aiart.CLEAN}", [])


def test_make_shots_attach_only(tmp_path, monkeypatch):
    monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID", raising=False)
    cfg = load_config(channel="dhande")
    (tmp_path / "art").mkdir()
    Image.new("RGB", (10, 10)).save(tmp_path / "art" / "s001_00.jpg")
    script = {"scenes": [{"id": 1, "beats": [{"at": 0, "scene": "a b c"}, {"at": 1, "scene": "d e f"}]}]}
    rep = aiart.make_shots(cfg, script, tmp_path, attach_only=True)
    b0, b1 = script["scenes"][0]["beats"]
    assert rep["reused"] == 1 and "img" in b0 and b1.get("reuse") and b1["img"] == b0["img"]   # reuses, no new art


def test_cinema_thumbnail(tmp_path):
    from ytauto.thumb_cinema import make_cinema_thumbnail
    cfg = load_config(channel="money-behind-brands")
    a, _, _ = _imgs(tmp_path)
    sc = {"scenes": [{"id": 1, "beats": [{"img": a, "char": False}]}]}
    p = make_cinema_thumbnail(cfg, tmp_path, "EMPTY ROOMS STILL RICH?", "RICH?", sc)
    assert Image.open(p).size == (1280, 720)
    assert make_cinema_thumbnail(cfg, tmp_path / "x", "A", "", {"scenes": []}) is None


def test_retention_drop_points_name_the_sentence():
    from ytauto.agents.analytics import drop_points
    # YouTube gives 100 evenly spaced points; a slow fall everywhere and one cliff at 52-53 %
    curve = [(i / 100, 1.0 - 0.003 * i - (0.2 if i >= 53 else 0)) for i in range(101)]
    voice = {"scenes": [{"duration": 60, "sentences": [{"text": "hook", "start": 0, "end": 20},
                                                       {"text": "slow setup", "start": 20, "end": 60}]},
                        {"duration": 60, "sentences": [{"text": "boring list", "start": 0, "end": 60}]}]}
    d = drop_points(curve, 120, voice)
    big = max(d, key=lambda x: x["lost_pct"])
    assert big["said"] == "boring list" and big["lost_pct"] == 20.3 and len(d) == 3


def test_topic_queue_used_in_order():
    from ytauto.agents.research import next_queued_topic
    cfg = load_config(channel="money-behind-brands").with_overrides(
        {"channel.topic_queue": [{"topic": "How gyms make money", "angle": "a", "must_check": ["x"]},
                                 {"topic": "Why theaters lose on movies", "angle": "b"}]})
    q = next_queued_topic(cfg, [])
    assert q["topic"] == "How gyms make money" and "VERIFY" in q["angle"]
    assert next_queued_topic(cfg, ["How gyms make money"])["topic"] == "Why theaters lose on movies"
    assert next_queued_topic(cfg, ["How gyms make money", "Why theaters lose on movies"]) is None


def test_thumbnail_v2_styles(tmp_path):
    from ytauto.thumb_cinema import make_thumbnail_v2, _styled_line, STYLES
    cfg = load_config(channel="money-behind-brands")
    a, _, _ = _imgs(tmp_path)
    (tmp_path / "art").mkdir()
    Image.open(a).resize((1280, 720)).save(tmp_path / "art" / "thumb_v2.jpg")
    for st in STYLES:
        assert _styled_line(cfg.fonts_dir, "WANTS YOU", st, 90).width > 100
    p = make_thumbnail_v2(cfg, tmp_path, {"thumbnail_idea": {
        "lines": [{"text": "$15 gym", "style": "plain"}, {"text": "wants you", "style": "box_red"},
                  {"text": "to quit", "style": "outline_yellow"}], "sticker": "$15/MO", "arrow": True}})
    assert Image.open(p).size == (1280, 720)
    assert make_thumbnail_v2(cfg, tmp_path, {"thumbnail_idea": {"text": "old style"}}) is None


def test_guard_hours_per_channel():
    cfg = load_config(channel="money-behind-brands")
    assert float(cfg.get("limits.min_hours_between_videos")) == 18
    assert float(load_config(channel="dhande").get("limits.min_hours_between_videos", 30)) == 30


def test_queued_topic_becomes_the_title(tmp_path):
    import json
    from ytauto.agents.package import queued_title, title_case
    assert title_case("How gyms make money from people who never show up") == \
        "How Gyms Make Money From People Who Never Show Up"
    (tmp_path / "topic.json").write_text(json.dumps({"chosen": {"topic": "The real cost of Christmas in America",
                                                                "score": "queued"}}))
    assert queued_title(tmp_path) == "The Real Cost of Christmas in America"
    (tmp_path / "topic.json").write_text(json.dumps({"chosen": {"topic": "x", "score": 8}}))
    assert queued_title(tmp_path) == ""


def test_make_shots_spreads_a_small_budget_over_every_scene(tmp_path, monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "a")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "t")
    made = []

    def fake_generate(prompt, out, **kw):
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (10, 10)).save(out)
        made.append(Path(out).name)
        return out
    monkeypatch.setattr(aiart, "generate", fake_generate)
    cfg = load_config(channel="money-behind-brands").with_overrides(
        {"art.max_neurons_per_video": aiart.cost(aiart.KLEIN, 1024, 512, 1) * 6 + 1})
    script = {"scenes": [{"id": s, "beats": [{"at": k, "type": "scene", "scene": f"shot {s}-{k} of a busy place"}
                                              for k in range(5)]} for s in range(1, 5)]}
    rep = aiart.make_shots(cfg, script, tmp_path)
    assert rep["planned"] == 6 and len(made) == 6
    assert {m[:4] for m in made} == {"s001", "s002", "s003", "s004"}     # every scene has its own first picture
    beats = [b for sc in script["scenes"] for b in sc["beats"]]
    assert all(b.get("img") for b in beats)                             # nobody left without a picture


def test_skip_nights_blocks_production(monkeypatch):
    from datetime import datetime, timezone
    from ytauto import cloud
    import ytauto.cloud as cmod

    class FakeDT(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 15, 16, 40, tzinfo=timezone.utc)      # Tue 22:10 IST
    monkeypatch.setattr(cmod, "datetime", FakeDT)
    monkeypatch.setattr(cmod, "is_paused", lambda db, check_global=True: False)
    cfg = load_config(channel="receipt-math").with_overrides({"limits.skip_nights": ["2026-12-15"]})
    assert "kept free" in cloud.produce_blocker(cfg, db=None)


def test_numbers_are_small_cards_and_rare(tmp_path):
    from ytauto.agents.quality import check_script
    cfg = load_config(channel="money-behind-brands")
    a, _, _ = _imgs(tmp_path)
    beats = [{"at": 0, "type": "scene", "img": a}, {"at": 1, "type": "number", "value": 15, "prefix": "$", "img": a}]
    sc = cinema.CinemaScene(cfg.fonts_dir, "kraft", beats, [(0, 3), (3.2, 6)], 6.5, ["a", "b"])
    f = sc.frame_array(5.0)
    assert f[540, 1700][0] > 180          # the red picture stays bright on the right (no full-screen dim)
    script = {"scenes": [{"id": i, "narration": "x " * 60, "beats": [{"at": 0, "type": "number", "value": 1}]}
                         for i in range(1, 11)]}
    assert any("overlays - at most 8" in p for p in check_script(cfg, script, []))


def test_thin_overlays_keeps_eight_spread_out():
    script = {"scenes": [{"id": i, "beats": [{"type": "number", "value": i}, {"type": "scene"}]} for i in range(20)]}
    assert aiart.thin_overlays(script, 8) == 12
    kept = [sc["id"] for sc in script["scenes"] if sc["beats"][0]["type"] == "number"]
    assert len(kept) == 8 and kept[0] < 3 and kept[-1] > 16


def test_probe_reports_used_up(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "a")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "t")

    class R:
        status_code, text = 429, "you have used up your daily free allocation"

    class S:
        def post(self, *a, **k):
            return R()
    ok, msg = aiart.probe(session=S())
    assert not ok and "used up" in msg


def test_same_picture_is_one_continuous_shot_not_a_cropped_repeat(tmp_path):
    # 15 Dec (Prasad): a picture shown full and then cropped looked like a repeat
    cfg = load_config(channel="dhande")
    a, b, _ = _imgs(tmp_path)
    beats = [{"at": 0, "type": "scene", "img": a}, {"at": 1, "type": "scene", "keep": True},
             {"at": 2, "type": "scene", "img": b}]
    sc = cinema.CinemaScene(cfg.fonts_dir, "paper", beats, [(0, 3), (3.2, 6), (6.2, 9)], 9.5, ["a", "b", "c"])
    s0, s1 = sc.shots[0], sc.shots[1]
    assert s0.img == s1.img and (s0.g0, s0.g1, s0.move) == (s1.g0, s1.g1, s1.move)
    assert all(s.move not in cinema.CLOSE for s in sc.shots)
    # the camera does not jump where the 2nd sentence starts
    import numpy as np
    d = np.abs(sc.frame_array(s1.t0 - 0.02).astype(int) - sc.frame_array(s1.t0 + 0.02).astype(int)).mean()
    assert d < 3


def test_picture_budget_rule_and_keep(tmp_path):
    from ytauto.agents.motion_prompt import check_pictures, new_picture_beats
    assert "keep" in shots_doc("en") and "60 pictures" in shots_doc("en")
    sc = {"id": 1, "beats": [{"at": 0, "type": "scene", "scene": "a woman at a shop counter paying with a card"}]
          + [{"at": i, "type": "scene", "keep": True} for i in range(1, 4)]}
    assert check_beats(sc, 4, cinema=True) == []                 # keep beats need no picture description
    many = {"scenes": [{"id": k, "beats": [{"at": 0, "type": "scene"}, {"at": 1, "type": "scene"}]}
                       for k in range(40)]}
    assert new_picture_beats(many) == 80 and check_pictures(many, 60)
    assert new_picture_beats({"scenes": [sc]}) == 1


def test_one_video_a_day_gets_the_whole_picture_budget():
    from ytauto.agents.motion_prompt import max_pictures
    for ch in ("money-behind-brands", "receipt-math"):
        cfg = load_config(channel=ch)
        assert max_pictures(cfg) >= 110
    assert "116 pictures" in motionize("x BOARD = what the pen y", "en", True, 116)
    a = load_config(channel="money-behind-brands").get("production.days")
    b = load_config(channel="receipt-math").get("production.days")
    assert not set(a) & set(b) and len(set(a) | set(b)) == 7     # the two channels take turns, a video every day


def test_parallax_uses_depth_and_moves_near_things_more(tmp_path):
    import numpy as np
    cfg = load_config(channel="dhande")
    a, _, _ = _imgs(tmp_path)
    im = np.zeros((512, 1024, 3), np.uint8)
    im[:, ::40] = 255                                            # stripes to see movement
    import cv2
    cv2.imwrite(a, im)
    dep = np.zeros((512, 1024), np.uint8)
    dep[:, 512:] = 255                                           # right half is "near"
    cv2.imwrite(str(Path(a).with_name(Path(a).stem + "_depth.png")), dep)
    sc = cinema.CinemaScene(cfg.fonts_dir, "paper", [{"at": 0, "type": "scene", "img": a, "camera": "pan-right"}],
                            [(0, 4)], 4.0, ["a"])
    f0, f1 = sc.frame_array(0.2), sc.frame_array(3.8)
    assert sc._depth.get(str(Path(a))) is not None and f0.shape == (1080, 1920, 3)
    assert np.abs(f0.astype(int) - f1.astype(int)).mean() > 1


def test_pictures_never_ask_for_written_words_and_flagged_ones_are_redrawn(tmp_path, monkeypatch):
    # 15 Dec (Prasad): gibberish text on a phone, a host with three hands
    s = aiart.clean_scene('A phone screen showing a bill labeled "Monthly payment", the host shrugs')
    assert "Monthly" not in s and "shrugs" in s
    p, _ = aiart.shot_prompt({"scene": "a phone on a desk"}, "", None, None)
    assert "two hands" in p and "No text" in p
    from ytauto import picture_check

    class R:
        status_code = 200

        def __init__(self, raw):
            self.raw = raw

        def json(self):
            import json
            return {"candidates": [{"content": {"parts": [{"text": json.dumps(self.raw)}]}}]}

    class S:
        def __init__(self, raws):
            self.raws = list(raws)

        def post(self, *a, **k):
            return R(self.raws.pop(0))
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    img = tmp_path / "a.jpg"
    img.write_bytes(b"\xff\xd8fake")
    bad = picture_check.check(img, session=S([{"extra_limbs": True, "bad_hands": False, "gibberish_text": True}]),
                              pause=0)
    assert bad["ok"] is False and set(bad["problems"]) == {"extra_limbs", "gibberish_text"}
    good = picture_check.check(img, session=S([{"extra_limbs": False, "bad_hands": False, "gibberish_text": False}]),
                               pause=0)
    assert good["ok"] is True
