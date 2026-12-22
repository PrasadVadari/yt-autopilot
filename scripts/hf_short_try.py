"""22 Dec research: draw Short 1 of a saved video with HyperFrames, from the state + art-cache branches.
No audio (the wav files are not kept), no upload. Usage: python scripts/hf_short_try.py <channel> <video_no> <out.mp4>"""
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ytauto import aiart, hf_short  # noqa: E402
from ytauto.config import load_config  # noqa: E402

ch, no, out = sys.argv[1], int(sys.argv[2]), Path(sys.argv[3])
cfg = load_config(channel=ch)
src = Path("/tmp/state/work") / f"video_{no:04d}"
wd = Path("/tmp/hfwork")
shutil.rmtree(wd, ignore_errors=True)
shutil.copytree(src, wd)
shutil.copytree(Path("/tmp/artcache") / f"video_{no:04d}", wd / "art", dirs_exist_ok=True)
script = json.loads((wd / "script.json").read_text())
voice = json.loads((wd / "voice.json").read_text())
aiart.make_shots(cfg, script, wd, attach_only=True)
try:
    aiart.prepare_beats(cfg, script, wd / "art")
except Exception as e:  # noqa: BLE001
    print("prepare_beats:", e)
short = (script.get("shorts") or [])[int(sys.argv[4]) if len(sys.argv) > 4 else 0]
vmap = {s["id"]: s for s in voice["scenes"]}
hook = short.get("hook_audio")
hook_d = float(hook["duration"]) if hook else 0.0
chosen, total = [], hook_d
for sid in short["scene_ids"]:
    d = vmap[sid]["duration"]
    if total + d > 58 and chosen:
        break
    chosen.append(sid)
    total += d
total = min(total, 58)
print("short:", short.get("hook_text"), "scenes", chosen, "seconds", round(total, 1), "hook", hook_d)
folder = hf_short.build(cfg, wd, short, script, voice, chosen, hook_d, total)
plan = json.loads((folder / "plan.json").read_text())
print("shots", len(plan["shots"]), "cards", len(plan["cards"]), "caption chunks", len(plan["chunks"]))
secs = hf_short.render(folder, out)
print(f"RENDER_SECONDS={secs:.0f}")
