"""AI illustrations on Cloudflare Workers AI's free plan (10,000 neurons a day, no card, hard stop above it).

Models (both Apache-2.0 weights, outputs usable commercially):
  - FLUX.2 [klein] 4B: prompt + up to 4 reference images (each < 512x512). Used for every scene with the channel's
    character, so the character looks the same in all pictures (~110 neurons for 1024x576).
  - FLUX.1 [schnell]: prompt only, square 1024 output that we crop (~58 neurons).
We keep our own count of neurons used today (UTC day, like Cloudflare) and stop before the free allowance runs
out, so a night run never fails half way: the caller falls back to the motion-infographic beat instead.

Secrets: CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_API_TOKEN (GitHub Actions secrets; never in the repo or the chat)."""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import io
import json
import math
import os
import time
from pathlib import Path

import requests
from PIL import Image

API = "https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/{model}"
KLEIN = "@cf/black-forest-labs/flux-2-klein-4b"
SCHNELL = "@cf/black-forest-labs/flux-1-schnell"
DAILY_FREE = 10_000
SAFETY = 9_000            # stop here; leave room for retries and our estimate being a little low

# One look for every channel's pictures: clean editorial cartoon. No words in the picture (models write text
# badly); our engine puts numbers, labels and captions on top.
STYLE = ("clean modern cartoon editorial illustration, bold dark outlines, flat colors with soft shading, "
         "warm lighting, detailed background, 16:9 composition, no text, no letters, no words, no logos, "
         "no watermark")


class ArtUnavailable(Exception):
    """No keys, daily budget used up, or the service failed: use a motion beat instead."""


def enabled() -> bool:
    return bool(os.environ.get("CLOUDFLARE_ACCOUNT_ID") and os.environ.get("CLOUDFLARE_API_TOKEN"))


def tiles(w: int, h: int) -> int:
    return math.ceil(w / 512) * math.ceil(h / 512)


# 13 Dec: our estimate said ~8,600 neurons when Cloudflare already refused (10,000), so real use is at least
# ~20% higher than the price list suggests; count 1.3x to stay safe.
REAL_FACTOR = 1.3
OVERLAY_TYPES = {"number", "bars", "line", "versus", "list", "stamp"}


def cost(model: str, w: int, h: int, n_refs: int = 0, steps: int = 4) -> float:
    if model == SCHNELL:
        return (tiles(1024, 1024) * 4.80 + steps * 9.60) * REAL_FACTOR
    return (tiles(w, h) * 26.05 + n_refs * 5.37) * REAL_FACTOR


class Budget:
    """Neurons used today (UTC), kept in a small json file next to the image cache."""

    def __init__(self, path: Path, limit: float = SAFETY):
        self.path, self.limit = Path(path), limit

    def _load(self) -> dict:
        today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
        try:
            d = json.loads(self.path.read_text())
        except (OSError, ValueError):
            d = {}
        if d.get("day") != today:
            d = {"day": today, "used": 0.0, "images": 0}
        return d

    def left(self) -> float:
        return self.limit - self._load()["used"]

    def spend(self, n: float):
        d = self._load()
        d["used"] = round(d["used"] + n, 2)
        d["images"] += 1
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(d))


def _small_ref(p: Path) -> bytes:
    """Reference images must be smaller than 512x512."""
    im = Image.open(p).convert("RGB")
    im.thumbnail((500, 500))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def _decode(resp: requests.Response) -> Image.Image:
    if resp.status_code == 429:
        try:
            body = str(resp.json().get("errors") or resp.text)[:300]
        except Exception:
            body = str(getattr(resp, "text", ""))[:300]
        raise ArtUnavailable(f"Cloudflare refused (429): {body}")
    if resp.headers.get("content-type", "").startswith("image/"):
        return Image.open(io.BytesIO(resp.content)).convert("RGB")
    try:
        js = resp.json()
    except ValueError:
        raise ArtUnavailable(f"HTTP {resp.status_code}: not json")
    if not js.get("success", resp.ok) or not (js.get("result") or {}).get("image"):
        raise ArtUnavailable(f"HTTP {resp.status_code}: {str(js.get('errors') or js)[:300]}")
    return Image.open(io.BytesIO(base64.b64decode(js["result"]["image"]))).convert("RGB")


