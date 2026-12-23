"""23 Dec research: render a few scenes of a saved video the "B mix" way (clean 2.5D clip + HyperFrames cards)
and the classic way, side by side. Usage: python scripts/hf_long_try.py <channel> <video_no> <scene ids...>"""
import json
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ytauto import aiart, cinema, whiteboard  # noqa: E402
from ytauto.agents import visuals  # noqa: E402
from ytauto.config import load_config  # noqa: E402
from ytauto.media import video_encode_args  # noqa: E402

ch, no, ids = sys.argv[1], int(sys.argv[2]), [int(x) for x in sys.argv[3:]]
cfg = load_config(channel=ch)
wd = Path("/tmp/hfwork")
shutil.rmtree(wd, ignore_errors=True)
shutil.copytree(Path("/tmp/state/work") / f"video_{no:04d}", wd)
shutil.copytree(Path("/tmp/artcache") / f"video_{no:04d}", wd / "art", dirs_exist_ok=True)
script = json.loads((wd / "script.json").read_text())
voice = {s["id"]: s for s in json.loads((wd / "voice.json").read_text())["scenes"]}
aiart.make_shots(cfg, script, wd, attach_only=True)
aiart.prepare_beats(cfg, script, wd / "art")
out = Path("/tmp/out")
out.mkdir(exist_ok=True)
print("graphics on:", visuals.hf_graphics_on(cfg))
for sc in script["scenes"]:
    if sc["id"] not in ids:
        continue
    sv = voice[sc["id"]]
    sdir = wd / "visuals" / f"scene_{sc['id']:03d}"
    sdir.mkdir(parents=True, exist_ok=True)
    args = dict(encode_args=video_encode_args(cfg), sent_texts=whiteboard.sentence_texts(sv), words=sv.get("words"),
                size=(1920, 1080), seed=sc["id"], title=str(sc.get("section", "")))
    t = time.time()
    ok = visuals._hf_scene(cfg, sc, sv, sdir, out / f"mix_{sc['id']}.mp4", 30, args)
    print(f"scene {sc['id']}: mix ok={ok} in {time.time() - t:.0f}s ({sv['duration']:.1f}s of video)")
    t = time.time()
    cinema.render_scene_clip(cfg.fonts_dir, str(cfg.get("look.theme", "paper")), sc.get("beats") or [],
                             whiteboard.sentence_times(sv), float(sv["duration"]), out / f"classic_{sc['id']}.mp4",
                             fps=30, **args)
    print(f"scene {sc['id']}: classic in {time.time() - t:.0f}s")
