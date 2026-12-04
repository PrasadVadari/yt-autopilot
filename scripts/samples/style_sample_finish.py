import json, subprocess, sys
sys.path.insert(0, "/home/claude/yt-repo")
from pathlib import Path
from ytauto.config import load_config
from ytauto.agents.editor import build_karaoke_ass, mix_audio
from ytauto.music_synth import ensure_music
cfg = load_config().with_overrides({"production.style": "v2"})
style = sys.argv[1]
ensure_music(cfg)
voice = json.load(open("/tmp/samples/voice.json")); voice["id"] = 1
script = {"scenes": [{"id": 1, "emphasis": ["तीस", "चालीस", "सात", "सत्तासी", "बैंक"]}]}
wd = Path("/tmp/samples")
(wd / "k.ass").write_text(build_karaoke_ass(cfg, script, {"scenes": [voice]}, 1920, 1080), encoding="utf-8")
mix_audio(cfg, wd / "narration.wav", wd / "mix.m4a", voice["duration"], seed=1)
subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", f"{style}.mp4", "-i", "mix.m4a", "-filter_complex",
                "[0:v]ass=k.ass:fontsdir=/home/claude/yt-repo/assets/fonts:shaping=complex,format=yuv420p[v]",
                "-map", "[v]", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-c:a", "copy",
                "-movflags", "+faststart", f"Sample_{style}.mp4"], cwd=wd, check=True)
