"""Script prompts for the motion-infographic engine (production.visual: motion). The story rules of style v3
stay; only the visual part changes: instead of a whiteboard "board" every scene gets "beats" (full-screen
animated infographics that change every few seconds, see ytauto/motion.py)."""
from __future__ import annotations

import re

BEAT_TYPES = {"headline", "number", "bars", "line", "icons", "versus", "list", "stamp", "scene"}
OVERLAY_TYPES = {"number", "bars", "line", "versus", "list", "stamp"}
CAMERAS = ("push-in", "pull-out", "pan-left", "pan-right", "rise", "push-in-left")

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


def shots_doc(lang: str, max_pictures: int = 60) -> str:
    """Cinema engine (Prasad 13 Dec): the screen is a film of AI cartoon illustrations that follows the story."""
    money = "₹40,000 / ₹1.2 करोड़" if lang != "en" else "$40,000 / $1.2M"
    words = "Hindi (Devanagari) or Roman Hinglish" if lang != "en" else "English"
    place = "India (Indian streets, homes, offices, shops, people)" if lang != "en" else "the USA unless the story is elsewhere"
    return f"""BEATS = SHOTS. The video is a film of clean cartoon illustrations (like the top faceless finance channels):
the picture follows the story in real time, sentence by sentence, and the camera always moves. A picture that
does not match the words loses the viewer, so every shot shows exactly what is being said at that moment.
EVERY sentence gets a beat. PICTURE BUDGET: the free plan draws about {max_pictures} pictures per video, so at
most {max_pictures} beats in the WHOLE video may be new pictures. Plan them like a film editor: a new picture when
the story moves (new place, new person, new idea); when a sentence continues the same moment, give its beat
"keep": true (the same picture stays, the camera keeps moving slowly; no "scene"/"char"/"cast" needed). Never more
than 3 "keep" beats in a row. Count your new pictures before you answer.
"at" = index of the narration sentence (0 = first sentence of the scene) when the shot starts.
"word" = the exact word or number of that sentence at which it starts (for every shot after the first of a scene).
EVERY "scene" beat has these fields:
  "scene": English description for the illustrator, 15-45 words: the place, the objects, the action and the mood,
           plus the framing (wide shot / medium shot / close-up / over-the-shoulder / top-down). Concrete and true
           to your research: the real kind of place and the right objects (a bank branch counter, a shipping port
           with containers, a rocket on a launch pad, a supermarket shelf). Set in {place}.
           NEVER: written text, signs with words, logos, brand names, real or famous people, flags of real parties.
           Screens, papers, bills and calendars: seen from the side or from far, or showing only a simple icon or
           plain chart, never "a screen showing <words>" (15 Dec: the picture model writes gibberish).
           Hands: ONE clear action and say what both hands do (she shrugs with both palms up; he holds the bill with
           both hands). Never two different hand actions at once (15 Dec: a host with three hands).
  "char": true when the channel's narrator character is in the shot (about half the shots: explaining, pointing,
          reacting, walking through the place). Write their action and facial expression in "scene" as "the
          narrator ..." (the narrator looks shocked at a long bill). false for places, objects or other people.
  "cast": optional list of story people in the shot, ids from "cast" (Neha, Papa, Sunil...). Give every cast
          entry an English "look" (age, hair, clothes; 12-25 words, ordinary everyday clothes) and "name_en";
          each person then keeps the same face in every shot. A shot shows at most 3 people from the cast + narrator.
  "camera": one of push-in, pull-out, pan-left, pan-right, rise, push-in-left (push-in for tension or a reveal,
            pan for places and crowds, pull-out to show the big picture). Vary it.
"type" = "scene" (picture only) or an overlay: a small glass card in a corner while the picture keeps playing.
OVERLAYS ARE RARE (Prasad 14 Dec: too many numbers and charts ruin the story): only for THE number of a moment -
the twist, the total, the surprising comparison - never for every number spoken. At most one overlay per
scene and at most 8 in the whole video; most scenes have none (the narration already says the number). Never
two overlays in a row. A stamp at most once per video.
- number:   {{"type":"number","value":65854,"from":0,"prefix":"$ or ₹ or \"\"","suffix":"% or \"\"","unit":"K|M|B|लाख|करोड़|\"\"","label":"what the number is, max 6 words"}}
- bars:     {{"type":"bars","title":"max 6 words","prefix":"","suffix":"","items":[{{"label":"max 2 words","value":19800}}, ...2-5 items]}}
- line:     {{"type":"line","label":"what changes over time","prefix":"","suffix":"","points":[3-8 numbers],"labels":["2019", ...same count]}}
- versus:   {{"type":"versus","title":"optional","left":{{"icon":"tabler icon","label":"...","value":"{money.split(' / ')[0]}"}},"right":{{...}}}}
- list:     {{"type":"list","title":"max 6 words","items":["max 5 words", ...2-4]}}
- stamp:    {{"type":"stamp","text":"1-2 words (LOSS, MYTH, TRAP, ₹0, 10x)","sub":"optional, max 7 words"}}
(an overlay beat needs no scene/char: the previous shot's picture stays behind it, dimmed, with a new camera
move; so overlays also save pictures.) Icons are Tabler names, e.g. {ICON_HINTS}.
STORY DEVICES (Prasad 16 Dec: the video must HOLD the viewer, not only move the camera):
- FAST HOOK: in the FIRST scene (the first ~30 seconds) every sentence gets TWO picture beats: the normal one,
  plus a second {{"type":"scene","at":<same sentence>,"word":"<a word from the middle of that sentence>",
  "hook":true,"scene":"...","camera":"..."}} with its own new picture, so the picture changes every ~1.5-2 s.
  Hook beats are never "keep" beats.
- RUNNING TOTAL: pick ONE number that grows through the story (her bill, the money lost, the total cost) and
  show it 3-5 times as it grows: {{"type":"number","tally":true,"label":"one fixed label, max 3 words",
  "value":<the new total>,"prefix":"$","word":"<the spoken word of that total>"}}. Same label every time; it sits
  in its own corner and counts up from the last total. Running-total beats do not count toward the 8 overlays,
  but never two overlays in a row.
- HOST REACTIONS: on the 3-5 biggest surprises add "react": "shock|laugh|eyebrow|facepalm|thinking|nod" to that
  number/stamp beat (or running-total beat): about 1.5 s after the card appears, the host's face reacts for
  ~1.5 s, then the story picture returns. Pick the reaction that fits (shock for a scary total, laugh for an
  absurd fact, eyebrow for a hidden trick, facepalm for a costly mistake). Max 6 per video.
Film rules: cut like a film: vary the framing from shot to shot (wide, then medium, then close-up); stay in the
same place for a few shots while the story is there, then move on; the first shot of the video is the most
striking picture of the story. Numbers as digits only in overlays ({money}); overlay text short and in {words};
bars/line data only from the research sources.
THUMBNAIL (the click decides everything; Prasad 14 Dec: the words must make sense and match the title):
"thumbnail_idea" = {{"lines": [{{"text": "...", "style": "plain|box_red|box_yellow|brush|outline_yellow"}}, 2 lines,
2-6 words in total], "scene": "...", "text": "all lines joined", "highlight": "the punch word"}}. No arrows, no
stickers.
- The words say the SAME idea as the title, in plain words a stranger understands in one second, and add the
  curiosity the title leaves open. Title "How Gyms Make Money From People Who Never Show Up" -> "THEY WANT YOU /
  TO SKIP THE GYM". Title "The Real Cost of Christmas in America" -> "THE REAL BILL / COMES IN JANUARY".
- At most ONE number, and only if it is the hook and understandable alone ("$15 GYM, $1B PROFIT?"). Never a pile
  of numbers ("10 YEARS / $10,180? / NOT $8,905" is senseless to a stranger). Never a detail of the script
  that the title does not mention. No clickbait the video does not pay off.
- STYLES: line 1 plain (white, black outline), line 2 box_red or box_yellow (or outline_yellow for one punch word).
- "scene": English, 20-45 words: the host ACTING in the story's most striking moment with a strong facial
  expression (shocked at a bill, pointing at an empty gym, holding a gift), the story's main object big in the
  lower left; no written text in the picture."""


