"""English (US audience) prompts for the whiteboard story style (v3). The Hindi prompts in script.py are left
exactly as they were; script.py picks these when channel.language is "en"."""
from __future__ import annotations

import json
import re
from datetime import date

SCHEMA_DOC_V3_EN = """{
  "working_title": "working title",
  "summary": "2-sentence summary",
  "open_loop": "the question planted in the first 20 seconds that the ending answers",
  "cast": [{"id": "maya", "name": "Maya", "role": "first-time home buyer", "color": "blue|green|red|orange|purple|teal|pink|brown", "hat": false}],
  "scenes": [
    {
      "id": 1,
      "section": "Short chapter name (same for consecutive scenes of one chapter)",
      "narration": "English narration, 2-5 sentences, 25-55 words",
      "board": [ {"at": 0, "type": "...", ...}, ... ]
    }
  ],
  "sources": [{"title": "...", "url": "https://...", "used_for": "which facts"}],
  "shorts": [{"scene_ids": [3,4,5], "hook_narration": "hook line, max 15 words", "hook_text": "HOOK MAX 6 WORDS"}],
  "thumbnail_idea": {"text": "2-4 words", "highlight": "one word from text", "doodle": "one object kind or person"}
}
BOARD = what the pen draws on the whiteboard while the narrator speaks. Each scene is a fresh board.
"at" = index of the narration sentence (0 = first sentence of the scene) when the element starts to be drawn.
"word" = the exact word or number from that sentence at which the element pops in (e.g. "$51,400", "bank",
  "करोड़"); give it for every element, so each drawing appears at the moment it is spoken.
Every sentence should bring something new onto the board (2-6 elements per scene). Element types:
- person:  {"type":"person","id":"m","who":"<cast id>","mood":"neutral|happy|worried|shocked","pos":"left|center|right"}
- object:  {"type":"object","id":"b","kind":"<one of: OBJECT_KINDS>","label":"short label","value":"$1.2M (optional)","color":"blue|green|red|orange|...","pos":"left|center|right"}
- bubble:  {"type":"bubble","who":"<element id>","text":"thought or speech, max 8 words"}
- flow:    {"type":"flow","from":"<element id>","to":"<element id>","label":"optional, e.g. $2,400/month"}   (money notes flying)
- arrow:   {"type":"arrow","from":"<element id>","to":"<element id>","label":"short label"}
- stack:   {"type":"stack","id":"s1","label":"short label","value":40,"unit":"K|M|B|%|","color":"green|red|orange|brown|blue|grey","prefix":"$ for money, \"\" for counts"}   (bars of one scene form a hand-drawn chart; values in the SAME unit)
- compare: {"type":"compare","left":{"label":"...","value":100},"right":{"label":"...","value":87},"unit":"K","prefix":"$ or \"\""}
- counter: {"type":"counter","label":"interest","from":0,"to":87,"unit":"K","prefix":"$ or \"\"","years":[2026,2056]}   (a big number counting up during that sentence; years optional)
- text:    {"type":"text","text":"max 7 words","pos":"top|center|bottom","size":"normal|big","color":"red|green|"}   (big = punchline)
- circle:  {"type":"circle","target":"<element id>","delay":0.6}   (red ring to highlight)
- cross:   {"type":"cross","target":"<element id>"}   (red X: "this is wrong")
Max 3 people/objects per scene (they share the left/center/right slots). A scene with stacks/compare is a chart
board: people/objects there are drawn small at the top. Board text is short; numbers as digits ($40K, 8.5%,
2046). Never draw logos or brand marks; a company is a "shop"/"building" with its name as the label."""

