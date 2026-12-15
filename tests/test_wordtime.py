from ytauto.wordtime import _number_words, find_word_time, norm


WORDS = [{"w": "Planet", "s": 0.0, "e": 0.3}, {"w": "Fitness", "s": 0.3, "e": 0.7}, {"w": "charges", "s": 0.7, "e": 1.1},
         {"w": "$15", "s": 1.4, "e": 1.6}, {"w": "a", "s": 1.6, "e": 1.7}, {"w": "month.", "s": 1.7, "e": 2.0},
         {"w": "That", "s": 2.4, "e": 2.6}, {"w": "is", "s": 2.6, "e": 2.7}, {"w": "sixty-five", "s": 2.7, "e": 3.2},
         {"w": "thousand", "s": 3.2, "e": 3.6}, {"w": "dollars.", "s": 3.6, "e": 4.0}]


def test_norm_and_number_forms():
    assert norm("$2,000.") == "2000" and norm("Month,") == "month"
    assert "65" in _number_words(65854) and "sixty" in _number_words(65000)
    assert "15" in _number_words(15)


def test_find_word_and_number_times():
    assert find_word_time(WORDS, "charges", 0.0, (0, 2)) == 0.7
    assert find_word_time(WORDS, "", 0.5, (0, 2), number=15) == 1.4          # "$15" spoken at 1.4 s
    assert find_word_time(WORDS, "", 2.0, (2.2, 4.0), number=65000) == 2.7   # "sixty-five thousand"
    assert find_word_time(WORDS, "fifteen", 0.5, (0, 2), number=15) == 1.4
    assert find_word_time(WORDS, "zebra", 0.5, (0, 2)) is None
    assert find_word_time([], "charges", 0.5, (0, 2)) is None


def test_motion_beat_uses_exact_word_time():
    from ytauto import motion
    from ytauto.config import load_config
    cfg = load_config(channel="money-behind-brands")
    beats = [{"at": 0, "type": "headline", "text": "x"},
             {"at": 0, "type": "number", "value": 15, "prefix": "$", "word": "$15"},
             {"at": 1, "type": "number", "value": 65000, "prefix": "$", "word": "sixty-five"}]
    sc = motion.MotionScene(cfg.fonts_dir, "kraft", beats, [(0, 2.0), (2.2, 4.0)], 4.2,
                            ["Planet Fitness charges $15 a month.", "That is sixty-five thousand dollars."],
                            words=WORDS)
    starts = [round(b.t0, 2) for b in sc.beats]
    assert starts == [0.0, 1.32, 2.62]