RETENTION_RULES = """RETENTION RULES (research 13 Dec 2026; YouTube pays for watch time, and the first 30 seconds decide
whether a video is shown to more people):
- Seconds 0-7: prove the title/thumbnail promise with ONE concrete, surprising example or number from the story
  (the empty Ritz sold for £800M; the $1.50 hot dog since 1985). No greeting, no channel name, no "in this video".
- Seconds 7-30: say what the viewer will understand by the end (the open loop) and give the first small payoff.
- Every 60-90 seconds a new mini-question or reveal ("but that is the small trick; the big one is..."), ordered
  from smaller to bigger, so there is always a reason to stay.
- At the middle (~50 %) a turn: a surprising fact, a twist, or a new character's situation; the middle is where
  viewers leave most after the hook.
- Concrete worked examples with simple numbers (one person, one bill) beat abstract explanation.
- Tell it as a STORY the viewer lives through, like a film: one main person (give them a name and a "cast"
  entry) whose situation opens the video, gets worse or stranger in the middle, and is resolved at the end; the
  facts and numbers are the plot twists, not a lecture. Vivid, visual sentences (the receipt is longer than her
  arm) help the pictures; short sentences, spoken like a friend who knows the secret.
- The end pays off the opening loop with a callback to the first example, then one short line of value for the
  viewer; the subscribe line is one sentence at the very end.
- Never repeat the same point twice; never pad; every sentence must move the story.
- SCENE JOINS (15 Dec, Prasad: the end of one part and the start of the next did not flow): read the last sentence
  of each scene and the first sentence of the next one aloud together. The first sentence must pick up exactly
  where the last one stopped (answer its question, continue its person or its number), like one paragraph. A tease
  at the end of a scene ("hang on, she hasn't left the house yet") is only allowed when the very next sentence pays
  it off. Never start the next scene with an unrelated new fact, and never repeat the same phrase across a join
  ("Let's start with the receipt." / "Let's add it up like a receipt.").
- Vary the structure from video to video (list, story, investigation, myth-busting, then vs now); a channel that
  looks templated loses monetization ("inauthentic content")."""


