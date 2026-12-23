"""Script Writing agent: research + original Hinglish script (Claude with web search), then a separate
critic pass (fact/advice/originality review), then local quality gates. Output: work/<id>/script.json"""
from __future__ import annotations

import json
import re
from datetime import date

from ..lang import is_en
from ..llm import read_json, write_json
from ..log import get_logger
from .script_en import build_prompt_v3_en, critic_prompt_en, documentary_thumb, retention_prompt_v3_en

log = get_logger("script")

DEVANAGARI = re.compile(r"[ऀ-ॿ]")

SCHEMA_DOC = """{
  "working_title": "English working title",
  "summary": "2-sentence English summary of the argument",
  "scenes": [
    {
      "id": 1,
      "section": "Short English chapter name (same value for consecutive scenes of one chapter)",
      "narration": "Hindi (Devanagari) narration for this scene, 25-60 words",
      "visual": { "type": "title|stat|chart|compare|timeline|list|quote|stock", ...fields below... }
    }
  ],
  "sources": [{"title": "...", "url": "https://...", "used_for": "which facts"}],
  "shorts": [{"scene_ids": [3,4,5], "hook_narration": "Hindi hook line, max 15 words", "hook_text": "ENGLISH HOOK MAX 6 WORDS"}],
  "thumbnail_idea": {"text": "2-4 WORDS ENGLISH/ROMAN HINGLISH", "highlight": "one word from text", "visual_scene_id": 5}
}
Visual fields (ALL on-screen text in English/Roman script only, never Devanagari; keep it short):
- title:    {"type":"title","text":"max 6 words","subtitle":"max 8 words"}
- stat:     {"type":"stat","value":"₹1,200 Cr","label":"max 6 words","trend":"up|down|none"}
- chart:    {"type":"chart","kind":"bar|line|hbar","title":"...","labels":["FY21","FY22"],"values":[12.5, 18],"unit":"₹ Cr","highlight":1}
- compare:  {"type":"compare","title":"...","left":{"name":"...","points":["max 4 short points"]},"right":{"name":"...","points":["..."]}}
- timeline: {"type":"timeline","title":"...","items":[{"when":"2015","what":"max 6 words"}]}   (2-5 items)
- list:     {"type":"list","title":"...","items":["max 6 words each"]}                       (2-5 items)
- quote:    {"type":"quote","text":"max 20 words","by":"name, role"}
- stock:    {"type":"stock","query":"2-4 English words for stock footage search","caption":"max 6 words"}"""


SCHEMA_DOC_V2 = """{
  "working_title": "English working title",
  "summary": "2-sentence English summary of the argument",
  "open_loop": "the question planted in the first 20 seconds that the ending answers (English)",
  "scenes": [
    {
      "id": 1,
      "section": "Short English chapter name (same value for consecutive scenes of one chapter)",
      "narration": "Hindi (Devanagari) narration for this scene, 25-60 words",
      "emphasis": ["1-3 key words copied EXACTLY from this narration, highlighted in captions"],
      "beats": [
        {"text": "the exact part of the narration this shot covers (copy it word for word)",
         "visual": { "type": "image|stat|chart|compare|timeline|list|quote|title|kinetic", ...fields below... }}
      ]
    }
  ],
  "sources": [{"title": "...", "url": "https://...", "used_for": "which facts"}],
  "shorts": [{"scene_ids": [3,4,5], "hook_narration": "Hindi hook line, max 15 words", "hook_text": "ENGLISH HOOK MAX 6 WORDS"}],
  "thumbnail_idea": {"text": "2-4 WORDS ENGLISH/ROMAN HINGLISH", "highlight": "one word from text", "visual_scene_id": 5}
}
Beats = the SHOT LIST. Each beat is one shot of about 3-7 seconds (one sentence, or two short ones).
The beats' "text" values, joined in order, must equal the scene narration exactly.
Visual fields (ALL on-screen text in English/Roman script only, never Devanagari; keep it short):
- image:    {"type":"image","query":"3-6 English words: a REAL photo of an object, place or activity (no logos,
             no brand names, no famous or identifiable people)","alt":["2 other search phrasings"],
             "caption":"max 6 words or empty","motion":"zoom_in|zoom_out|pan_left|pan_right"}
- kinetic:  {"type":"kinetic","words":"max 5 words, the punchline","accent":"one of those words"}
- title:    {"type":"title","text":"max 6 words","subtitle":"max 8 words"}
- stat:     {"type":"stat","value":"₹1,200 Cr","label":"max 6 words","trend":"up|down|none"}
- chart:    {"type":"chart","kind":"bar|line|hbar","title":"...","labels":["FY21","FY22"],"values":[12.5, 18],"unit":"₹ Cr","highlight":1}
- compare:  {"type":"compare","title":"...","left":{"name":"...","points":["max 4 short points"]},"right":{"name":"...","points":["..."]}}
- timeline: {"type":"timeline","title":"...","items":[{"when":"2015","what":"max 6 words"}]}   (2-5 items)
- list:     {"type":"list","title":"...","items":["max 6 words each"]}                       (2-5 items)
- quote:    {"type":"quote","text":"max 20 words","by":"name, role"}"""

