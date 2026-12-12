"""Photo thumbnails, the style that wins in our niches (YouTube data, 9 Dec 2026):
a real photo of the story's scene (Pixabay or Pexels: free for commercial use, may be modified, no attribution needed),
graded dark and contrasty, a real person cut out on the right with a strong but positive expression, and
2-4 heavy words with a red banner and a yellow number sticker.

Licence rules we follow: people are never shown in a bad or offensive light (only surprised / thinking /
happy / curious faces, never as a "victim", "scammer" or similar), and nothing suggests a person or brand
endorses us. Every photo is used once per channel, so no two thumbnails look the same.
"""
from __future__ import annotations

import os
import random
import re
from io import BytesIO
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from .log import get_logger

log = get_logger("thumb_photo")

W, H = 1280, 720
MODEL_URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net_human_seg.onnx"
# positive or neutral expressions only (Pexels: no identifiable person in a bad light)
FACES = {
    "surprised": "surprised person face isolated",
    "shocked": "shocked surprised person isolated",
    "thinking": "thoughtful person thinking isolated",
    "curious": "curious person looking isolated",
    "happy": "happy excited person isolated",
}
RISKY = ("logo", "brand", "trademark", "poster", "screen", "celebrity", "child", "kid", "baby", "girl", "boy",
         "nude", "bikini", "weapon", "gun", "blood", "protest", "police", "hospital", "funeral")


def _key() -> str:
    """Which photo source we use: Pixabay / Pexels when a key exists, else Openverse (no key needed)."""
    return os.environ.get("PIXABAY_API_KEY", "") or os.environ.get("PEXELS_API_KEY", "") or "openverse"


def _stock() -> bool:
    """Stock sites (Pixabay, Pexels) licence people photos for this use; Openverse photos of people are not used."""
    return bool(os.environ.get("PIXABAY_API_KEY", "") or os.environ.get("PEXELS_API_KEY", ""))


OV_LICENSES = {"cc0": "CC0", "pdm": "Public Domain", "by": "CC BY 4.0"}
PEOPLE = ("person", "people", "man", "woman", "men", "women", "portrait", "face", "selfie", "crowd", "girl", "boy")


def _openverse(query: str, orientation: str, per_page: int) -> list[dict]:
    from .images import UA
    r = requests.get("https://api.openverse.org/v1/images/", headers=UA, timeout=30, params={
        "q": query, "license": ",".join(OV_LICENSES), "page_size": min(per_page, 20), "mature": "false",
        "aspect_ratio": "wide" if orientation == "landscape" else "tall", "size": "large"})
    r.raise_for_status()
    out = []
    for h in r.json().get("results", []):
        tags = " ".join(str(t.get("name", "")) for t in h.get("tags") or [])
        text = f"{h.get('title', '')} {tags}".lower()
        if any(w in text.split() for w in PEOPLE):  # no identifiable people from Openverse
            continue
        lic = str(h.get("license", "")).lower()
        out.append({"id": f"ov{h['id']}", "alt": text, "big": h.get("url"), "large": h.get("url"),
                    "author": h.get("creator"), "url": h.get("foreign_landing_url") or h.get("url"),
                    "license": OV_LICENSES.get(lic, lic), "title": h.get("title")})
    return out


def _search(query: str, orientation: str, per_page: int = 30) -> list[dict]:
    """Normalised hits: {id, alt, big, large, author, url}. Pixabay first, Pexels if Pixabay has no key."""
    if not _stock():
        return _openverse(query, orientation, per_page)
    pxb = os.environ.get("PIXABAY_API_KEY", "")
    if pxb:
        r = requests.get("https://pixabay.com/api/", timeout=30, params={
            "key": pxb, "q": query[:100], "image_type": "photo", "safesearch": "true", "per_page": per_page,
            "orientation": "horizontal" if orientation == "landscape" else "vertical", "min_width": 1000})
        r.raise_for_status()
        return [{"id": f"pxb{h['id']}", "alt": h.get("tags", ""), "big": h.get("largeImageURL"),
                 "large": h.get("largeImageURL") or h.get("webformatURL"), "author": h.get("user"),
                 "url": h.get("pageURL")} for h in r.json().get("hits", [])]
    r = requests.get("https://api.pexels.com/v1/search", headers={"Authorization": os.environ.get("PEXELS_API_KEY", "")},
                     timeout=30, params={"query": query, "orientation": orientation, "per_page": per_page, "size": "large"})
    r.raise_for_status()
    return [{"id": f"pxl{h['id']}", "alt": h.get("alt", ""), "big": h["src"].get("large2x") or h["src"].get("original"),
             "large": h["src"].get("large"), "author": h.get("photographer"), "url": h.get("url")}
            for h in r.json().get("photos", [])]


