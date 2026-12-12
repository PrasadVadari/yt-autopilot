"""Script prompts for the motion-infographic engine (production.visual: motion). The story rules of style v3
stay; only the visual part changes: instead of a whiteboard "board" every scene gets "beats" (full-screen
animated infographics that change every few seconds, see ytauto/motion.py)."""
from __future__ import annotations

import re

BEAT_TYPES = {"headline", "number", "bars", "line", "icons", "versus", "list", "stamp"}

ICON_HINTS = ("user, users, man, woman, building-bank, building-store, building-factory, building-skyscraper, home, "
              "car, motorbike, bus, truck, plane, rocket, satellite, world, phone, device-laptop, shopping-cart, "
              "shopping-bag, receipt, coin, coins, cash, cash-banknote, credit-card, pig-money, wallet, chart-line, "
              "chart-bar, chart-pie, trending-up, trending-down, percentage, calendar, clock, hourglass, lock, school, "
              "building-hospital, gas-station, bolt, tools-kitchen-2, bed, ticket, gift, scale, alert-triangle, "
              "question-mark, bulb, briefcase, file-invoice, tag, package, award, flag, target, shield-check, "
              "heart, star, map-pin, building-warehouse, chef-hat, coffee, ball-football, movie, device-tv")


def beats_doc(lang: str) -> str:
    money = "₹40,000 / ₹1.2 करोड़" if lang != "en" else "$40,000 / $1.2M"
    words = "Hindi (Devanagari) or Roman Hinglish" if lang != "en" else "English"
    return f"""BEATS = what fills the screen while the narrator speaks: ONE full-screen animated infographic at a time
(bold numbers, charts, icons, punchy words on a dark branded background). Top channels change the picture
every 3-5 seconds, so EVERY sentence gets a beat, and a sentence longer than ~12 words gets a second beat at a
later word. Each scene: as many beats as sentences or more.
"at" = index of the narration sentence (0 = first sentence of the scene) when the beat appears.
"word" = the exact word or number from that sentence at which it appears (the number or the key noun), so the
  picture changes exactly when it is spoken. Give it for every beat after the first one of a scene.
Beat types (pick the one that SHOWS the sentence best; never the same type twice in a row; mix all types):
- headline: {{"type":"headline","text":"max 9 words: the punchline of the sentence","highlight":"1-2 words of text"}}
- number:   {{"type":"number","value":65854,"from":0,"prefix":"$ or ₹ or \\"\\"","suffix":"% or \\"\\"","unit":"K|M|B|लाख|करोड़|\\"\\"","label":"what the number is, max 6 words"}}
- bars:     {{"type":"bars","title":"max 6 words","prefix":"","suffix":"","items":[{{"label":"max 2 words","value":19800}}, ...2-5 items]}}
- line:     {{"type":"line","label":"what changes over time","prefix":"","suffix":"","points":[3-8 numbers],"labels":["2019", ...same count]}}
- icons:    {{"type":"icons","title":"optional, max 6 words","flow":true,"items":[{{"icon":"icon name","label":"max 2 words","value":"optional short"}}, ...1-3]}}
            (flow true = arrows with coins moving from the first item to the last: who pays whom)
- versus:   {{"type":"versus","title":"optional","left":{{"icon":"...","label":"...","value":"{money.split(' / ')[0]}"}},"right":{{...}}}}
- list:     {{"type":"list","title":"max 6 words","items":["max 5 words", ...2-4]}}
- stamp:    {{"type":"stamp","text":"1-2 words (LOSS, MYTH, TRAP, ₹0, 10x)","sub":"optional, max 7 words"}}
Icons are Tabler icon names (lowercase, dashes), for example: {ICON_HINTS}.
Rules for beats: numbers as digits on screen ({money}); screen text short and in {words}; bars/line data only
from the research sources (no invented series; if there is no real series use number, versus or icons); a beat
must match what is said at that moment; never logos or brand marks (a company is an icon like
building-store or building-skyscraper with its name as the label)."""


def is_motion(cfg) -> bool:
    return str(cfg.get("production.visual", "board")) == "motion"


def motionize(prompt: str, lang: str) -> str:
    """Turns a v3 (whiteboard) script / critic / retention prompt into the motion-infographic version."""
    p = prompt
    p = p.replace('"board": [ {"at": 0, "type": "...", ...}, ... ]',
                  '"beats": [ {"at": 0, "type": "...", ...}, {"at": 1, "word": "...", "type": "...", ...}, ... ]')
    if "BOARD = what the pen" in p:
        head, _, tail = p.partition("BOARD = what the pen")
        # the board documentation runs to the end of the schema doc (end of the prompt)
        p = head + beats_doc(lang)
    p = re.sub(r"- Board: draw what is said, when it is said\.[^\n]*\n[^\n]*\n?",
               "- Visuals: every sentence gets a beat that shows exactly what is said at that moment; a number appears "
               "as a big number or chart when it is spoken; change the picture every 3-5 seconds.\n", p)
    p = re.sub(r"Scene 1 board: something big appears at \"at\": 0[^\n]*\n[^\n]*\n",
               "Scene 1 beats: a big number or a punchy headline at \"at\": 0; no empty first second.\n", p)
    p = re.sub(r"4\. Board: every sentence brings something new;[^\n]*\n[^\n]*\n",
               "4. Beats: every sentence has a beat that matches what is said; a new picture every 3-5 seconds; no "
               "type twice in a row; numbers appear exactly when spoken; bars/line data only from sources.\n", p)
    p = (p.replace("whiteboard story script", "animated infographic story script")
          .replace("original whiteboard story script", "original animated infographic story script")
          .replace("whiteboard storytelling", "animated infographic storytelling")
          .replace("digits only on the board", "digits only on screen")
          .replace("Digits are only for the board", "Digits are only for the screen")
          .replace("cast, board events", "cast, beats")
          .replace("Board text (labels, bubbles, text)", "Screen text (beats)")
          .replace("Board numbers must match", "Screen numbers must match"))
    return p


def check_beats(sc: dict, nsent: int) -> list[str]:
    p, sid = [], sc.get("id")
    beats = sc.get("beats") or []
    if not beats:
        return [f"scene {sid}: beats are empty (every sentence needs a beat)"]
    for i, b in enumerate(beats, 1):
        if not isinstance(b, dict):
            p.append(f"scene {sid} beat {i}: must be an object")
            continue
        t = b.get("type")
        if t not in BEAT_TYPES:
            p.append(f"scene {sid} beat {i}: unknown type {t!r} (use one of {sorted(BEAT_TYPES)})")
            continue
        try:
            at = int(b.get("at", 0))
        except (TypeError, ValueError):
            at = -1
        if not 0 <= at < nsent:
            p.append(f"scene {sid} beat {i}: 'at' must be a sentence index 0-{nsent - 1}")
        if t == "number":
            try:
                float(str(b.get("value")).replace(",", ""))
            except (TypeError, ValueError):
                p.append(f"scene {sid} beat {i}: number value must be a number")
        if t == "bars" and not (2 <= len(b.get("items") or []) <= 5):
            p.append(f"scene {sid} beat {i}: bars need 2-5 items")
        if t == "line" and len(b.get("points") or []) < 3:
            p.append(f"scene {sid} beat {i}: line needs at least 3 points")
    if len(beats) < max(1, nsent - 1):
        p.append(f"scene {sid}: only {len(beats)} beats for {nsent} sentences (every sentence needs a beat)")
    return p
