"""Free, licence-checked still images for "image" beats.

Sources (no paid API, no key needed for Openverse):
- Openverse (aggregates Wikimedia Commons, Flickr CC, museums). We only accept CC0, Public Domain Mark and
  CC BY (attribution goes into the video description). Share-alike and non-commercial licences are refused.
- Pixabay / Pexels photos when their API keys exist (free keys, commercial use allowed).
Every accepted image is recorded with source, author, licence and URL so the description can credit it.
"""
from __future__ import annotations

import hashlib
import os
import re
import time
from io import BytesIO
from urllib.parse import unquote
from pathlib import Path

import requests
from PIL import Image

from .log import get_logger

log = get_logger("images")

# Wikimedia asks bots for a descriptive User-Agent with a contact, and for thumbnails instead of originals.
UA = {"User-Agent": "ytauto/1.0 (https://github.com/PrasadVadari/yt-autopilot; educational explainer videos) python-requests"}
STOP = {"a", "an", "and", "the", "of", "in", "on", "with", "for", "to", "at", "by", "or", "photo", "image",
        "picture", "close", "up", "view", "indian", "india"}


def _wikimedia_thumb(url: str, width: int = 1920) -> str:
    """upload.wikimedia.org/wikipedia/commons/a/ab/File.jpg -> .../commons/thumb/a/ab/File.jpg/1920px-File.jpg"""
    m = re.match(r"(https://upload\.wikimedia\.org/wikipedia/commons)/(\w)/(\w\w)/([^/]+)$", url)
    if not m or "/thumb/" in url:
        return url
    base, a, ab, name = m.groups()
    return f"{base}/thumb/{a}/{ab}/{name}/{width}px-{name}"


def relevant(query: str, text: str) -> bool:
    """Cheap relevance guard: at least one meaningful query word (or its stem) appears in the title/tags."""
    words = [w for w in re.findall(r"[a-z]+", query.lower()) if w not in STOP and len(w) > 2]
    low = text.lower()
    return any(w in low or (len(w) > 5 and w[:5] in low) for w in words)
OK_LICENSES = {"cc0": "CC0", "pdm": "Public Domain", "by": "CC BY"}
RISKY = re.compile(r"\b(logo|trademark|brand|poster|screenshot|meme|selfie|portrait|celebrity|actor|actress|"
                   r"politician|minister|album cover|movie|film still|wallpaper|watermark)\b", re.I)


class ImageFinder:
    def __init__(self, cfg, min_width: int = 1280):
        self.cfg = cfg
        self.min_width = min_width
        self.cache = cfg.work_dir / "image_cache"
        self.cache.mkdir(parents=True, exist_ok=True)
        self.used: set[str] = set()
        self.pixabay = os.environ.get(cfg.get("stock.pixabay_api_key_env", "PIXABAY_API_KEY"), "")
        self.pexels = os.environ.get(cfg.get("stock.pexels_api_key_env", "PEXELS_API_KEY"), "")

    # ------------------------------------------------------------ download + checks
    def _fetch(self, url: str, key: str) -> Path | None:
        out = self.cache / f"{key}.jpg"
        if out.exists() and out.stat().st_size > 20_000:
            return out
        try:
            for u in dict.fromkeys([_wikimedia_thumb(url), url]):  # thumbnail first, original if that fails
                for attempt in range(3):
                    r = requests.get(u, headers=UA, timeout=60)
                    if r.status_code != 429:
                        break
                    time.sleep(4 * (attempt + 1))  # polite back-off
                if r.ok:
                    break
            r.raise_for_status()
            img = Image.open(BytesIO(r.content))
            img = img.convert("RGB")
        except Exception as e:
            log.info("image download failed %s: %s", url[:80], e)
            return None
        w, h = img.size
        if w < self.min_width or w / max(h, 1) < 1.0:  # need landscape-ish, big enough for 1080p
            return None
        if w > 3000:
            img = img.resize((3000, int(h * 3000 / w)), Image.LANCZOS)
        img.save(out, quality=92)
        return out

    def _openverse(self, query: str) -> tuple[Path, dict] | None:
        r = requests.get("https://api.openverse.org/v1/images/", headers=UA, timeout=30, params={
            "q": query, "license": ",".join(OK_LICENSES), "page_size": 20, "mature": "false",
            "aspect_ratio": "wide", "size": "large"})
        r.raise_for_status()
        for hit in r.json().get("results", []):
            lic = str(hit.get("license", "")).lower()
            if lic not in OK_LICENSES:
                continue
            text = " ".join(str(hit.get(k, "")) for k in ("title", "description"))
            text += " " + " ".join(str(t.get("name", "")) for t in hit.get("tags") or [])
            if RISKY.search(text) or not relevant(query, text):
                continue
            key = "ov_" + hashlib.md5(str(hit.get("id")).encode()).hexdigest()[:12]
            if key in self.used or not hit.get("url"):
                continue
            path = self._fetch(hit["url"], key)
            time.sleep(1.0)  # at most ~1 download per second
            if not path:
                continue
            self.used.add(key)
            return path, {"source": hit.get("source") or "Openverse", "author": hit.get("creator") or "unknown",
                          "license": OK_LICENSES[lic], "url": hit.get("foreign_landing_url") or hit.get("url"),
                          "title": hit.get("title")}
        return None

    def _pixabay(self, query: str) -> tuple[Path, dict] | None:
        if not self.pixabay:
            return None
        r = requests.get("https://pixabay.com/api/", timeout=30, params={
            "key": self.pixabay, "q": query, "image_type": "photo", "orientation": "horizontal",
            "safesearch": "true", "min_width": self.min_width, "per_page": 20})
        r.raise_for_status()
        for hit in r.json().get("hits", []):
            if RISKY.search(str(hit.get("tags", ""))):
                continue
            key = f"pxb_{hit['id']}"
            if key in self.used:
                continue
            path = self._fetch(hit.get("largeImageURL") or hit.get("webformatURL"), key)
            if path:
                self.used.add(key)
                return path, {"source": "Pixabay", "author": hit.get("user"), "license": "Pixabay Content License",
                              "url": hit.get("pageURL")}
        return None

    def _pexels(self, query: str) -> tuple[Path, dict] | None:
        if not self.pexels:
            return None
        r = requests.get("https://api.pexels.com/v1/search", headers={"Authorization": self.pexels}, timeout=30,
                         params={"query": query, "orientation": "landscape", "per_page": 20})
        r.raise_for_status()
        for hit in r.json().get("photos", []):
            key = f"pxl_{hit['id']}"
            if key in self.used:
                continue
            path = self._fetch((hit.get("src") or {}).get("large2x") or (hit.get("src") or {}).get("original"), key)
            if path:
                self.used.add(key)
                return path, {"source": "Pexels", "author": hit.get("photographer"), "license": "Pexels License",
                              "url": hit.get("url")}
        return None

    def find(self, query: str, alt_queries: list[str] | None = None) -> tuple[Path, dict] | None:
        for q in [query, *(alt_queries or [])]:
            q = (q or "").strip()
            if not q:
                continue
            for fn in (self._pixabay, self._pexels, self._openverse):
                try:
                    res = fn(q)
                    if res:
                        log.info("image for %r from %s (%s)", q, res[1]["source"], res[1]["license"])
                        return res
                except Exception as e:
                    log.warning("image search %s failed for %r: %s", fn.__name__, q, e)
        return None