V2_RULES = """SHOT LIST RULES (style v2 — this is what makes the video watchable, follow strictly):
- Every scene is split into beats of 3-7 seconds (about 8-18 narration words each). The screen must change on
  every beat. Never let one visual stay longer than 8 seconds.
- What the narrator says in a beat must be what the viewer SEES: a number -> stat/chart; a thing, place or
  everyday situation -> image of exactly that; a contrast -> compare; a punchline -> kinetic.
- Mix: about 35-50% image beats, the rest data graphics and a few kinetic punchlines. Never 3 beats of the
  same type in a row. Use kinetic for at most 1 beat in 6.
- Image queries must describe a concrete, photographable subject that a free photo site would have
  (e.g. "construction workers building apartment", "bank loan documents desk", "indian family new home keys").
  Never ask for logos, brand names, screenshots, charts, or famous/identifiable people.
- Hook: the first beat states the most surprising number or fact of the video. No greetings, no intro.
- Plant the "open_loop" question in the first 20 seconds; answer it near the end. Add a small reveal every
  60-90 seconds so there is always a reason to keep watching.
- Ending: a memorable last line that pays off the open loop, then one short natural subscribe line."""


def build_prompt(cfg, topic: dict, structure: str, learnings: dict, prev_titles: list[str]) -> str:
    lo, hi = cfg.get("production.target_minutes", [8, 12])
    words_lo, words_hi = int(lo * 125), int(hi * 135)
    return f"""You are the Script Writing agent for the Hinglish faceless YouTube channel "{cfg.get('channel.name')}".
Niche: {cfg.get('channel.niche')}. Audience: {cfg.get('channel.audience')}.

TODAY'S DATE: {date.today().isoformat()}
TOPIC: {topic.get('topic')}
OUR ANGLE: {topic.get('angle')}
WHY NOW: {topic.get('why_now')}
STARTING SOURCES: {json.dumps(topic.get('key_sources', []))}
NARRATIVE STRUCTURE TO USE (mandatory, so videos never feel templated): {structure}
LEARNINGS FROM ANALYTICS: {json.dumps(learnings, ensure_ascii=False) if learnings else '(none yet)'}
RECENT VIDEO TITLES (do not reuse their hooks or phrasing): {json.dumps(prev_titles[-10:], ensure_ascii=False)}

WHAT WINS IN THIS NICHE (real YouTube data from our research; follow these patterns, beat them with a better angle and better facts, never copy a video):
{chr(10).join('- ' + x for x in cfg.get('channel.winning_angles', []) or []) or '(not measured yet)'}

STEP 1 — RESEARCH: Use web search and fetch to collect real, current, verifiable facts and numbers (company
filings, annual reports, RBI/MoSPI/government data, reputable news). Every number in the script must come from
a source you actually opened. If a number cannot be verified, do not use it. Prefer the latest available year.
FRESHNESS (mandatory): compare every source's date with TODAY'S DATE. Search specifically for the most recent
figures (last 30-60 days). Never present a number older than 60 days as "aaj", "abhi" or current — say when it
was true (e.g. "मई दो हज़ार छब्बीस में"). If the situation has changed since (a price fell back, a record was
reversed), the script must say so. On-screen stat/chart labels must include the month/year of the data.

STEP 2 — WRITE an original script, {words_lo}-{words_hi} narration words total, 22-40 scenes.
Narration rules (this is read by a text-to-speech voice, so these rules matter):
- Hindi in Devanagari script, natural conversational Hinglish like a smart friend explaining — not formal
  "shuddh" Hindi, not news-anchor tone. Common English business words are fine but WRITE THEM IN DEVANAGARI
  (e.g. "रेवेन्यू", "प्रॉफ़िट", "स्टार्टअप", "डिलीवरी"). Never put Roman letters in narration.
- Write every number in Hindi words (e.g. "दो हज़ार तेईस", "पाँच सौ करोड़ रुपये", "बारह प्रतिशत").
- Short sentences (8-18 words). Use "।" to end sentences, "?" for questions, "," for natural pauses.
- First 2 scenes = hook: a surprising fact or question within 15 seconds; no "नमस्ते दोस्तों" intros,
  no "वीडियो को लाइक करें" begging. One short, natural subscribe line near the end only.
- Explain WHY and HOW with evidence; give the viewer a genuine insight they could repeat to a friend.
- Explanation and education only. NEVER advise buying/selling any stock, fund or crypto, never promise returns.
  If relevant, say once that this is not investment advice.
- Do not invent quotes. Quote scenes only for real, sourced quotes.
Visual rules:
- At least 85% of scenes must be original graphics (chart/stat/compare/timeline/list/title/quote) built from
  your sourced data; stock footage at most 15%, used as B-roll for ideas that cannot be charted.
- Charts: 3-8 data points, real values from sources, consistent units.
- Choose 2 Shorts: each a self-contained 25-55 second idea made of consecutive scenes, plus a strong hook.

Reply with ONLY valid JSON in exactly this schema:
{SCHEMA_DOC}"""