V3_RULES_EN = """STORY RULES (whiteboard storytelling; slide-style videos were rejected, follow strictly):
- Tell it as a STORY about one ordinary person (from "cast", max 3 characters) facing a real situation that the
  topic changes. The viewer should think "that could be me". Not a lecture, not a company presentation.
- Structure: hook (the most surprising number/fact in the first sentence) -> the character's assumption ->
  "but..." twist -> reveal step by step with the real numbers -> the final payoff that answers the open loop
  -> one practical takeaway the viewer can use (no financial advice).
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
- FIRST 30 SECONDS (this decides whether YouTube keeps showing the video; check it first):
  - Sentence 1: at most 14 words, the single most surprising fact WITH its number, about something the viewer
    knows. Never a greeting, the channel name, "in this video" or "today we will".
  - By 10 seconds: the viewer knows the one question the video answers and why it touches their own money/life.
  - By 30 seconds: promise the payoff ("by the end you'll see who really gets the money") and give one small
    surprise already, so the promise feels real.
  - Scene 1 board: something big appears at "at": 0 (the number as a counter/stack/text, or the character with
    a reaction); no empty first second.
  - Scenes 1-3 together: at most ~75 words, short sentences, no background history yet.
- Talk like a smart friend: short sentences, questions to the viewer ("Guess how much...", "Think about it."),
  light humour is fine. American English, plain words, no jargon without a one-line explanation.
- 16-26 scenes, 750-900 narration words total (about 5-6 minutes). Cut anything that does not move the story.
- Board: draw what is said, when it is said. A number appears as a stack, counter or labelled object at the
  moment it is spoken. People show emotion (mood) that matches the story.
- Ending: a memorable last line, then one short natural subscribe line."""

NARRATION_RULES_EN = """Narration rules (read by a text-to-speech voice, so these rules matter):
- English only. Short sentences (8-18 words). End sentences with ".", "?" or "!"; use "," for natural pauses.
- Write numbers the way a narrator says them: "about forty thousand dollars", "eight point five percent",
  "twenty twenty-six". Digits are only for the board. No abbreviations a voice would misread (write "for
  example", "percent", "million").
- First 2 scenes = hook: a surprising fact or question within 15 seconds; no "hey guys, welcome back" intros,
  no "smash that like button" begging. One short, natural subscribe line near the end only.
- Explain WHY and HOW with evidence; give the viewer a genuine insight they could repeat to a friend.
- Explanation and education only. NEVER advise buying/selling any stock, fund or crypto, never promise returns.
  If relevant, say once that this is not financial advice.
- Do not invent quotes. Only real, sourced quotes.
- Choose 2 Shorts: each a self-contained 25-55 second idea made of consecutive scenes, plus a strong hook.
"""


LENGTH_EN = "16-26 scenes, 750-900 narration words total (about 5-6 minutes)"

DOC_RULES_EN = """STORY RULES (brand documentary, like the top "The Entire History of X" channels; follow strictly):
- Tell the TRUE story of ONE famous company or product in time order, with this channel's angle: how it made (or
  lost) money in each era. Real people (founders, CEOs) are named in the narration with sourced facts only.
  Never invent dialogue: a quote must be real, sourced and attributed ("as he told the Seattle Times in 2018").
- "cast" = up to 3 real people of the story, each with an English "look" of a generic person of that era (age,
  clothes, hair); in pictures they are never a likeness of the real person and never named.
- COLD OPEN (first 20-30 seconds): open INSIDE one real, dated moment from the most dramatic point of the story
  (a crisis, a launch, a decision), told as a scene in the present tense: a place, a year, a person, one small
  physical detail ("June 2015. A small shop in Delhi. The shopkeeper's hands are shaking."). Then the stakes
  number. Then the ONE question the video answers ("So how did it get here, and how did it survive?").
  Never a greeting, the channel name, "in this video" or "today we will".
- Then jump back to the beginning ("To understand it, we have to go back to 1976.") and tell it in chapters in
  time order: the origin problem, the first idea, the move that made the money, the rise, the crisis or turning
  point, what happened next, today. Each chapter = consecutive scenes with the same "section" name.
- End every chapter on a small hook that pulls into the next ("And that road ran through Japan.").
- Put the viewer's own life in it: one or two moments the audience has lived with this product (where, when,
  how), so the story feels like theirs.
- One twist the viewer can repeat to a friend: the surprising money truth behind the famous thing.
- A mini-reveal every 45-60 seconds; never a list of facts.
- Ending: answer the cold open's question, call back to the opening moment in one line, then ONE easy comment
  question about the viewer's own habit ("What do you always buy at Costco?"), then one short subscribe line.
- FIRST 30 SECONDS (this decides whether YouTube keeps showing the video; check it first):
  - Sentence 1: at most 14 words, a place and a year or a vivid detail of the opening moment.
  - By 20 seconds: the stakes number and the one question the video answers.
  - Scene 1 board: something big appears at "at": 0 (the place and year as text, or the moment's main object);
    no empty first second.
- Every number and date comes from the research sources; date money figures ("in fiscal 2025").
- __LENGTH__. Cut anything that does not move the story.
- Board: draw what is said, when it is said. A number appears as a stack, counter or labelled object at the
  moment it is spoken. People show emotion (mood) that matches the story.
- Talk like a storyteller: short sentences, present tense inside scenes, questions to the viewer, no jargon
  without a one-line explanation."""