def is_motion(cfg) -> bool:
    return str(cfg.get("production.visual", "board")) in ("motion", "cinema")


def is_cinema(cfg) -> bool:
    return str(cfg.get("production.visual", "board")) == "cinema"


def motionize(prompt: str, lang: str, cinema: bool = False, max_pics: int = 60) -> str:
    """Turns a v3 (whiteboard) script / critic / retention prompt into the motion-infographic (or cinema) version."""
    p = prompt
    p = p.replace('"board": [ {"at": 0, "type": "...", ...}, ... ]',
                  '"beats": [ {"at": 0, "type": "...", ...}, {"at": 1, "word": "...", "type": "...", ...}, ... ]')
    if "BOARD = what the pen" in p:
        head, _, tail = p.partition("BOARD = what the pen")
        # the board documentation runs to the end of the schema doc (end of the prompt)
        p = head + (shots_doc(lang, max_pics) if cinema else beats_doc(lang)) + "\n\n" + RETENTION_RULES
    p = re.sub(r"- Board: draw what is said, when it is said\.[^\n]*\n[^\n]*\n?",
               "- Visuals: every sentence gets a beat that shows exactly what is said at that moment; a number appears "
               "as a small card when it is spoken; a new picture when the story moves (picture budget, see BEATS).\n", p)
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


def new_picture_beats(script: dict) -> int:
    """Beats that need a NEW picture: scene beats without keep, and the first beat of every scene."""
    n = 0
    for sc in script.get("scenes", []):
        for i, b in enumerate(sc.get("beats") or []):
            if not isinstance(b, dict):
                continue
            if i == 0 or (b.get("type") == "scene" and not b.get("keep")):
                n += 1
    return n


def check_pictures(script: dict, max_pictures: int) -> list[str]:
    n = new_picture_beats(script)
    if n > max_pictures + 4:
        return [f"video: {n} new pictures but only about {max_pictures} can be drawn - give "
                f"{n - max_pictures} beats that continue the same moment \"keep\": true (15 Dec: a picture shown "
                f"twice looked like a cropped repeat)"]
    return []


def max_pictures(cfg) -> int:
    """Pictures one video can afford: its neuron share / the cost of one picture (with a small reserve)."""
    try:
        from ..aiart import KLEIN, cost
        per = float(cfg.get("art.max_neurons_per_video", 4800)) if cfg is not None else 4800.0
        return max(20, int(per // cost(KLEIN, 1024, 512, 1)) - 4)
    except Exception:
        return 60


def check_beats(sc: dict, nsent: int, cinema: bool = False) -> list[str]:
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
        if cinema:
            if t not in OVERLAY_TYPES | {"scene"}:
                p.append(f"scene {sid} beat {i}: type must be scene or one of {sorted(OVERLAY_TYPES)}")
            if t == "scene" and not b.get("keep") and len(str(b.get("scene") or "").split()) < 8:
                p.append(f"scene {sid} beat {i}: 'scene' must describe the picture in 15-45 English words")
        if t == "number":
            try:
                float(str(b.get("value")).replace(",", ""))
            except (TypeError, ValueError):
                p.append(f"scene {sid} beat {i}: number value must be a number")
        if b.get("tally") and t != "number":
            p.append(f"scene {sid} beat {i}: a running total (tally) must be a number beat")
        if b.get("react") and str(b.get("react")).lower() not in (
                "shock", "laugh", "eyebrow", "facepalm", "thinking", "nod"):
            p.append(f"scene {sid} beat {i}: react must be shock|laugh|eyebrow|facepalm|thinking|nod")
        if t == "bars" and not (2 <= len(b.get("items") or []) <= 5):
            p.append(f"scene {sid} beat {i}: bars need 2-5 items")
        if t == "line" and len(b.get("points") or []) < 3:
            p.append(f"scene {sid} beat {i}: line needs at least 3 points")
    if len(beats) < max(1, nsent - 1):
        p.append(f"scene {sid}: only {len(beats)} beats for {nsent} sentences (every sentence needs a beat)")
    return p