def is_v2(cfg) -> bool:
    return str(cfg.get("production.style", "v1")) == "v2"


def is_v3(cfg) -> bool:
    return str(cfg.get("production.style", "v1")) == "v3"


OBJECT_KINDS = ("building, house, bank, shop, factory, hospital, school, government, car, scooter, truck, plane, "
                "phone, laptop, cart, bag, coins, notes, money_bag, gold, bricks, land, tree, calendar, clock, lock, "
                "chart_up, chart_down, document, gift, plate, fuel")

EXTRA_OBJECT_KINDS = ("rocket, satellite, planet, moon, mars, earth, telescope, credit_card, piggy_bank, wallet")


def object_kinds(cfg) -> str:
    """Doodles the script may use. The first channel keeps its original list (production.extra_object_kinds
    false); English channels and any channel that sets it get the space and personal-money doodles too."""
    extra = cfg.get("production.extra_object_kinds", None)
    if extra is None:
        extra = is_en(cfg)
    return OBJECT_KINDS + (", " + EXTRA_OBJECT_KINDS if extra else "")


SCHEMA_DOC_V3 = """{
  "working_title": "English working title",
  "summary": "2-sentence English summary",
  "open_loop": "the question planted in the first 20 seconds that the ending answers (English)",
  "cast": [{"id": "rohit", "name": "रोहित", "role": "home buyer", "color": "blue|green|red|orange|purple|teal|pink|brown", "hat": false}],
  "scenes": [
    {
      "id": 1,
      "section": "Short English chapter name (same for consecutive scenes of one chapter)",
      "narration": "Hindi (Devanagari) narration, 2-5 sentences, 20-45 words",
      "board": [ {"at": 0, "type": "...", ...}, ... ]
    }
  ],
  "sources": [{"title": "...", "url": "https://...", "used_for": "which facts"}],
  "shorts": [{"scene_ids": [3,4,5], "hook_narration": "Hindi hook line, max 15 words", "hook_text": "ENGLISH HOOK MAX 6 WORDS"}],
  "thumbnail_idea": {"text": "2-4 words, Roman Hinglish or Hindi", "highlight": "one word from text", "doodle": "one object kind or person"}
}
BOARD = what the pen draws on the whiteboard while the narrator speaks. Each scene is a fresh board.
"at" = index of the narration sentence (0 = first sentence of the scene) when the element starts to be drawn.
"word" = the exact word or number from that sentence at which the element pops in (e.g. "$51,400", "bank",
  "करोड़"); give it for every element, so each drawing appears at the moment it is spoken.
Every sentence should bring something new onto the board (2-6 elements per scene). Element types:
- person:  {"type":"person","id":"r","who":"<cast id>","mood":"neutral|happy|worried|shocked","pos":"left|center|right"}
- object:  {"type":"object","id":"b","kind":"<one of: OBJECT_KINDS>","label":"short Hindi/English label","value":"₹1 Cr (optional)","color":"blue|green|red|orange|...","pos":"left|center|right"}
- bubble:  {"type":"bubble","who":"<element id>","text":"thought or speech, max 8 words"}
- flow:    {"type":"flow","from":"<element id>","to":"<element id>","label":"optional, e.g. ₹15,000/महीना"}   (money notes flying)
- arrow:   {"type":"arrow","from":"<element id>","to":"<element id>","label":"short label"}
- stack:   {"type":"stack","id":"s1","label":"short label","value":40,"unit":"L|Cr|%|K|","color":"green|red|orange|brown|blue|grey"}   (bars of one scene form a hand-drawn chart; values in the SAME unit)
- compare: {"type":"compare","left":{"label":"...","value":100},"right":{"label":"...","value":87},"unit":"L"}
- counter: {"type":"counter","label":"ब्याज","from":0,"to":87,"unit":"लाख","years":[2026,2046]}   (a big number counting up during that sentence; years optional)
- text:    {"type":"text","text":"max 7 words","pos":"top|center|bottom","size":"normal|big","color":"red|green|"}   (big = punchline)
- circle:  {"type":"circle","target":"<element id>","delay":0.6}   (red ring to highlight)
- cross:   {"type":"cross","target":"<element id>"}   (red X: "this is wrong")
Max 3 people/objects per scene (they share the left/center/right slots). A scene with stacks/compare is a chart
board: people/objects there are drawn small at the top. Text on the board: short, Hindi (Devanagari) or Roman;
numbers as digits (₹40 L, 8.5%, 2046). Never draw logos or brand marks; a company is a "shop"/"building" with its
name as the label."""

