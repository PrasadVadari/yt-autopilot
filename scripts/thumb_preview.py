"""Makes sample photo thumbnails for every channel (real Pexels photos) into research/thumbs/ to review them."""
import sys
from pathlib import Path

from PIL import Image

from ytauto import thumb_photo as tp
from ytauto import whiteboard as wb
from ytauto.config import load_config

SAMPLES = [
    ("money-behind-brands", "$2 BUFFET STILL RICH", "RICH", "buffet restaurant food", "surprised"),
    ("dhande", "₹180 थाली फिर भी अमीर", "अमीर", "indian thali restaurant", "shocked"),
    ("receipt-math", "$51,400 REAL CAR COST", "REAL", "car dealership lot", "thinking"),
    ("launch-ledger", "$4,000 BOLT ON EVERY ROCKET", "BOLT", "rocket launch pad", "curious"),
]
out = Path("research/thumbs")
out.mkdir(parents=True, exist_ok=True)
tiles = []
for i, (ch, text, hl, q, face) in enumerate(SAMPLES):
    cfg = load_config(channel=ch)
    wb.apply_theme(cfg.get("look.theme"))
    wd = out / ch
    wd.mkdir(exist_ok=True)
    res = tp.make_photo_thumbnail(cfg, wd, text, hl, {}, q, face, set(), seed=i + 7)
    print(ch, res[1] if res else "NO THUMBNAIL")
    if res:
        tiles.append(Image.open(res[0]).copy())
if not tiles:
    sys.exit("no thumbnails made (PEXELS_API_KEY missing?)")
sheet = Image.new("RGB", (2560, 1440))
for i, t in enumerate(tiles):
    sheet.paste(t, ((i % 2) * 1280, (i // 2) * 720))
sheet.save(out / "sheet.jpg", quality=88)
