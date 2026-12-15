"""2.5D camera demo on real pictures (frames from the review previews): depth maps + short clips, for Claude to check."""
import shutil
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ytauto import cinema, depth  # noqa: E402
from ytauto.config import load_config  # noqa: E402

out = Path("depth-demo")
out.mkdir(exist_ok=True)
cfg = load_config(channel="receipt-math")
pics = [Path(p) for p in sys.argv[1:]]
clips = []
for i, p in enumerate(pics):
    img = out / f"pic{i}.jpg"
    shutil.copy(p, img)
    dp = depth.estimate(img)
    print(img, "depth:", dp)
    if dp:
        d = cv2.imread(str(dp), cv2.IMREAD_GRAYSCALE)
        cv2.imwrite(str(out / f"pic{i}_depthview.jpg"),
                    np.hstack([cv2.resize(cv2.imread(str(img)), (640, 360)),
                               cv2.cvtColor(cv2.resize(d, (640, 360)), cv2.COLOR_GRAY2BGR)]))
    mv = ["pan-right", "push-in", "pan-left", "push-in-left", "rise"][i % 5]
    for flat in (False, True):
        cinema.PARALLAX = not flat
        c = out / f"clip{i}_{'flat' if flat else '25d'}.mp4"
        cinema.render_scene_clip(cfg.fonts_dir, "paper", [{"at": 0, "type": "scene", "img": str(img), "camera": mv}],
                                 [(0, 6)], 6.0, c, fps=30, size=(1280, 720))
        clips.append(c)
lst = out / "list.txt"
lst.write_text("".join(f"file '{c.name}'\n" for c in clips if "25d" in c.name))
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy",
                str(out / "demo_25d.mp4")], check=True)
for c in out.glob("*.sfx.json"):
    c.unlink()
print("done")