def _get(url: str) -> Image.Image:
    from .images import UA
    r = requests.get(url, timeout=60, headers=UA)
    r.raise_for_status()
    return Image.open(BytesIO(r.content)).convert("RGB")


STOP = {"the", "a", "an", "of", "and", "in", "on", "for", "with", "photo", "image", "picture", "stock", "isolated",
        "person", "people", "view", "front", "inside", "outside", "building", "food"}


def relevant(query: str, photo: dict) -> bool:
    """Openverse returns loose matches (a theatre for "Reserve Bank of India"): keep a photo only when its title or
    tags contain the query's main words (at least half of them, and at least one)."""
    words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if w not in STOP and len(w) > 2]
    if not words:
        return True
    text = " ".join([str(photo.get("alt", "")), str(photo.get("title", ""))]).lower()
    hits = sum(1 for w in words if w in text)
    return hits >= max(1, (len(words) + 1) // 2)


def _pick(photos: list[dict], used: set[str], rng: random.Random, query: str = "") -> dict | None:
    ok = [p for p in photos if str(p["id"]) not in used
          and not any(w in str(p.get("alt", "")).lower() for w in RISKY)
          and (not query or relevant(query, p))]
    if not ok:
        return None
    return rng.choice(ok[:8])  # one of the best matches, not always the first one


def _cover(img: Image.Image, w: int, h: int) -> Image.Image:
    s = max(w / img.width, h / img.height)
    img = img.resize((int(img.width * s) + 1, int(img.height * s) + 1), Image.LANCZOS)
    x, y = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((x, y, x + w, y + h))


def _model_path(cfg) -> Path:
    return Path(cfg.path("models/u2net_human_seg.onnx"))


def cut_person(img: Image.Image, model: Path) -> Image.Image | None:
    """Removes the background around a person (u2net_human_seg, MIT licence). Returns RGBA or None."""
    try:
        import numpy as np
        import onnxruntime as ort
    except Exception:
        return None
    if not model.exists():
        return None
    sess = ort.InferenceSession(str(model), providers=["CPUExecutionProvider"])
    x = np.asarray(img.convert("RGB").resize((320, 320), Image.LANCZOS)).astype("float32") / 255.0
    x = (x - np.array([0.485, 0.456, 0.406])) / np.array([0.229, 0.224, 0.225])
    x = x.transpose(2, 0, 1)[None].astype("float32")
    out = sess.run(None, {sess.get_inputs()[0].name: x})[0][0, 0]
    out = (out - out.min()) / max(float(out.max() - out.min()), 1e-6)
    mask = Image.fromarray((out * 255).astype("uint8")).resize(img.size, Image.LANCZOS)
    mask = mask.point(lambda v: 0 if v < 40 else (255 if v > 200 else int((v - 40) * 255 / 160)))
    if sum(1 for v in mask.resize((64, 64)).getdata() if v > 128) < 64 * 64 * 0.08:  # no person found
        return None
    rgba = img.convert("RGBA")
    rgba.putalpha(mask.filter(ImageFilter.GaussianBlur(1.2)))
    box = mask.point(lambda v: 255 if v > 60 else 0).getbbox()
    return rgba.crop(box) if box else None


def make_photo_thumbnail(cfg, wd, text: str, highlight: str, script: dict, photo_query: str,
                         face: str = "surprised", used: set[str] | None = None, seed: int = 0) -> tuple[Path, dict] | None:
    """Returns (thumbnail path, credits) or None when there is no Pexels key / no usable photo."""
    if not photo_query:
        return None
    from .agents.package import BOLD_STYLE, _draw_bold_words
    rng = random.Random(seed)
    used = used if used is not None else set()
    theme = str(cfg.get("look.theme", "paper"))
    top, bottom, banner, glow = BOLD_STYLE.get(theme, BOLD_STYLE["paper"])
    try:
        bg_hit = _pick(_search(photo_query, "landscape"), used, rng, photo_query)
        if not bg_hit:
            log.info("no background photo for %r", photo_query)
            return None
        bg = _cover(_get(bg_hit["big"]), W, H)
    except Exception as e:
        log.warning("pexels background failed for %r: %s", photo_query, e)
        return None

    # grade: punchy colours, darker left side for the words, channel tint, vignette
    bg = ImageEnhance.Contrast(bg).enhance(1.25)
    bg = ImageEnhance.Color(bg).enhance(1.3)
    bg = bg.filter(ImageFilter.UnsharpMask(radius=2, percent=80))
    # how bright is the area behind the words? bright photos get a stronger dark band, so words stay readable
    left = bg.crop((0, 0, int(W * 0.55), H)).convert("L").resize((64, 64))
    bright = sum(left.getdata()) / (64 * 64)
    reach = 0.62 if bright < 90 else (0.75 if bright < 140 else 0.9)
    peak = 235 if bright < 140 else 248
    shade = Image.new("L", (W, H), 0)
    sd = ImageDraw.Draw(shade)
    for x in range(W):
        sd.line([(x, 0), (x, H)], fill=int(peak * min(1.0, max(0.0, 1.15 - x / (W * reach))) ** 0.9))
    tint = Image.new("RGB", (W, H), bottom)
    bg = Image.composite(tint, bg, shade)
    vign = Image.new("L", (W, H), 0)
    ImageDraw.Draw(vign).ellipse([-260, -300, W + 260, H + 300], fill=255)
    bg = Image.composite(bg, Image.new("RGB", (W, H), (0, 0, 0)), vign.filter(ImageFilter.GaussianBlur(110)))

    credits = {"background": {"id": bg_hit["id"], "author": bg_hit.get("author"), "url": bg_hit.get("url"),
                              "license": bg_hit.get("license"), "title": bg_hit.get("title")}}
    used.add(str(bg_hit["id"]))

    # person on the right (optional)
    face = face if face in FACES else "surprised"
    if face and face != "none" and _stock():
        q = FACES[face]
        if str(cfg.get("channel.language", "hi")) != "en":
            q = "indian " + q
        try:
            hit = _pick(_search(q, "portrait", 40), used, rng)
            person = cut_person(_get(hit["large"]), _model_path(cfg)) if hit else None
        except Exception as e:
            log.warning("pexels person failed: %s", e)
            hit, person = None, None
        if person is not None:
            person = person.crop((0, 0, person.width, int(person.height * 0.72)))  # head and shoulders
            ph = 700
            person = person.resize((int(person.width * ph / person.height), ph), Image.LANCZOS)
            if person.width > 560:
                person = person.crop(((person.width - 560) // 2, 0, (person.width + 560) // 2, ph))
            a = person.split()[3]
            halo = a.filter(ImageFilter.MaxFilter(23)).filter(ImageFilter.GaussianBlur(2))
            px = W - person.width + 30
            py = H - ph + 40
            glow_img = Image.new("RGB", person.size, glow)
            shadow = a.filter(ImageFilter.GaussianBlur(18)).point(lambda v: int(v * 0.7))
            bg.paste(Image.new("RGB", person.size, (0, 0, 0)), (px + 12, py + 10), shadow)
            bg.paste(glow_img, (px, py), halo.filter(ImageFilter.GaussianBlur(10)))
            bg.paste(Image.new("RGB", person.size, (255, 255, 255)), (px, py), halo)
            bg.paste(person, (px, py), person)
            credits["person"] = {"id": hit["id"], "author": hit.get("author"), "url": hit.get("url")}
            used.add(str(hit["id"]))

    d = ImageDraw.Draw(bg)
    _draw_bold_words(cfg, bg, d, text, highlight, banner, maxw=640)
    out = Path(wd) / "thumbnail.jpg"
    bg.save(out, quality=90)
    return out, credits