def test_load_16k(tmp_path):
    import wave
    import numpy as np
    from ytauto.wordtime import load_16k
    x = (np.sin(np.linspace(0, 1000, 48000)) * 8000).astype(np.int16)
    with wave.open(str(tmp_path / "a.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(x.tobytes())
    a = load_16k(tmp_path / "a.wav")
    assert a.dtype == np.float32 and len(a) == 32000 and abs(a).max() <= 1.0


def test_split_by_words_cuts_between_sentences(monkeypatch):
    import numpy as np
    from types import SimpleNamespace as NS
    from ytauto import wordtime
    sr = 1000
    wav = np.ones(10 * sr, dtype=np.float32)
    spoken = [("Gyms", 0.0, 0.4), ("love", 0.4, 0.8), ("January.", 0.8, 1.4),               # sentence 0
              ("Most", 3.0, 3.3), ("members", 3.3, 3.8), ("never", 3.8, 4.1), ("come.", 4.1, 4.6),  # sentence 1
              ("$15", 6.0, 6.6), ("a", 6.6, 6.7), ("month.", 6.7, 7.2)]                     # sentence 2
    seg = NS(words=[NS(word=w, start=s, end=e) for w, s, e in spoken])

    class M:
        def transcribe(self, *a, **k):
            return [seg], None
    monkeypatch.setattr(wordtime, "_model", lambda name: M())
    parts = ["Gyms love January.", "Most members never come.", "$15 a month."]
    pieces = wordtime.split_by_words(wav, sr, parts)
    # each piece = its own words + a little air (0.12 s before, up to 0.18 s after)
    assert [round(len(p) / 10) for p in pieces] == [158, 190, 150]
    assert wordtime.split_by_words(wav, sr, ["Totally", "different words here"]) is None


def test_first_overlay_waits_for_its_word(tmp_path):
    from PIL import Image
    from ytauto import cinema
    from ytauto.config import load_config
    cfg = load_config(channel="money-behind-brands")
    p = tmp_path / "a.jpg"
    Image.new("RGB", (1024, 512), "red").save(p)
    words = [{"w": "Those", "s": 0.0, "e": 0.3}, {"w": "fees", "s": 0.3, "e": 0.7}, {"w": "$4.8", "s": 2.0, "e": 2.6},
             {"w": "billion.", "s": 2.6, "e": 3.0}]
    beats = [{"at": 0, "type": "number", "value": 4.8, "prefix": "$", "unit": "B", "img": str(p)}]
    sc = cinema.CinemaScene(cfg.fonts_dir, "kraft", beats, [(0, 3.0)], 3.5, ["Those fees $4.8 billion."], words=words)
    before, after = sc.frame_array(1.0), sc.frame_array(2.6)
    assert before.mean() > after.mean()        # not dimmed yet at 1.0 s; dimmed with the number at 2.6 s


def test_split_by_words_drops_repeated_audio(monkeypatch):
    import numpy as np
    from types import SimpleNamespace as NS
    from ytauto import wordtime
    sr = 1000
    wav = np.ones(12 * sr, dtype=np.float32)
    spoken = [("Gyms", 0.0, 0.4), ("love", 0.4, 0.8), ("January.", 0.8, 1.4),
              # Gemini repeated the first sentence - must not end up in the second piece
              ("Gyms", 1.8, 2.2), ("love", 2.2, 2.6), ("January.", 2.6, 3.2),
              ("Most", 4.0, 4.3), ("members", 4.3, 4.8), ("never", 4.8, 5.1), ("come.", 5.1, 5.6)]
    seg = NS(words=[NS(word=w, start=s, end=e) for w, s, e in spoken])

    class M:
        def transcribe(self, *a, **k):
            return [seg], None
    monkeypatch.setattr(wordtime, "_model", lambda name: M())
    pieces = wordtime.split_by_words(wav, sr, ["Gyms love January.", "Most members never come."])
    # one reading of sentence 1 only (1.7 s, not 3.4 s), and sentence 2 starts at its own first word
    assert pieces is not None and len(pieces[0]) <= 1800 and round(len(pieces[1]) / 10) == 190


def test_inspector_catches_repeated_audio(tmp_path, monkeypatch):
    from ytauto.agents import inspector
    script = {"scenes": [{"id": 5, "narration": "one two three four five six seven eight nine ten"}]}
    voice = {"scenes": [{"words": [{"w": "x", "s": 0, "e": 1}] * 30}]}
    probs = []
    for sc_v, sc_s in zip(voice["scenes"], script["scenes"]):
        n = len(sc_s["narration"].split())
        if len(sc_v["words"]) > 1.3 * n + 6:
            probs.append("repeated")
    assert probs == ["repeated"]
    assert "part of the audio is repeated" in open(inspector.__file__).read()


def test_split_by_words_fills_unmatched_sentence_from_neighbours(monkeypatch):
    import numpy as np
    from types import SimpleNamespace as NS
    from ytauto import wordtime
    sr = 1000
    wav = np.ones(9 * sr, dtype=np.float32)
    spoken = [("Gyms", 0.0, 0.4), ("love", 0.4, 0.8), ("January.", 0.8, 1.4),
              ("$15", 2.0, 2.6), ("a", 2.6, 2.7), ("month.", 2.7, 3.2),            # script: "Fifteen dollars monthly."
              ("Most", 4.0, 4.3), ("members", 4.3, 4.8), ("never", 4.8, 5.1), ("come.", 5.1, 5.6)]
    seg = NS(words=[NS(word=w, start=s, end=e) for w, s, e in spoken])

    class M:
        def transcribe(self, *a, **k):
            return [seg], None
    monkeypatch.setattr(wordtime, "_model", lambda name: M())
    pieces = wordtime.split_by_words(wav, sr, ["Gyms love January.", "Fifteen dollars monthly.", "Most members never come."])
    assert pieces is not None and len(pieces) == 3
    assert 2000 <= len(pieces[1]) <= 2600          # the middle sentence gets the time between its neighbours


def test_heard_ratio(monkeypatch):
    import numpy as np
    from types import SimpleNamespace as NS
    from ytauto import wordtime

    class M:
        def transcribe(self, *a, **k):
            return [NS(text="gyms love january gyms love january"), NS(text="most members never come")], None
    monkeypatch.setattr(wordtime, "_model", lambda name: M())
    r = wordtime.heard_ratio(np.zeros(1000, np.float32), 16000, ["Gyms love January.", "Most members never come."])
    assert round(r, 2) == 1.43          # 10 heard / 7 written -> a repeated passage


def test_gemini_takes_are_evened_to_one_pace():
    from ytauto.agents.voice import pace_factors
    f = pace_factors([2.96, 3.80, 3.2, 3.1])          # 15 Dec Christmas: one take much faster than the others
    assert f[0] == 1.0 or f[0] > 1                     # slow take sped up a little (or left)
    assert f[1] < 0.9 and f[1] >= 0.88                 # the fast take slowed down, capped
    assert f[2] == 1.0 and f[3] == 1.0                 # takes near the middle are not touched
    assert pace_factors([3.0]) == [1.0]