def _cover(im: Image.Image, w: int, h: int) -> Image.Image:
    s = max(w / im.width, h / im.height)
    im = im.resize((max(w, round(im.width * s)), max(h, round(im.height * s))), Image.LANCZOS)
    x, y = (im.width - w) // 2, (im.height - h) // 2
    return im.crop((x, y, x + w, y + h))


def generate(prompt: str, out: Path, *, w: int = 1024, h: int = 576, seed: int = 1, refs=(), model: str = KLEIN,
             style: str = STYLE, cache_dir: Path | None = None, budget: Budget | None = None,
             session=None, tries: int = 3) -> Path:
    """Make one picture and save it as `out` (jpg). Same inputs → same cached file, no second call."""
    if not enabled():
        raise ArtUnavailable("CLOUDFLARE_ACCOUNT_ID / CLOUDFLARE_API_TOKEN not set")
    refs = [Path(r) for r in refs][:4]
    full = f"{prompt.strip().rstrip('.')}. {style}" if style else prompt
    key = hashlib.sha1(json.dumps([model, full, w, h, seed, [hashlib.sha1(r.read_bytes()).hexdigest() for r in refs]])
                       .encode()).hexdigest()[:16]
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cached = Path(cache_dir) / f"{key}.jpg" if cache_dir else None
    if cached and cached.exists():
        out.write_bytes(cached.read_bytes())
        return out
    need = cost(model, w, h, len(refs))
    if budget and budget.left() < need:
        raise ArtUnavailable(f"daily budget: {budget.left():.0f} neurons left, need {need:.0f}")
    url = API.format(acc=os.environ["CLOUDFLARE_ACCOUNT_ID"], model=model)
    hdr = {"Authorization": f"Bearer {os.environ['CLOUDFLARE_API_TOKEN']}"}
    http = session or requests
    err = None
    for i in range(tries):
        try:
            if model == SCHNELL:
                r = http.post(url, headers=hdr, json={"prompt": full[:2048], "steps": 4}, timeout=120)
            else:
                files = {"prompt": (None, full[:2048]), "width": (None, str(w)), "height": (None, str(h)),
                         "seed": (None, str(seed))}
                for j, rp in enumerate(refs):
                    files[f"input_image_{j}"] = (f"ref{j}.png", _small_ref(rp), "image/png")
                r = http.post(url, headers=hdr, files=files, timeout=120)
            im = _decode(r)
            break
        except ArtUnavailable as e:
            err = e
            if "flagged" in str(e) and model != SCHNELL:
                # the safety filter sometimes flags harmless pictures; another seed usually passes
                seed += 1000
                files["seed"] = (None, str(seed))
                continue
            if "429" in str(e) or "HTTP 4" in str(e):
                raise
        except requests.RequestException as e:
            err = ArtUnavailable(f"network: {e}")
        time.sleep(4 * (i + 1))
    else:
        raise err or ArtUnavailable("failed")
    if budget:
        budget.spend(need)
    im = _cover(im, w, h)
    im.save(out, quality=92)
    if cached:
        cached.parent.mkdir(parents=True, exist_ok=True)
        cached.write_bytes(out.read_bytes())
    return out


def character_prompt(desc: str, pose: str = "standing, arms crossed, confident friendly smile") -> str:
    return (f"full body character portrait of {desc}, {pose}, centered, plain pure white background, "
            "no shadow on background")


def scene_with_character(scene: str, desc: str) -> str:
    """Keep the person from the reference image but NOT their pose: the reference is a standing arms-crossed sheet,
    and without saying so the model copies that pose into every scene."""
    return (f"{scene}. The person is the same character as in image 0 ({desc}): keep exactly the same face, hair "
            "and outfit (add nothing they do not wear in image 0), but give them a new pose and facial expression that fit this scene, not arms crossed")


