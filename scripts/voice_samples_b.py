"""Voice B (Chatterbox Multilingual) through the real voice pipeline, in variants, for Prasad's ears.
Feedback 6 Dec: B sounds best, but had a strange background sound and stopped early / rushed.
Fixes tried here (v2): speech length capped from the text (no babble after short sentences), very short
sentences spoken with their neighbour, trimmed at the silence, calmer settings, longer pauses, optional denoise.
Usage: CHATTERBOX_PYTHON=/tmp/cb/bin/python python scripts/voice_samples_b.py /tmp/samples"""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ytauto.agents.voice import Voice  # noqa: E402
from ytauto.config import load_config  # noqa: E402

TEXT = ("रोहित ने एक करोड़ रुपये का फ़्लैट बुक किया। उसे लगा, सारा पैसा बिल्डर की जेब में जा रहा है। "
        "लेकिन एक आम हिसाब देखिए। ईंट, सीमेंट और मज़दूरी? सिर्फ़ तीस लाख। चालीस लाख तो ज़मीन खा गई। "
        "और बिल्डर का मुनाफ़ा? लगभग सात लाख। तो असली कमाई किसकी हुई? "
        "उस बैंक की, जिससे रोहित ने अस्सी लाख का लोन लिया। बीस साल में रोहित बैंक को ब्याज के तौर पर "
        "एक करोड़ आठ लाख रुपये देगा। यानी फ़्लैट की कीमत से भी ज़्यादा। सोचिए, असली मालिक कौन है?")

VARIANTS = {
    "B1_naya_default": {"params": {"exaggeration": 0.5, "cfg_weight": 0.5, "temperature": 0.7}, "pause": 380},
    "B2_shaant_dheema": {"params": {"exaggeration": 0.35, "cfg_weight": 0.35, "temperature": 0.6}, "pause": 450},
    "B3_naya_plus_noise_saaf": {"params": {"exaggeration": 0.5, "cfg_weight": 0.5, "temperature": 0.7}, "pause": 380,
                                "denoise": True},
}

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
base = load_config()
summary = {}
for name, v in VARIANTS.items():
    voice_cfg = {**base.get("voice"), "engine": "chatterbox", "chatterbox_params": v["params"],
                 "sentence_pause_ms": v["pause"]}
    cfg = base.with_overrides({"voice": voice_cfg})
    vo = Voice(cfg)
    cache = out / "_tts" / ("B3" if name.startswith("B3") else name)
    if name.startswith("B3"):  # same takes as B1, only cleaned afterwards
        cache = out / "_tts" / "B1_naya_default"
    rep = vo.pregenerate([TEXT], cache)
    wav = out / f"Awaaz_{name}.wav"
    info = vo.scene(TEXT, wav)
    if v.get("denoise"):
        tmp = wav.with_suffix(".raw.wav")
        wav.rename(tmp)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(tmp), "-af",
                        "afftdn=nr=12:nf=-35:tn=1,highpass=f=70,lowpass=f=11000", str(wav)], check=True)
        tmp.unlink()
    summary[name] = {"seconds": info["duration"], "report": rep}
    print(name, json.dumps(summary[name], ensure_ascii=False))
(out / "voice_B_report.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
