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
    draft = claude.ask("script", build_prompt(cfg, topic, topic.get("structure", ""), learnings, prev_titles),
                       tools=["WebSearch", "WebFetch"], max_turns=60)
    write_json(wd / "script_draft.json", draft)
    reviewed = claude.ask("critic", critic_prompt(draft), tools=["WebSearch", "WebFetch"], max_turns=40)
    script = reviewed.get("script", draft) if isinstance(reviewed, dict) else draft
    write_json(wd / "critic_notes.json", {"issues_found": reviewed.get("issues_found", []) if isinstance(reviewed, dict) else []})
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