CLEAN = ("No text, letters, words or numbers anywhere in the picture: phone and laptop screens, papers, signs, "
         "labels and calendars are blank or show only simple shapes, icons or a plain chart. Every person has exactly "
         "two arms and two hands with five fingers each, both clearly attached to their own body.")
STRICT = ("Simple clear pose: hands relaxed at the sides, in the pockets or holding ONE object with both hands. "
          "Screens and papers seen from the side, not readable.")


def clean_scene(scene: str) -> str:
    """Quoted words in a description make the model try to WRITE them (gibberish). Drop them."""
    import re
    s = re.sub(r'"[^"]*"|\u201c[^\u201d]*\u201d', "", scene)
    s = re.sub(r"\b(that|which)\s+(reads|says|shows the words?)\b[^.,;]*", "", s, flags=re.I)
    s = re.sub(r"\b(labeled|labelled|titled|captioned|reading)\b[^.,;]*", "", s, flags=re.I)
    return re.sub(r"\s+,", ",", re.sub(r"\s{2,}", " ", s)).strip()


def shot_prompt(beat: dict, desc: str, narrator_ref: Path | None = None,
                cast: dict | None = None) -> tuple[str, list]:
    """Picture prompt + reference images for one beat. The narrator (beat "char") and story people (beat "cast":
    ids from script["cast"], each with an English "look") keep their faces through the reference pictures."""
    scene = clean_scene(str(beat.get("scene") or "").strip())
    people, refs = [], []
    if beat.get("char") and desc:
        scene = scene.replace("The narrator", "The host").replace("the narrator", "the host")
        if narrator_ref is not None:
            refs.append(narrator_ref)
            people.append(f"the host is the person in image {len(refs) - 1} ({desc})")
        else:
            people.append(f"the host is {desc}")
    for cid in beat.get("cast") or []:
        c = (cast or {}).get(str(cid))
        if not c or len(refs) >= 4:
            continue
        name, look, ref = c
        if ref is not None:
            refs.append(ref)
            people.append(f"{name} is the person in image {len(refs) - 1} ({look})")
        else:
            people.append(f"{name} is {look}")
    if not people:
        return f"{scene}. {CLEAN}", []
    keep = ("Keep each person's face, hair and outfit exactly as in their image (add nothing they do not wear), "
            "but give them a new pose and facial expression that fit this scene, not arms crossed") if refs else ""
    return f"{scene}. {'; '.join(people)}. {keep}. {CLEAN}".replace("..", ".").strip(), refs


def probe(session=None) -> tuple[bool, str]:
    """Is the free Cloudflare allowance open right now? One tiny 1-step picture (~30 neurons).
    (False, message) only when Cloudflare itself refuses; network trouble counts as open."""
    if not enabled():
        return False, "no Cloudflare keys"
    url = API.format(acc=os.environ["CLOUDFLARE_ACCOUNT_ID"], model=SCHNELL)
    try:
        r = (session or requests).post(url, headers={"Authorization": f"Bearer {os.environ['CLOUDFLARE_API_TOKEN']}"},
                                       json={"prompt": "a small red apple", "steps": 1}, timeout=60)
    except requests.RequestException as e:
        return True, f"probe failed ({e}); assuming open"
    if r.status_code == 429 or (r.status_code >= 400 and "allocation" in r.text):
        return False, "Cloudflare free pictures used up for now (rolling 24 h)"
    return True, "ok"


def thin_overlays(script: dict, keep: int = 8) -> int:
    """At most `keep` number/chart overlays in a video, spread over it; the others become picture shots (their
    picture or a close-up). For scripts written before the 14 Dec rule. Returns how many were turned off."""
    ov = [b for sc in script.get("scenes", []) for b in (sc.get("beats") or [])
          if isinstance(b, dict) and b.get("type") in OVERLAY_TYPES and not b.get("tally")]  # running total stays
    if len(ov) <= keep:
        return 0
    step = len(ov) / keep
    kept = {id(ov[int(j * step + step / 2)]) for j in range(keep)}
    off = 0
    for b in ov:
        if id(b) not in kept:
            b["type"] = "scene"
            off += 1
    return off


