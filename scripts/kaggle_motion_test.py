"""3-shot moving-clip test on Kaggle's free GPU (23 Dec, for Prasad's 6 long + 6 Shorts a week).

Makes 3 new Margo Margins pictures in the ink-and-watercolor look (Cloudflare free plan, about 330 neurons), then
turns each into a moving clip with LTX-Video and with Wan 2.2 on Kaggle, smooths them to 30 fps and writes
kaggle-motion-test/ (pictures, clips, report.txt with GPU seconds per clip and what a week of free time buys)."""
import json
import subprocess
import sys
from pathlib import Path

from ytauto import aiart, kaggle_motion as km
from ytauto.config import load_config

OUT = Path("kaggle-motion-test")
SHOTS = [
    ("foodcourt", False,
     "a busy warehouse store food court counter, a smiling server in a red apron hands a hot dog and a soda cup "
     "across the counter to a customer, a queue of shoppers behind, tall warehouse shelves in the background",
     "The server reaches across the counter and hands the hot dog and soda to the customer, who takes it and "
     "smiles, shoppers in the queue shuffle forward, steam rises from the grill, the camera slowly pushes in. "
     "Hand-drawn ink and watercolor illustration, consistent faces, gentle natural motion."),
    ("founder1985", False,
     "a 1980s businessman in a brown suit sits at a wooden desk covered in papers and a hot dog, an old price "
     "board on the wall behind him, warm desk lamp light, office window with a city view",
     "The businessman leans back in his chair, picks up the hot dog, looks at it and smiles, nods slowly, the "
     "lamp light flickers softly, the camera slowly pans right. Hand-drawn ink and watercolor illustration, "
     "consistent face, gentle natural motion."),
    ("shopper", True,
     "a woman in a green coat pushes a big shopping cart down a very tall warehouse store aisle stacked with "
     "boxes, seen from behind and slightly to the side, vertical composition",
     "The woman walks forward pushing the shopping cart down the aisle and turns her head to look up at the "
     "tall shelves, the cart wheels roll, the camera follows behind her. Hand-drawn ink and watercolor "
     "illustration, consistent figure, gentle natural motion."),
]


# when today's free Cloudflare pictures are used up: three older Margo Margins pictures from the art cache, so the
# GPU timing can still be measured today; the ink-and-watercolor look is tested on the next run
CACHE_BRANCH = "art-cache-money-behind-brands"
FALLBACK = [("crowd", False, "video_0003/s001_00.jpg",
             "Crowds of people walk along the sidewalk at night and stream into the brightly lit glass building, "
             "street lamps glow, the camera slowly pushes in toward the entrance. Consistent figures, gentle "
             "natural motion."),
            ("gym", False, "video_0003/s006_00.jpg",
             "People in workout clothes stand at a gym front desk, they talk, laugh, turn their heads and sip from "
             "bottles, one person waves, the camera slowly pans right. Consistent faces, gentle natural motion."),
            ("host", True, "video_0003/s006_02.jpg",
             "A woman with a black bob haircut in a green blazer stands among rows of sneakers, she looks down, "
             "then lifts her head and looks at the camera with a small smile, the camera slowly pushes in. "
             "Consistent face, gentle natural motion.")]


def fallback_pictures(pics: Path, models):
    subprocess.run(["git", "fetch", "-q", "--depth", "1", "origin", CACHE_BRANCH], check=True)
    pictures, jobs = {}, []
    for name, vertical, src, motion in FALLBACK:
        p = pics / f"{name}.jpg"
        p.write_bytes(subprocess.run(["git", "show", f"FETCH_HEAD:{src}"], capture_output=True,
                                     check=True).stdout)
        pictures[p.name] = p
        for m in models:
            jobs.append(km.job(name, p.name, motion, model=m, vertical=vertical))
    return pictures, jobs


def main(models=("ltx", "wan"), accelerator="NvidiaTeslaT4"):
    cfg = load_config(channel="money-behind-brands")
    style = aiart.channel_style(cfg).replace("16:9 composition", "")
    pics = OUT / "pictures"
    pics.mkdir(parents=True, exist_ok=True)
    pictures, jobs, note = {}, [], "pictures: new ink-and-watercolor Margo Margins pictures"
    try:
        for name, vertical, scene, motion in SHOTS:
            w, h = (576, 1024) if vertical else (1024, 576)
            p = aiart.generate(scene, pics / f"{name}.jpg", w=w, h=h, seed=11, style=style)
            pictures[p.name] = p
            for m in models:
                jobs.append(km.job(name, p.name, motion, model=m, vertical=vertical))
    except aiart.ArtUnavailable as e:
        print(f"no new pictures today ({e}); using the older test pictures", flush=True)
        note = "pictures: older cartoon test pictures (today's free Cloudflare pictures were used up)"
        pictures, jobs = fallback_pictures(pics, models)
    rep = km.run(jobs, pictures, Path("/tmp/kaggle-motion"), OUT / "output", accelerator=accelerator)
    (OUT / "report.json").write_text(json.dumps(rep, indent=1))
    lines = [note] + km.summary(rep)
    (OUT / "report.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0 if rep.get("status") == "complete" else 1


if __name__ == "__main__":
    ms = tuple(x for x in (sys.argv[1] if len(sys.argv) > 1 else "ltx,wan").split(",") if x)
    sys.exit(main(ms, sys.argv[2] if len(sys.argv) > 2 else "NvidiaTeslaT4"))
