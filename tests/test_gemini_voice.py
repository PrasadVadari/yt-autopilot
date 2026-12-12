import numpy as np
import pytest

from ytauto.agents import voice as V

SR = 24000


def _speech(sec, seed):
    rng = np.random.default_rng(seed)
    t = np.arange(int(sec * SR)) / SR
    # speech-like: tone with syllable bumps and tiny gaps (commas) inside a sentence
    env = 0.6 + 0.4 * np.sin(2 * np.pi * 4 * t) ** 2
    a = 0.3 * np.sin(2 * np.pi * 180 * t) * env + 0.02 * rng.standard_normal(len(t))
    k = int(len(a) * 0.5)
    a[k:k + int(0.08 * SR)] = 0  # short pause inside the sentence (comma)
    return a.astype(np.float32)


def test_split_by_longest_pauses():
    parts = ["पहला वाक्य थोड़ा लंबा है और इसमें कई शब्द हैं।", "दूसरा छोटा है।", "तीसरा वाक्य मध्यम लंबाई का है।"]
    secs = [3.2, 1.2, 2.2]
    gap = np.zeros(int(0.6 * SR), np.float32)
    wav = np.concatenate([_speech(secs[0], 1), gap, _speech(secs[1], 2), gap, _speech(secs[2], 3)])
    pieces = V.split_by_longest_pauses(wav, SR, parts)
    got = [len(p) / SR for p in pieces]
    for g, s in zip(got, secs):
        assert abs(g - (s + 0.3)) < 0.45  # each piece = its sentence + half the pause around it


def test_split_rejects_wrong_audio():
    parts = ["एक बहुत लंबा वाक्य जिसमें बहुत सारे शब्द हैं और जो लंबा चलता है।", "छोटा।"]
    wav = np.concatenate([_speech(0.4, 1), np.zeros(int(0.6 * SR), np.float32), _speech(4.0, 2)])
    with pytest.raises(RuntimeError):
        V.split_by_longest_pauses(wav, SR, parts)


def test_gemini_falls_back_to_kokoro_for_whole_video(monkeypatch, tmp_path):
    from ytauto.config import load_config
    cfg = load_config(channel="dhande").with_overrides({"voice.engine": "gemini"})
    v = V.Voice(cfg)
    monkeypatch.setattr(v, "_gemini_chunk", lambda text: (_ for _ in ()).throw(RuntimeError("quota")))
    rep = v._gemini_pregenerate(["पहला वाक्य। दूसरा वाक्य।"], tmp_path)
    assert v.engine == "kokoro" and v.voice == "hm_psi" and "gemini_error" in rep and not v.cache


def test_gemini_chunks_and_cache(monkeypatch, tmp_path):
    from ytauto.config import load_config
    cfg = load_config(channel="dhande").with_overrides({"voice.engine": "gemini", "voice.gemini_chunk_chars": 40})
    v = V.Voice(cfg)
    calls = []

    def fake(text):
        n = text.count("<long pause>") + 1
        calls.append(n)
        gap = np.zeros(int(0.6 * SR), np.float32)
        out = []
        for i in range(n):
            out += [_speech(1.5, i), gap]
        return np.concatenate(out[:-1])

    monkeypatch.setattr(v, "_gemini_chunk", fake)
    monkeypatch.setattr("time.sleep", lambda s: None)
    nar = ["पहला वाक्य यहाँ है। दूसरा वाक्य यहाँ है।", "तीसरा वाक्य यहाँ है। चौथा वाक्य यहाँ है।"]
    rep = v._gemini_pregenerate(nar, tmp_path)
    assert rep["engine"] == "gemini" and len(calls) >= 2 and sum(calls) == 4
    for nn in nar:
        for s in v.sentences_for(nn):
            assert v.synth(s).size > 0


def test_split_ignores_long_pause_inside_a_sentence():
    # the real failure (12 Dec): a dramatic pause inside a long sentence was longer than the pause after "मिलिए नेहा से।"
    parts = ["मिलिए नेहा से।", "नेहा पुणे में रहती हैं और हर महीने अपने होम लोन की किस्त भरती हैं, जो अब बढ़ने वाली है।",
             "क्यों?"]
    long1 = np.concatenate([_speech(2.6, 4), np.zeros(int(0.7 * SR), np.float32), _speech(2.6, 5)])
    small = np.zeros(int(0.35 * SR), np.float32)
    wav = np.concatenate([_speech(1.1, 1), small, long1, small, _speech(0.6, 2)])
    got = [len(p) / SR for p in V.split_by_longest_pauses(wav, SR, parts)]
    assert abs(got[0] - 1.3) < 0.3 and abs(got[1] - 6.25) < 0.4 and abs(got[2] - 0.75) < 0.3
