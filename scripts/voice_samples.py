"""Make the same ~30 s Hindi narration with different free voices, for a blind listening test.
Usage: python scripts/voice_samples.py <engine> <out_dir>   engine = kokoro | chatterbox | parler
Each engine runs in its own environment (their Python dependencies conflict)."""
import sys
from pathlib import Path

TEXT = ("रोहित ने एक करोड़ रुपये का फ़्लैट बुक किया। उसे लगा, सारा पैसा बिल्डर की जेब में जा रहा है। "
        "लेकिन एक आम हिसाब देखिए। ईंट, सीमेंट और मज़दूरी? सिर्फ़ तीस लाख। चालीस लाख तो ज़मीन खा गई। "
        "और बिल्डर का मुनाफ़ा? लगभग सात लाख। तो असली कमाई किसकी हुई? "
        "उस बैंक की, जिससे रोहित ने अस्सी लाख का लोन लिया।")

engine, out = sys.argv[1], Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)

if engine == "kokoro":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from ytauto.agents.voice import Voice
    from ytauto.config import load_config
    for voice in ("hm_psi", "hm_omega", "hf_alpha", "hf_beta"):
        cfg = load_config().with_overrides({"voice.voice": voice, "voice.speed": 1.0})
        Voice(cfg).scene(TEXT, out / f"kokoro_{voice}.wav")
        print("ok", voice)

elif engine == "chatterbox":
    import torchaudio as ta
    from chatterbox.mtl_tts import ChatterboxMultilingualTTS
    model = ChatterboxMultilingualTTS.from_pretrained(device="cpu")
    sents = [s.strip() + "।" for s in TEXT.split("।") if s.strip()]
    import torch
    parts = []
    for s in sents:  # sentence by sentence keeps the model stable on long text
        parts.append(model.generate(s, language_id="hi"))
        parts.append(torch.zeros(1, int(model.sr * 0.25)))
    ta.save(str(out / "chatterbox_default.wav"), torch.cat(parts, dim=1), model.sr)
    print("ok chatterbox")

elif engine == "parler":
    import numpy as np
    import soundfile as sf
    import torch
    from parler_tts import ParlerTTSForConditionalGeneration
    from transformers import AutoTokenizer
    model = None
    for repo in ("ai4bharat/indic-parler-tts", "ai4bharat/indic-parler-tts-pretrained"):
        try:
            model = ParlerTTSForConditionalGeneration.from_pretrained(repo)
            break
        except Exception as e:  # gated without an HF token with access
            print("cannot load", repo, type(e).__name__, str(e)[:200])
    if model is None:
        sys.exit("Indic Parler-TTS not available (needs a free Hugging Face token with model access)")
    tok = AutoTokenizer.from_pretrained(repo)
    dtok = AutoTokenizer.from_pretrained(model.config.text_encoder._name_or_path)
    for name, desc in [("rohit", "Rohit speaks with a clear, expressive and engaging tone at a moderate pace, like a friendly storyteller. The recording is very high quality with no background noise."),
                       ("divya", "Divya speaks with a warm, expressive and engaging tone at a moderate pace, like a friendly storyteller. The recording is very high quality with no background noise.")]:
        sents = [s.strip() + "।" for s in TEXT.split("।") if s.strip()]
        chunks = []
        for s in sents:
            ids = dtok(desc, return_tensors="pt").input_ids
            pids = tok(s, return_tensors="pt").input_ids
            with torch.no_grad():
                audio = model.generate(input_ids=ids, prompt_input_ids=pids).cpu().numpy().squeeze()
            chunks += [audio, np.zeros(int(model.config.sampling_rate * 0.25))]
        sf.write(out / f"parler_{name}.wav", np.concatenate(chunks), model.config.sampling_rate)
        print("ok parler", name)