REACT_PROMPTS = {
    "shock": "eyes wide and mouth open in shock, both hands raised at shoulder height with open palms",
    "laugh": "laughing out loud with eyes squeezed shut, both hands resting on her stomach",
    "eyebrow": "one eyebrow raised with a knowing, skeptical smirk, arms relaxed at her sides",
    "facepalm": "one hand covering her eyes in disbelief, the other arm relaxed at her side, slight wince",
    "thinking": "thinking hard, one finger tapping her chin, the other arm folded under it, eyes looking up",
    "nod": "a warm satisfied smile and a small nod, both hands relaxed at her sides",
}
REACT_KINDS = tuple(REACT_PROMPTS)


def reaction_prompt(kind: str, desc: str) -> str:
    return (f"Medium close-up, upper body, of the host reacting straight to the camera: {REACT_PROMPTS[kind]}. The "
            f"host is the person in image 0 ({desc}). Keep her face, hair and outfit exactly as in image 0. "
            f"Background: a softly blurred warm room, the face in the right half of the frame. {CLEAN}")
MAX_TALLY = 6
MAX_REACT = 6


def reactions_dir(cfg) -> Path:
    return Path(__file__).resolve().parent.parent / "assets" / "reactions" / cfg.channel_id


def reaction_path(cfg, kind: str, art_dir: Path | None = None) -> Path | None:
    """The channel's saved reaction picture, else one made earlier in this video's run."""
    for p in (reactions_dir(cfg) / f"{kind}.jpg", Path(art_dir) / f"react_{kind}.jpg" if art_dir else None):
        if p is not None and p.exists():
            return p
    return None


def wanted_reactions(script: dict) -> list[str]:
    ks = []
    for sc in script.get("scenes", []):
        for b in sc.get("beats") or []:
            k = str(b.get("react") or "").strip().lower() if isinstance(b, dict) else ""
            if k in REACT_KINDS and k not in ks:
                ks.append(k)
    return ks


def prepare_beats(cfg, script: dict, art_dir: Path | None = None) -> dict:
    """16 Dec story devices (Prasad: hold the viewer). Safe on any script, old or new, and idempotent:
    - running total: number beats with "tally": true count up from the previous total, all under one label
      (max 6; extra ones become normal cards)
    - reactions: a beat with "react": "shock" gets the host's reaction picture (assets/reactions/<channel>/),
      max 6 per video; unknown kinds or missing pictures are simply dropped."""
    beats = [b for sc in script.get("scenes", []) for b in (sc.get("beats") or []) if isinstance(b, dict)]
    rep = {"tally": 0, "react": 0}
    prev, label = None, ""
    for b in beats:
        if not b.get("tally"):
            continue
        if b.get("type") != "number" or rep["tally"] >= MAX_TALLY:
            b.pop("tally", None)
            continue
        label = label or str(b.get("label") or "RUNNING TOTAL").upper()[:24]
        b["label"] = label
        if prev is not None and "from" not in b:
            b["from"] = prev
        try:
            prev = float(str(b.get("value")).replace(",", "").replace("$", ""))
        except ValueError:
            pass
        rep["tally"] += 1
    for b in beats:
        k = str(b.get("react") or "").strip().lower()
        if not k:
            continue
        p = reaction_path(cfg, k, art_dir) if k in REACT_KINDS else None
        if p is not None and rep["react"] < MAX_REACT and b.get("type") in OVERLAY_TYPES:
            b["react_img"] = str(p)
            rep["react"] += 1
        else:
            b.pop("react_img", None)
    return rep


def generation_order(chosen, hooks, firsts) -> list[int]:
    """16 Dec: when Cloudflare ran out at 17:01, the last 1.5 minutes had ONE picture (the pictures were drawn in
    story order). Draw hook cuts and each scene's first picture first, then the rest interleaved (every 4th, ...),
    so a shortage leaves small gaps spread over the video instead of a dead ending."""
    head = sorted(k for k in chosen if k in set(hooks) | set(firsts))
    rest = sorted(k for k in chosen if k not in set(head))
    return head + rest[0::4] + rest[2::4] + rest[1::4] + rest[3::4]


