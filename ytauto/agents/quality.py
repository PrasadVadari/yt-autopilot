"""Local quality gates: protects monetization (originality, no advice, no Devanagari on screen, structure)."""
from __future__ import annotations

import re

from ..llm import read_json

DEVANAGARI = re.compile(r"[ऀ-ॿ]")
LATIN = re.compile(r"[A-Za-z]")
VISUAL_TYPES = {"title", "stat", "chart", "compare", "timeline", "list", "quote", "stock", "image", "kinetic"}
GRAPHIC_TYPES = VISUAL_TYPES - {"stock"}


def _words(text: str) -> list[str]:
    return re.findall(r"[ऀ-ॿ]+|\w+", text.lower())


def shingles(text: str, n: int = 3) -> set[tuple]:
    w = _words(text)
    return {tuple(w[i:i + n]) for i in range(max(0, len(w) - n + 1))}


def similarity(a: str, b: str) -> float:
    sa, sb = shingles(a), shingles(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def narration_text(script: dict) -> str:
    return " ".join(s.get("narration", "") for s in script.get("scenes", []))


def previous_narrations(cfg, db, exclude_id: int | None = None) -> list[str]:
    out = []
    for v in db.list_videos(kind="long", limit=60):
        if v["id"] == exclude_id or not v.get("workdir"):
            continue
        s = read_json(cfg.path(v["workdir"]) / "script.json")
        if s:
            out.append(narration_text(s))
    return out


def _visual_strings(vis: dict) -> list[str]:
    out: list[str] = []

    def walk(x):
        if isinstance(x, str):
            out.append(x)
        elif isinstance(x, dict):
            for k, val in x.items():
                if k not in ("type", "kind", "query"):
                    walk(val)
        elif isinstance(x, list):
            for i in x:
                walk(i)
    walk(vis)
    return out


def _norm(t: str) -> str:
    return re.sub(r"[\s।?!,.\-—\"']+", "", t or "")


def _check_beats(sc: dict) -> list[str]:
    """Style v2: a scene is a list of beats (shots). Checks the shot list, not the art."""
    p, sid = [], sc.get("id")
    beats = sc.get("beats") or []
    joined = _norm("".join(str(b.get("text", "")) for b in beats))
    nar = _norm(sc.get("narration", ""))
    if nar and (len(joined) < 0.85 * len(nar) or len(joined) > 1.15 * len(nar)):
        p.append(f"scene {sid}: beats text must cover the narration exactly (joined beats != narration)")
    for i, b in enumerate(beats, 1):
        vis = b.get("visual") or {}
        t = vis.get("type")
        if t not in VISUAL_TYPES or t == "stock":
            p.append(f"scene {sid} beat {i}: unknown visual type {t!r}")
            continue
        if t == "image" and not str(vis.get("query", "")).strip():
            p.append(f"scene {sid} beat {i}: image beat needs a query")
        if any(DEVANAGARI.search(x) for x in _visual_strings(vis)):
            p.append(f"scene {sid} beat {i}: on-screen visual text must be English/Roman, not Devanagari")
        if t == "chart":
            labels, values = vis.get("labels") or [], vis.get("values") or []
            if len(labels) != len(values) or not 2 <= len(values) <= 10:
                p.append(f"scene {sid} beat {i}: chart needs 2-10 labels with matching values")
            elif not all(isinstance(x, (int, float)) for x in values):
                p.append(f"scene {sid} beat {i}: chart values must be numbers")
    return p


BOARD_TYPES = {"person", "object", "bubble", "flow", "arrow", "stack", "compare", "counter", "text", "circle", "cross"}


def _sentence_count(narration: str) -> int:
    """Same split as the voice step (।/?/!/. and very long sentences at commas), because board "at" indexes
    the voice's sentences. English needs the ".", which the old Hindi-only split missed."""
    from .voice import split_sentences
    text = re.sub(r"\s+", " ", narration or "").strip()
    return max(1, len(split_sentences(text)))


def _check_board(sc: dict, cast_ids: set) -> list[str]:
    """Style v3 (whiteboard): the scene's board events must be drawable."""
    p, sid = [], sc.get("id")
    board = sc.get("board") or []
    if not board:
        return [f"scene {sid}: board is empty (each scene needs 2-6 board elements)"]
    nsent = _sentence_count(sc.get("narration", ""))
    ids = {str(e.get("id")) for e in board if e.get("id") is not None}
    slots = 0
    for i, e in enumerate(board, 1):
        t = e.get("type")
        if t not in BOARD_TYPES:
            p.append(f"scene {sid} board {i}: unknown type {t!r}")
            continue
        try:
            at = int(e.get("at", 0))
        except (TypeError, ValueError):
            at = -1
        if not 0 <= at < nsent:
            p.append(f"scene {sid} board {i}: 'at' must be a sentence index 0-{nsent - 1}")
        if t in ("person", "object"):
            slots += 1
        if t == "person" and str(e.get("who")) not in cast_ids:
            p.append(f"scene {sid} board {i}: person 'who' must be a cast id")
        for ref in ("from", "to", "target"):
            if t in ("flow", "arrow", "circle", "cross") and ref in e and str(e[ref]) not in ids:
                p.append(f"scene {sid} board {i}: {ref} {e[ref]!r} is not an element id in this scene")
        if t == "bubble" and str(e.get("who")) not in ids:
            p.append(f"scene {sid} board {i}: bubble 'who' must be an element id in this scene")
        if t == "stack":
            try:
                float(e.get("value"))
            except (TypeError, ValueError):
                p.append(f"scene {sid} board {i}: stack value must be a number")
        if t == "counter":
            try:
                float(e.get("to"))
            except (TypeError, ValueError):
                p.append(f"scene {sid} board {i}: counter 'to' must be a number")
    if slots > 3:
        p.append(f"scene {sid}: max 3 people/objects per board (has {slots})")
    return p


def check_script(cfg, script: dict, previous: list[str]) -> list[str]:
    from ..lang import is_en
    english = is_en(cfg)
    p: list[str] = []
    scenes = script.get("scenes") or []
    if not isinstance(scenes, list) or not scenes:
        return ["script has no scenes"]
    n = len(scenes)
    if n < cfg.get("quality.min_scenes", 18) or n > cfg.get("quality.max_scenes", 45):
        p.append(f"scene count {n} outside {cfg.get('quality.min_scenes')}-{cfg.get('quality.max_scenes')}")
    text = narration_text(script)
    wc = len(text.split())
    if wc < cfg.get("quality.min_words", 1000) or wc > cfg.get("quality.max_words", 1900):
        p.append(f"narration has {wc} words; needs {cfg.get('quality.min_words')}-{cfg.get('quality.max_words')}")
    srcs = [s for s in script.get("sources", []) if str(s.get("url", "")).startswith("http")]
    if len(srcs) < cfg.get("quality.min_sources", 3):
        p.append(f"only {len(srcs)} sources with URLs; need {cfg.get('quality.min_sources')}")
    stock = 0
    for sc in scenes:
        sid = sc.get("id")
        nar = sc.get("narration", "")
        if not nar.strip():
            p.append(f"scene {sid}: empty narration")
        if english:
            if DEVANAGARI.search(nar):
                p.append(f"scene {sid}: narration must be English only")
        elif LATIN.search(nar):
            p.append(f"scene {sid}: narration contains Roman letters; transliterate to Devanagari")
        if "board" in sc or "beats" in sc:
            if "beats" in sc and "board" not in sc:
                from .motion_prompt import check_beats, is_cinema
                p += check_beats(sc, _sentence_count(sc.get("narration", "")), is_cinema(cfg))
                if is_cinema(cfg) and sc is script.get("scenes", [None])[-1]:
                    from .motion_prompt import check_pictures, max_pictures
                    p += check_pictures(script, max_pictures(cfg))
            else:
                p += _check_board(sc, {str(c.get("id")) for c in script.get("cast") or []})
            continue
        if sc.get("beats"):
            p += _check_beats(sc)
            continue
        vis = sc.get("visual") or {}
        t = vis.get("type")
        if t not in VISUAL_TYPES:
            p.append(f"scene {sid}: unknown visual type {t!r}")
            continue
        if t == "stock":
            stock += 1
            if not str(vis.get("query", "")).strip():
                p.append(f"scene {sid}: stock visual needs a query")
        if any(DEVANAGARI.search(s) for s in _visual_strings(vis)):
            p.append(f"scene {sid}: on-screen visual text must be English/Roman, not Devanagari")
        if t == "chart":
            labels, values = vis.get("labels") or [], vis.get("values") or []
            if len(labels) != len(values) or not 2 <= len(values) <= 10:
                p.append(f"scene {sid}: chart needs 2-10 labels with matching values")
            elif not all(isinstance(x, (int, float)) for x in values):
                p.append(f"scene {sid}: chart values must be numbers")
    if n and stock / n > cfg.get("stock.max_stock_share", 0.45) + 1e-9:
        p.append(f"{stock}/{n} scenes are stock footage; max share is {cfg.get('stock.max_stock_share')}")
    if str(cfg.get("production.visual", "board")) == "cinema":
        # 14 Dec (Prasad): numbers and charts only for the key moments, never all over the story
        from .motion_prompt import OVERLAY_TYPES
        n_ov = sum(1 for sc in scenes for b in (sc.get("beats") or [])
                   if isinstance(b, dict) and b.get("type") in OVERLAY_TYPES and not b.get("tally"))
        if n_ov > 8:
            p.append(f"{n_ov} number/chart overlays - at most 8 per video: keep only THE key number of a moment, "
                     "turn the others into picture shots (type scene)")
    low = text.lower()
    for phrase in cfg.get("quality.banned_phrases", []):
        if phrase.lower() in low:
            p.append(f"banned phrase present: {phrase!r}")
    for prev in previous:
        sim = similarity(text, prev)
        if sim > cfg.get("quality.max_similarity", 0.35):
            p.append(f"too similar to a previous script (similarity {sim:.2f}); rewrite with fresh phrasing")
            break
    shorts = script.get("shorts") or []
    ids = {s.get("id") for s in scenes}
    for i, sh in enumerate(shorts):
        if not sh.get("scene_ids") or not set(sh["scene_ids"]) <= ids:
            p.append(f"short {i + 1}: scene_ids invalid")
    return p