V3_RULES = """STORY RULES (style v3 — whiteboard storytelling; the owner rejected slide-style videos, follow strictly):
- Tell it as a STORY about one ordinary Indian person (from "cast", max 3 characters) facing a real money
  situation. The viewer should feel "yeh toh mere saath hota hai". Not a lecture, not a company presentation.
- Structure: hook (the most surprising number/fact in the first sentence) -> the character's assumption ->
  "lekin..." twist -> reveal step by step with the real numbers -> the final payoff that answers the open loop
  -> one practical takeaway the viewer can use (no investment advice).
ORIGINALITY (YouTube does not pay channels whose videos are generic, repetitive or template-based; many
faceless channels now cover the same topics with AI, so this video must beat them):
- Find the ONE angle most videos on this topic miss (a hidden number, a counter-intuitive cause, a person who
  loses or wins money) and make it the spine of the video; say it in the first 30 seconds.
- A real narrative arc with stakes: someone wants something, something stands in the way, a decision is made,
  and there is a consequence. No list of facts.
- Every key number is specific and comes from the research sources; never invent numbers.
- Do not reuse the opening line, the twist or the title pattern of the channel's previous videos (listed above);
  vary how the video opens (a number, a scene already in motion, a myth to break, a question to the viewer).
- Plant the open loop in the first 20 seconds, answer it at the end; a mini-reveal every 45-60 seconds.
- Talk like a friend: short sentences, questions to the viewer ("सोचिए…", "अंदाज़ा लगाइए…"), small humour is ok.
- 16-26 scenes, 650-800 narration words total (about 5-6 minutes). Cut anything that does not move the story.
- Board: draw what is said, when it is said. A number appears as a stack, counter or labelled object at the
  moment it is spoken. People show emotion (mood) that matches the story.
- Ending: a memorable last line, then one short natural subscribe line."""


def build_prompt_v3(cfg, topic: dict, structure: str, learnings: dict, prev_titles: list[str]) -> str:
    base = build_prompt(cfg, topic, structure, learnings, prev_titles)
    head, _, _ = base.partition("STEP 2 — WRITE")
    narr = base.partition("Narration rules")[2].partition("Visual rules:")[0]
    return (head + "STEP 2 — WRITE an original whiteboard story script.\n" + V3_RULES + "\nNarration rules" + narr +
            "- Choose 2 Shorts: each a self-contained 25-55 second idea made of consecutive scenes, plus a strong hook.\n\n"
            "Reply with ONLY valid JSON in exactly this schema:\n" + SCHEMA_DOC_V3.replace("OBJECT_KINDS", object_kinds(cfg)))


