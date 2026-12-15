"""Host reaction pictures (16 Dec, Prasad: hold viewers, not just camera moves): the host's face reacting to a big
number, cut in for ~1.5 s right after it. Made ONCE per channel and reused in every video (no daily picture budget).
Each picture is checked by the free Gemini check (3rd hand, gibberish) and redrawn once if flagged.
Output: reactions/<channel>/<kind>.jpg (pushed to a branch; Claude reviews and copies them into assets/)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ytauto import aiart, picture_check  # noqa: E402
from ytauto.config import load_config  # noqa: E402

KINDS = {
    "shock": "eyes wide and mouth open in shock, both hands raised at shoulder height with open palms",
    "laugh": "laughing out loud with eyes squeezed shut, both hands resting on her stomach",
    "eyebrow": "one eyebrow raised with a knowing, skeptical smirk, arms relaxed at her sides",
    "facepalm": "one hand covering her eyes in disbelief, the other arm relaxed at her side, slight wince",
    "thinking": "thinking hard, one finger tapping her chin, the other arm folded under it, eyes looking up",
    "nod": "a warm satisfied smile and a small nod, both hands relaxed at her sides",
}
PALETTE = {"money-behind-brands": "a softly blurred modern office with warm teal and amber light",
           "receipt-math": "a softly blurred cozy home office with warm golden light and bookshelves"}

out_root = Path("reactions")
budget = aiart.Budget(out_root / "budget.json", limit=1200)
for ch in sys.argv[1:]:
    cfg = load_config(channel=ch)
    desc = str(cfg.get("art.character_desc"))
    ref = Path(str(cfg.get("art.character_ref")))
    for kind, act in KINDS.items():
        out = out_root / ch / f"{kind}.jpg"
        prompt = (f"Medium close-up, upper body, of the host reacting straight to the camera: {act}. The host is the "
                  f"person in image 0 ({desc}). Keep her face, hair and outfit exactly as in image 0. Background: "
                  f"{PALETTE.get(ch, 'a softly blurred room')}, face in the right half of the frame. {aiart.CLEAN}")
        for attempt in range(2):
            aiart.generate(prompt, out, w=1024, h=512, seed=11 + attempt * 1000, refs=[ref], budget=budget)
            res = picture_check.check(out)
            print(ch, kind, "attempt", attempt, "check:", res and (res["ok"], res["problems"], res["raw"].get("notes")),
                  flush=True)
            if res is None or res["ok"]:
                break
print("budget used:", budget._load())
