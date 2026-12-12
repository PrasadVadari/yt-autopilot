"""Sample AI art for Prasad to judge: per channel 3 character candidates (white background) and 3 scenes
(2 with candidate #1 as reference, 1 without). Saved to research/art/. Prints neurons used.
~25 images, ~2,600 neurons: well inside the free 10,000 a day."""
import sys
from pathlib import Path

from ytauto import aiart

OUT = Path("research/art")
CHARS = {
    "dhande": "a friendly Indian man around 35, short neat black hair, trimmed beard, rectangular glasses, "
              "navy blue Nehru jacket over a light blue shirt, khaki trousers",
    "receipt-math": "a cheerful American woman around 30, curly auburn hair in a ponytail, round glasses, "
                    "mustard yellow cardigan over a white t-shirt, dark jeans",
    "launch-ledger": "a curious young man around 28, messy brown hair, orange bomber jacket with a round "
                     "mission patch, grey t-shirt, black jeans, white sneakers",
    "money-behind-brands": "a sharp woman around 40, black bob haircut, emerald green blazer, white blouse, "
                           "black trousers",
}
SCENES = {
    "dhande": ["standing in front of a grand old Indian central bank building in Mumbai, pointing at it",
               "sitting at a kitchen table looking worried at a loan EMI bill, calculator beside him",
               "a busy Indian street market with small shops and customers, evening, no people in focus"],
    "receipt-math": ["standing next to a shiny electric car in a showroom, holding a very long paper receipt",
                     "at a supermarket checkout looking shocked at the total on the screen",
                     "a car dealership lot at sunset with rows of new cars"],
    "launch-ledger": ["standing on a viewing platform watching a big rocket lift off with fire and smoke",
                      "in a mission control room with screens, holding a tablet, impressed",
                      "a reusable rocket booster landing on a drone ship in the ocean"],
    "money-behind-brands": ["standing in a luxurious hotel lobby with marble floors, gesturing to the reception",
                            "in a buffet restaurant looking at long tables of food, raising an eyebrow",
                            "an empty luxury hotel corridor with warm lamps and wooden doors"],
}


def main():
    budget = aiart.Budget(Path("work/aiart_budget.json"))
    ok = fail = 0
    for ch, desc in CHARS.items():
        d = OUT / ch
        refs = []
        for s in (11, 22, 33):
            try:
                p = aiart.generate(aiart.character_prompt(desc), d / f"character_{s}.jpg", w=768, h=1024, seed=s,
                                   budget=budget)
                refs.append(p)
                ok += 1
            except aiart.ArtUnavailable as e:
                print(ch, "character", s, "FAILED:", e)
                fail += 1
        for i, sc in enumerate(SCENES[ch]):
            try:
                if i < 2 and refs:
                    aiart.generate(aiart.scene_with_character(sc, desc), d / f"scene_{i + 1}.jpg", seed=7 + i,
                                   refs=[refs[0]], budget=budget)
                else:
                    aiart.generate(sc, d / f"scene_{i + 1}_schnell.jpg", seed=7 + i, model=aiart.SCHNELL,
                                   budget=budget)
                ok += 1
            except aiart.ArtUnavailable as e:
                print(ch, "scene", i + 1, "FAILED:", e)
                fail += 1
    b = budget._load()
    print(f"images ok={ok} failed={fail}; neurons used today (our estimate)={b['used']}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