DOC_THUMB_EN = ("- \"scene\": English, 20-45 words: the story's most dramatic period moment or its famous product, big "
                "and close, with period detail; NO host or narrator in the picture (this channel's thumbnails are "
                "documentary posters); no written text in the picture. The words may give the year range "
                "(\"1976 TO 2026\") or ONE big number.")


def is_documentary(cfg) -> bool:
    """23 Dec (growth plan): channel.story_mode: documentary = the brand-history format of Prasad's reference."""
    return str(cfg.get("channel.story_mode", "") if cfg is not None else "").lower() == "documentary"


def length_rule(cfg) -> str:
    """Scenes, words and minutes from the channel's own settings (before, the prompts always said 750-900 words
    while the channel files asked the quality check for 1000-1150, so scripts were sent back to be fixed)."""
    if cfg is None:
        return LENGTH_EN
    w_lo, w_hi = cfg.get("quality.min_words", 750), cfg.get("quality.max_words", 900)
    s_lo, s_hi = cfg.get("quality.min_scenes", 16), cfg.get("quality.max_scenes", 26)
    m_lo, m_hi = cfg.get("production.target_minutes", [5, 6])
    return f"{s_lo}-{s_hi} scenes, {w_lo}-{w_hi} narration words total (about {m_lo}-{m_hi} minutes)"


def story_rules(cfg) -> str:
    if is_documentary(cfg):
        return DOC_RULES_EN.replace("__LENGTH__", length_rule(cfg))
    return V3_RULES_EN.replace(LENGTH_EN, length_rule(cfg))


def words_rule(cfg) -> str:
    if cfg is None:
        return "750-900"
    return f"{cfg.get('quality.min_words', 750)}-{cfg.get('quality.max_words', 900)}"


def documentary_thumb(prompt: str, cfg) -> str:
    """The cinema thumbnail rule asks for the host acting in the scene; a documentary channel has no host on it."""
    if not is_documentary(cfg) or cfg.get("look.thumb_host", True):
        return prompt
    p = re.sub(r'- "scene": English, 20-45 words: the host ACTING[^\n]*\n[^\n]*\n[^\n]*picture\.', lambda m: DOC_THUMB_EN,
               prompt)
    # the cinema retention rules open on a number; a documentary opens inside one real moment, then the number
    return p.replace("- Seconds 0-7: prove the title/thumbnail promise with ONE concrete, surprising example or number",
                     "- Seconds 0-7: open inside the real dated moment of the cold open (documentary channel), then the "
                     "stakes number by 20 seconds; this proves the title/thumbnail promise with ONE concrete example or number")


def build_prompt_v3_en(cfg, topic: dict, structure: str, learnings: dict, prev_titles: list[str],
                       object_kinds: str) -> str:
    host = str(cfg.get("channel.host", "") or "")
    host_line = (f"\nThe narrator is {host}, the channel's host (the cartoon character on screen). She may say her name "
                 f"once, in the last 20 seconds (\"I'm {host}, and...\"), never in the opening.") if host else ""
    return f"""You are the Script Writing agent for the faceless English YouTube channel "{cfg.get('channel.name')}".{host_line}
Niche: {cfg.get('channel.niche')}. Audience: {cfg.get('channel.audience')}.

TODAY'S DATE: {date.today().isoformat()}
TOPIC: {topic.get('topic')}
OUR ANGLE: {topic.get('angle')}
WHY NOW: {topic.get('why_now')}
STARTING SOURCES: {json.dumps(topic.get('key_sources', []))}
NARRATIVE STRUCTURE TO USE (mandatory, so videos never feel templated): {structure}
CHANNEL FORMAT (what makes this channel recognisable; keep it, but vary everything else): {cfg.get('channel.format_notes', '') or 'none'}
LEARNINGS FROM ANALYTICS: {json.dumps(learnings, ensure_ascii=False) if learnings else '(none yet)'}
RECENT VIDEO TITLES (do not reuse their hooks or phrasing): {json.dumps(prev_titles[-10:], ensure_ascii=False)}

WHAT WINS IN THIS NICHE (real YouTube data from our research; follow these patterns, beat them with a better angle and better facts, never copy a video):
{chr(10).join('- ' + x for x in cfg.get('channel.winning_angles', []) or []) or '(not measured yet)'}

STEP 1 — RESEARCH: Use web search and fetch to collect real, current, verifiable facts and numbers (official
statistics, company filings, government and regulator data, reputable news). Every number in the script must
come from a source you actually opened. If a number cannot be verified, do not use it. Prefer the latest year.
FRESHNESS (mandatory): compare every source's date with TODAY'S DATE. Search specifically for the most recent
figures (last 30-60 days). Never present a number older than 60 days as "today" or "now" — say when it was
true (e.g. "in May twenty twenty-six"). If the situation has changed since, the script must say so.

STEP 2 — WRITE an original whiteboard story script.
{story_rules(cfg)}
{NARRATION_RULES_EN}
Reply with ONLY valid JSON in exactly this schema:
{SCHEMA_DOC_V3_EN.replace("OBJECT_KINDS", object_kinds)}"""


