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
