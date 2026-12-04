"""Script Writing agent: research + original Hinglish script (Claude with web search), then a separate
critic pass (fact/advice/originality review), then local quality gates. Output: work/<id>/script.json"""
from __future__ import annotations

import json
import re
from datetime import date

from ..llm import read_json, write_json
from ..log import get_logger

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


def critic_prompt(script: dict) -> str:
    today = date.today().isoformat()
    return f"""You are the Script Critic (a separate, skeptical editor). Review this script JSON for a Hinglish
YouTube explainer. Check and FIX directly:
1. Facts: any number or claim that is not supported by the listed sources, internally inconsistent, or likely
   outdated — verify with web search; correct or remove it. Keep the sources list accurate.
2. Advice: remove anything that sounds like investment advice, return promises, or buy/sell calls.
3. Voice: rewrite sentences that sound robotic, repetitive, too formal, or too long (>20 words). Keep narration
   Devanagari only, numbers as Hindi words, English words transliterated in Devanagari.
4. Originality: remove generic filler ("आज के इस वीडियो में", "तो चलिए शुरू करते हैं"), cliches and padding.
5. Visual text must be English/Roman only and short. Charts must use values that match the narration.
6. Freshness: today is {today}. Any number older than 60 days must be clearly dated in narration and on screen,
   and must not be called current. If newer data exists (check with web search), use it or mention the change.
   "working_title" and "thumbnail_idea.text" must be true TODAY (no outdated records or prices).
7. Keep 22-40 scenes and the same JSON schema. Keep the "shorts" and "thumbnail_idea" fields valid.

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
    make = build_prompt_v2 if is_v2(cfg) else build_prompt
    draft = claude.ask("script", make(cfg, topic, topic.get("structure", ""), learnings, prev_titles),
                       tools=["WebSearch", "WebFetch"], max_turns=60)
    write_json(wd / "script_draft.json", draft)
    reviewed = claude.ask("critic", critic_prompt(draft), tools=["WebSearch", "WebFetch"], max_turns=40)
    script = reviewed.get("script", draft) if isinstance(reviewed, dict) else draft
    write_json(wd / "critic_notes.json", {"issues_found": reviewed.get("issues_found", []) if isinstance(reviewed, dict) else []})
    if is_v2(cfg):
        tightened = claude.ask("retention", boring_prompt(script), max_turns=10)
        if isinstance(tightened, dict) and isinstance(tightened.get("script"), dict) and tightened["script"].get("scenes"):
            script = tightened["script"]
            write_json(wd / "retention_notes.json", {"changes": tightened.get("changes", [])})
    prev = previous_narrations(cfg, db, exclude_id=vid)
    for attempt in range(2):
        problems = check_script(cfg, script, prev)
        if not problems:
            break
        log.warning("Quality issues (attempt %d): %s", attempt + 1, problems)
        script = claude.ask("fix_script", fix_prompt(script, problems), max_turns=10)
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