def retention_prompt_v3(script: dict) -> str:
    return f"""You are the Retention Editor of a top Hindi YouTube storytelling channel. A viewer can leave at any second.
Read this whiteboard story script JSON as a viewer would and FIX it directly:
0. FIRST 30 SECONDS (this decides whether YouTube keeps showing the video; check it first):
   - Sentence 1: at most 14 words, the single most surprising fact WITH its number, about something the viewer
     knows. Never a greeting, the channel name, "in this video" or "today we will".
   - By 10 seconds: the viewer knows the one question the video answers and why it touches their own money/life.
   - By 30 seconds: promise the payoff ("by the end you'll see who really gets the money") and give one small
     surprise already, so the promise feels real.
   - Scene 1 board: something big appears at "at": 0 (the number as a counter/stack/text, or the character with
     a reaction); no empty first second.
   - Scenes 1-3 together: at most ~75 words, short sentences, no background history yet.
1. First sentence must hook with a concrete surprising fact. Cut any warm-up.
2. Make it feel like a story about the character, not a lecture: add the character's reaction where it helps,
   questions to the viewer, a twist ("लेकिन…"). Remove repetition and abstract talk; keep 650-800 words.
3. Open loop planted early and paid off at the end; a mini-reveal every 45-60 seconds.
4. Board: every sentence brings something new; what is drawn matches what is said at that moment; numbers
   appear exactly when spoken; max 3 people/objects per scene; ids referenced by flow/arrow/bubble/circle exist.
5. Keep facts, numbers and sources unchanged (already fact-checked). Narration in Devanagari only, numbers as
   Hindi words in narration (digits only on the board).
Keep the same JSON schema. Reply with ONLY JSON: {{"changes": ["short list"], "script": <the full improved script JSON>}}

SCRIPT:
{json.dumps(script, ensure_ascii=False)}"""


def build_prompt_v2(cfg, topic: dict, structure: str, learnings: dict, prev_titles: list[str]) -> str:
    base = build_prompt(cfg, topic, structure, learnings, prev_titles)
    head, _, _ = base.partition("Visual rules:")
    return head + V2_RULES + """
- Charts: 3-8 data points, real values from sources, consistent units.
- Choose 2 Shorts: each a self-contained 25-55 second idea made of consecutive scenes, plus a strong hook.

Reply with ONLY valid JSON in exactly this schema:
""" + SCHEMA_DOC_V2


def boring_prompt(script: dict) -> str:
    return f"""You are the Retention Editor of a top YouTube explainer channel. A viewer can leave at any second.
Read this shot-list script JSON as a viewer would and FIX it directly:
1. Hook: the first 2 beats must create curiosity with a concrete surprising fact. Cut any warm-up.
2. Find every place a viewer would get bored (repetition, slow explanation, abstract talk without an example,
   two similar facts in a row) and tighten or cut it. Prefer a concrete example over a general statement.
3. Make sure an open question is planted early and paid off at the end. Add a small reveal every 60-90 s.
4. Check every beat: does the visual show exactly what is being said at that moment? Fix mismatches. Screen
   must change every 3-7 seconds; split long beats. Image queries must be concrete and photographable,
   never logos, brands or famous people.
5. Keep facts, numbers and sources unchanged (they were already fact-checked). Keep narration Devanagari only,
   numbers as Hindi words. Keep "emphasis" words copied exactly from narration. Each scene's beats "text",
   joined, must equal its narration.
Keep the same JSON schema and 22-40 scenes.
Reply with ONLY JSON: {{"changes": ["short list"], "script": <the full improved script JSON>}}

SCRIPT:
{json.dumps(script, ensure_ascii=False)}"""


def critic_prompt(script: dict, v3: bool = False) -> str:
    today = date.today().isoformat()
    p5 = ("5. Board text (labels, bubbles, text) is short, Hindi (Devanagari) or Roman; numbers as digits. Board "
          "numbers must match the narration exactly." if v3 else
          "5. Visual text must be English/Roman only and short. Charts must use values that match the narration.")
    p7 = ("7. Keep 16-26 scenes, 650-800 narration words, and the same JSON schema (cast, board events). Keep the "
          "\"shorts\" and \"thumbnail_idea\" fields valid." if v3 else
          "7. Keep 22-40 scenes and the same JSON schema. Keep the \"shorts\" and \"thumbnail_idea\" fields valid.")
    return f"""You are the Script Critic (a separate, skeptical editor). Review this script JSON for a Hinglish
YouTube explainer. Check and FIX directly:
1. Facts: any number or claim that is not supported by the listed sources, internally inconsistent, or likely
   outdated — verify with web search; correct or remove it. Keep the sources list accurate.
2. Advice: remove anything that sounds like investment advice, return promises, or buy/sell calls.
3. Voice: rewrite sentences that sound robotic, repetitive, too formal, or too long (>20 words). Keep narration
   Devanagari only, numbers as Hindi words, English words transliterated in Devanagari.
4. Originality: remove generic filler ("आज के इस वीडियो में", "तो चलिए शुरू करते हैं"), cliches and padding.
{p5}
6. Freshness: today is {today}. Any number older than 60 days must be clearly dated in narration and on screen,
   and must not be called current. If newer data exists (check with web search), use it or mention the change.
   "working_title" and "thumbnail_idea.text" must be true TODAY (no outdated records or prices).
{p7}

Reply with ONLY JSON: {{"issues_found": ["short list"], "script": <the full corrected script JSON>}}

SCRIPT:
{json.dumps(script, ensure_ascii=False)}"""