def make_shots(cfg, script: dict, wd: Path, log=None, attach_only: bool = False) -> dict:
    """Draw a picture for every beat that has a "scene" description; writes beat["img"] (absolute path) into the
    script dict in place. First draws a reference sheet for each story person in script["cast"] that has a "look",
    so Neha looks like Neha in every shot. Stops early (beats then keep the previous picture) when the per-video or
    daily budget is used up or the service fails, so a video never fails because of art. Returns a small report."""
    ch = cfg.channel_id
    desc = str(cfg.get("art.character_desc", "") or "")
    ref = Path(str(cfg.get("art.character_ref", "") or f"assets/characters/{ch}.jpg"))
    if not ref.is_absolute():
        ref = Path(__file__).resolve().parent.parent / ref
    nref = ref if ref.exists() else None
    w, h = int(cfg.get("art.width", 1024)), int(cfg.get("art.height", 512))
    per_video = float(cfg.get("art.max_neurons_per_video", 4800))
    budget = Budget(Path(wd) / "aiart_budget.json", limit=min(SAFETY, per_video))
    out_dir = Path(wd) / "art"
    rep = {"made": 0, "reused": 0, "failed": 0, "cast": 0, "error": None}
    thin_overlays(script, int(cfg.get("art.max_overlays", 8)))
    stop = attach_only or not enabled()
    if stop and not attach_only:
        rep["error"] = "no Cloudflare keys"

    def fail(e):
        nonlocal stop
        rep["failed"] += 1
        rep["error"] = str(e)[:300]
        if log:
            log.warning("art: %s", e)
        if "budget" in str(e) or "429" in str(e) or "not set" in str(e):
            stop = True

    cast = {}
    for c in script.get("cast") or []:
        if not isinstance(c, dict) or not c.get("id"):
            continue
        look = str(c.get("look") or "").strip()
        if not look:
            # 13 Dec rehearsal: Claude wrote the old cast fields (role, color) without "look"; build a fixed look
            # from them so the person still keeps one face in every shot
            role = str(c.get("role") or "an ordinary person").strip()
            color = str(c.get("color") or "blue").strip()
            look = f"{role}, an ordinary American adult, wearing a plain {color} top and jeans"
            if not str(cfg.get("channel.language", "en")).startswith("en"):
                look = f"{role}, an ordinary Indian adult, wearing a plain {color} kurta or shirt"
        cp = out_dir / f"cast_{c['id']}.jpg"
        if not cp.exists() and not stop:
            try:
                generate(character_prompt(look, "standing, relaxed natural pose, friendly face"), cp, w=512, h=768,
                         seed=7, budget=budget, cache_dir=out_dir / "cache")
                rep["cast"] += 1
            except ArtUnavailable as e:
                fail(e)
        cast[str(c["id"])] = (str(c.get("name_en") or c.get("id")).capitalize(), look, cp if cp.exists() else None)

    # 16 Dec: host reaction pictures this script asks for and the channel does not have yet
    from . import picture_check as _pc
    for k in wanted_reactions(script):
        if stop or nref is None or reaction_path(cfg, k, out_dir) is not None:
            continue
        rp = out_dir / f"react_{k}.jpg"
        try:
            for attempt in range(2):
                generate(reaction_prompt(k, desc), rp, w=w, h=h, seed=11 + attempt * 1000, refs=[nref],
                         budget=budget, cache_dir=out_dir / "cache")
                res = _pc.check(rp) if _pc.enabled() else None
                if res is None or res["ok"]:
                    break
                log and log.info("art: reaction %s flagged %s - redrawing", k, res["problems"])
            rep["reactions_made"] = rep.get("reactions_made", 0) + 1
        except ArtUnavailable as e:
            fail(e)
    rep.update(prepare_beats(cfg, script, out_dir))

    # 14 Dec: the budget ran out two thirds into the video and the rest had no pictures at all. Now: count the
    # pictures we can afford FIRST, give every scene its first picture, spread the rest evenly over the video,
    # and let every other beat reuse the last picture (the cinema engine shows it as a close-up, like a film cut)
    cands = []                                  # (scene, beat index, beat)
    for sc in script.get("scenes", []):
        for i, b in enumerate(sc.get("beats") or []):
            if not isinstance(b, dict) or not str(b.get("scene") or "").strip():
                continue
            if i > 0 and str(b.get("type")) in OVERLAY_TYPES and not b.get("new_picture"):
                continue  # numbers/charts sit on the previous picture (dimmed)
            if i > 0 and b.get("keep"):
                continue  # the writer chose: same moment, the picture stays
            cands.append((sc, i, b))
    each = cost(KLEIN, w, h, 1)
    affordable = len(cands) if stop else max(0, int(budget.left() // each))
    from . import picture_check
    checking = not stop and bool(cfg.get("art.check_pictures", True)) and picture_check.enabled()
    reserve = min(10, affordable // 10) if checking else 0    # redraws for pictures with a 3rd hand / gibberish
    if affordable < len(cands) + reserve:
        affordable = max(0, affordable - reserve)
    rep["checked"] = rep["redrawn"] = rep["still_bad"] = 0
    firsts = [k for k, (sc, i, b) in enumerate(cands) if k == 0 or cands[k - 1][0] is not sc]
    # 16 Dec fast hook: the hook's quick cuts always get their pictures first
    hooks = [k for k, (sc, i, b) in enumerate(cands) if b.get("hook")]
    if affordable >= len(cands):
        chosen = set(range(len(cands)))
    else:
        chosen = set(hooks[:affordable])
        chosen |= set([k for k in firsts if k not in chosen][:max(0, affordable - len(chosen))])
        rest = [k for k in range(len(cands)) if k not in chosen]
        extra = affordable - len(chosen)
        if extra > 0 and rest:
            step = len(rest) / extra
            chosen |= {rest[min(len(rest) - 1, int(j * step + step / 2))] for j in range(extra)}
        log and log.info("art: %d pictures affordable for %d shots - spread evenly over the video",
                         affordable, len(cands))
    rep["planned"] = len(chosen)
    for k, (sc, i, b) in enumerate(cands):                 # pictures already on disk (a re-run)
        out = out_dir / f"s{int(sc['id']):03d}_{i:02d}.jpg"
        if out.exists():
            b["img"] = str(out.resolve())
            rep["reused"] += 1
    redraws_left = reserve if affordable < len(cands) else min(10, max(0, int(budget.left() // each) - len(chosen)))
    for k in generation_order(chosen, hooks, firsts):
        sc, i, b = cands[k]
        out = out_dir / f"s{int(sc['id']):03d}_{i:02d}.jpg"
        if stop or b.get("img"):
            continue
        prompt, refs = shot_prompt(b, desc, nref, cast)
        try:
            generate(prompt, out, w=w, h=h, seed=int(sc["id"]) * 100 + i, refs=refs,
                     budget=budget, cache_dir=out_dir / "cache")
            b["img"] = str(out.resolve())
            rep["made"] += 1
            if checking:
                res = picture_check.check(out)
                if res is not None:
                    rep["checked"] += 1
                    if not res["ok"] and redraws_left <= 0:
                        rep["still_bad"] += 1
                        log and log.info("art: %s flagged %s but no redraws left", out.name, res["problems"])
                    elif not res["ok"]:
                        redraws_left -= 1
                        log and log.info("art: %s flagged %s (%s) - redrawing", out.name, res["problems"],
                                         res["raw"].get("notes", ""))
                        alt = out.with_name(out.stem + "_v2.jpg")
                        try:
                            generate(f"{prompt} {STRICT}", alt, w=w, h=h, seed=int(sc["id"]) * 100 + i + 1000,
                                     refs=refs, budget=budget, cache_dir=out_dir / "cache")
                            rep["redrawn"] += 1
                            res2 = picture_check.check(alt)
                            if res2 is None or res2["ok"] or len(res2["problems"]) < len(res["problems"]):
                                alt.replace(out)
                            if res2 is not None and not res2["ok"]:
                                rep["still_bad"] += 1
                        except ArtUnavailable as e:
                            log and log.warning("art: redraw failed: %s", e)
        except ArtUnavailable as e:
            fail(e)
    # every beat gets a picture: the last one made before it (or the first one of the video)
    all_beats = [b for sc in script.get("scenes", []) for b in (sc.get("beats") or []) if isinstance(b, dict)]
    first = next((b["img"] for b in all_beats if b.get("img")), None)
    last = first
    for b in all_beats:
        if b.get("img"):
            last = b["img"]
        elif last:
            b["img"] = last
            b["reuse"] = True
    rep["neurons"] = budget._load()["used"]
    return rep


# 21 Dec: Cloudflare's free neurons are a ROLLING 24 h window. A run that starts < 24 h after the last heavy picture
# run finds only the leftover budget and runs out halfway (Christmas, 16 Dec). The probe above only draws one
# picture, so it cannot see this. A heavy run (produce/remake that took > HEAVY_MIN minutes) is treated as having
# drawn pictures until it ended - later than the real last picture, so the rule errs on the safe side.
WINDOW_HOURS = 24
HEAVY_MIN = 15
HEAVY_WORKFLOWS = ("produce.yml", "remake.yml")


def heavy_run_starts(runs: list[dict]) -> list:
    """27 Dec: START times of finished runs that drew a video's pictures. The next run draws at the same pace as
    the last one, so neurons come back as fast as it uses them: what matters is starting a day after the last
    START (counting from the END made every night start ~1 h later until a night was lost, 26 Dec)."""
    from datetime import datetime
    out = []
    for r in runs:
        if r.get("status") != "completed":
            continue
        try:
            t0 = datetime.fromisoformat(str(r["run_started_at"]).replace("Z", "+00:00"))
            t1 = datetime.fromisoformat(str(r["updated_at"]).replace("Z", "+00:00"))
        except (KeyError, ValueError):
            continue
        if (t1 - t0).total_seconds() >= HEAVY_MIN * 60:
            out.append(t0)
    return out


START_TOLERANCE_MIN = 30          # the nightly 22:10 trigger may fire a few minutes earlier than yesterday's start


def heavy_run_ends(runs: list[dict]) -> list:
    """End times (UTC datetimes) of finished runs that took long enough to have drawn a video's pictures."""
    from datetime import datetime
    out = []
    for r in runs:
        if r.get("status") != "completed":
            continue
        try:
            t0 = datetime.fromisoformat(str(r["run_started_at"]).replace("Z", "+00:00"))
            t1 = datetime.fromisoformat(str(r["updated_at"]).replace("Z", "+00:00"))
        except (KeyError, ValueError):
            continue
        if (t1 - t0).total_seconds() >= HEAVY_MIN * 60:
            out.append(t1)
    return out


def window_blocker(now=None, runs: list[dict] | None = None) -> str | None:
    """Reason to wait if a heavy picture run ended less than 24 h ago, else None. Fails open (None) when GitHub
    cannot be asked, so a network hiccup never stops production; the picture probe still runs."""
    from datetime import datetime, timedelta, timezone
    now = now or datetime.now(timezone.utc)
    if runs is None:
        runs = _recent_runs()
        if runs is None:
            return None
    gap = timedelta(hours=WINDOW_HOURS) - timedelta(minutes=START_TOLERANCE_MIN)
    starts = [t for t in heavy_run_starts(runs) if now - t < gap]
    if not starts:
        return None
    free = max(starts) + gap
    return (f"Cloudflare 24 h window not free yet (last picture run started {max(starts):%d %b %H:%M} UTC; "
            f"free after {free:%d %b %H:%M} UTC)")


def _recent_runs() -> list[dict] | None:
    import json as _json
    import urllib.request
    repo, token = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not repo or not token:
        return None
    out = []
    try:
        for wf in HEAVY_WORKFLOWS:
            req = urllib.request.Request(f"https://api.github.com/repos/{repo}/actions/workflows/{wf}/runs?per_page=15",
                                         headers={"Authorization": f"Bearer {token}",
                                                  "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                out += _json.load(resp).get("workflow_runs", [])
    except Exception as e:  # noqa: BLE001
        log.warning("window check: GitHub runs not readable (%s) - not blocking", e)
        return None
    return out