def retention_prompt_v3_en(script: dict, cfg=None) -> str:
    return _fit(f"""You are the Retention Editor of a top YouTube storytelling channel. A viewer can leave at any second.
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
   questions to the viewer, a twist ("But here's the catch..."). Remove repetition and abstract talk; keep
   750-900 words.
3. Open loop planted early and paid off at the end; a mini-reveal every 45-60 seconds.
4. Board: every sentence brings something new; what is drawn matches what is said at that moment; numbers
   appear exactly when spoken; max 3 people/objects per scene; ids referenced by flow/arrow/bubble/circle exist.
5. Keep facts, numbers and sources unchanged (already fact-checked). Narration in English, numbers written as
   spoken words in narration (digits only on the board).
Keep the same JSON schema. Reply with ONLY JSON: {{"changes": ["short list"], "script": <the full improved script JSON>}}

SCRIPT:
{json.dumps(script, ensure_ascii=False)}""", cfg)


def critic_prompt_en(script: dict, cfg=None) -> str:
    today = date.today().isoformat()
    return _fit(f"""You are the Script Critic (a separate, skeptical editor). Review this script JSON for an English
YouTube explainer. Check and FIX directly:
1. Facts: any number or claim that is not supported by the listed sources, internally inconsistent, or likely
   outdated — verify with web search; correct or remove it. Keep the sources list accurate.
2. Advice: remove anything that sounds like financial or investment advice, return promises, or buy/sell calls.
3. Voice: rewrite sentences that sound robotic, repetitive, too formal, or too long (>20 words). Narration in
   plain American English, numbers written as spoken words.
4. Originality: remove generic filler ("In today's video", "without further ado"), cliches and padding.
5. Board text (labels, bubbles, text) is short; numbers as digits. Board numbers must match the narration exactly.
6. Freshness: today is {today}. Any number older than 60 days must be clearly dated in narration and on screen,
   and must not be called current. If newer data exists (check with web search), use it or mention the change.
   "working_title" and "thumbnail_idea.text" must be true TODAY (no outdated records or prices).
7. Keep 16-26 scenes, 750-900 narration words, and the same JSON schema (cast, board events). Keep the
   "shorts" and "thumbnail_idea" fields valid.

Reply with ONLY JSON: {{"issues_found": ["short list"], "script": <the full corrected script JSON>}}

SCRIPT:
{json.dumps(script, ensure_ascii=False)}""", cfg)


DOC_FIRST30 = """0. FIRST 30 SECONDS (this decides whether YouTube keeps showing the video; check it first):
   - The video opens INSIDE one real, dated moment (a place, a year, a person, one physical detail), in the
     present tense. Sentence 1: at most 14 words. Never a greeting, the channel name, "in this video".
   - By 20 seconds: the stakes number and the ONE question the video answers.
   - Scene 1 board: something big appears at "at": 0 (the place and year, or the moment's main object); no empty
     first second.
   - After the cold open the story goes back to the beginning in time order; every chapter ends on a hook.
"""


def _fit(prompt: str, cfg) -> str:
    """Channel word counts (and the documentary opening) in the critic and retention prompts."""
    p = prompt.replace("750-900", words_rule(cfg))
    if is_documentary(cfg):
        p = re.sub(r"0\. FIRST 30 SECONDS.*?no background history yet\.\n", lambda m: DOC_FIRST30, p, flags=re.S)
        p = p.replace("Make it feel like a story about the character, not a lecture",
                      "Make it feel like a true story told by a documentary narrator, not a lecture")
    return p