def fix_prompt(script: dict, problems: list[str]) -> str:
    return f"""This script JSON failed automatic quality checks. Fix ALL problems and return the full corrected
script in the same schema. Reply with ONLY the JSON.
PROBLEMS:
- """ + "\n- ".join(problems) + f"""

SCRIPT:
{json.dumps(script, ensure_ascii=False)}"""


def run(cfg, db, claude, vid: int) -> dict:
    from .quality import check_script, previous_narrations

    v = db.get_video(vid)
    wd = cfg.path(v["workdir"])
    out = wd / "script.json"
    if out.exists():
        return read_json(out)
    topic = read_json(wd / "topic.json")["chosen"]
    learnings = read_json(cfg.data_dir / "learnings.json", {}) or {}
    prev_titles = [x["title"] for x in db.list_videos(kind="long") if x.get("title")]
    english = is_en(cfg)
    if english and not is_v3(cfg):
        raise RuntimeError("English channels support only the whiteboard style: set production.style: v3")
    if english:
        prompt = build_prompt_v3_en(cfg, topic, topic.get("structure", ""), learnings, prev_titles, object_kinds(cfg))
    else:
        make = build_prompt_v3 if is_v3(cfg) else (build_prompt_v2 if is_v2(cfg) else build_prompt)
        prompt = make(cfg, topic, topic.get("structure", ""), learnings, prev_titles)
    from .motion_prompt import is_cinema, is_motion, motionize
    motion = is_motion(cfg) and is_v3(cfg)
    lang = "en" if english else "hi"
    cine = is_cinema(cfg)
    from .motion_prompt import max_pictures
    mpics = max_pictures(cfg)
    mz = (lambda x: documentary_thumb(motionize(x, lang, cine, mpics), cfg)) if motion else (lambda x: x)
    draft = claude.ask("script", mz(prompt), tools=["WebSearch", "WebFetch"], max_turns=60)
    write_json(wd / "script_draft.json", draft)
    reviewed = claude.ask("critic", mz(critic_prompt_en(draft, cfg) if english else critic_prompt(draft, is_v3(cfg))),
                          tools=["WebSearch", "WebFetch"], max_turns=40)
    script = reviewed.get("script", draft) if isinstance(reviewed, dict) else draft
    write_json(wd / "critic_notes.json", {"issues_found": reviewed.get("issues_found", []) if isinstance(reviewed, dict) else []})
    if is_v2(cfg) or is_v3(cfg):
        retention = retention_prompt_v3_en if english else (retention_prompt_v3 if is_v3(cfg) else boring_prompt)
        tightened = claude.ask("retention", mz(retention(script, cfg) if english else retention(script)), max_turns=10)
        if isinstance(tightened, dict) and isinstance(tightened.get("script"), dict) and tightened["script"].get("scenes"):
            script = tightened["script"]
            write_json(wd / "retention_notes.json", {"changes": tightened.get("changes", [])})
    prev = previous_narrations(cfg, db, exclude_id=vid)
    for attempt in range(2):
        problems = check_script(cfg, script, prev)
        if not problems:
            break
        log.warning("Quality issues (attempt %d): %s", attempt + 1, problems)
        script = claude.ask("fix_script", mz(fix_prompt(script, problems)), max_turns=10)
    else:
        problems = check_script(cfg, script, prev)
        if problems:
            write_json(wd / "script_rejected.json", {"problems": problems, "script": script})
            raise RuntimeError("Script failed quality checks: " + "; ".join(problems))
    for i, sc in enumerate(script["scenes"], 1):
        sc["id"] = i
    write_json(out, script)
    db.update_video(vid, title=script.get("working_title"))
    return script
