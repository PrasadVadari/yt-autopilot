"""Read-only YouTube research with the channel's own login (no uploads, no Claude).

  names  : for each candidate, is the @handle taken? (channels.list forHandle, 1 unit each)
           with --search also lists channels whose NAME is similar (search.list, 100 units each)
  niche  : top videos of the last 12 months for each query (search.list 100 units + videos/channels 1 unit),
           with views, length, channel size and an outlier score; thumbnails saved into a contact sheet.
Output goes to research/ (uploaded as a workflow artifact)."""
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

OUT = Path("research")
OUT.mkdir(exist_ok=True)


def yt():
    from ytauto.config import cloud_secrets
    secrets = cloud_secrets()
    creds = Credentials.from_authorized_user_info(json.loads(secrets["YOUTUBE_TOKEN_JSON"]))
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


STOP = {"the", "a", "an", "of", "and", "tv", "yt", "official", "channel"}


def _words(s):
    w = re.findall(r"[a-z0-9]+", s.lower())
    out = set()
    for x in w:
        if x in STOP:
            continue
        out.add(x)
        if x.endswith("tag") and len(x) > 5:      # "pricetag" also means "price tag"
            out |= {x[:-3], "tag"}
    return out


def looks_alike(a, b):
    """13 Dec: "Price Unpacked" was missed for "Pricetag Unpacked" - also count shared main words and near spellings."""
    import difflib
    wa, wb = _words(a), _words(b)
    if wa and len(wa & wb) >= min(2, len(wa)):
        return True
    return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio() >= 0.75


def names(api, cands, search):
    rows = []
    for name in cands:
        handle = re.sub(r"[^A-Za-z0-9._-]", "", name)
        r = api.channels().list(part="snippet,statistics", forHandle=handle).execute().get("items", [])
        taken = (f"TAKEN by '{r[0]['snippet']['title']}' ({r[0]['statistics'].get('subscriberCount')} subs)"
                 if r else "free")
        similar = []
        if search:
            res = api.search().list(part="snippet", q=name, type="channel", maxResults=10).execute()
            for it in res.get("items", []):
                t = it["snippet"]["title"]
                if norm(name) in norm(t) or norm(t) in norm(name) or looks_alike(name, t):
                    similar.append(t)
        rows.append({"name": name, "handle": "@" + handle, "handle_status": taken, "similar_names": similar})
        print(f"{name:32} @{handle:28} {taken}" + (f" | similar: {similar}" if search else ""))
    (OUT / "names.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))


def iso_dur(d):
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", d or "")
    h, mi, s = (int(x or 0) for x in m.groups()) if m else (0, 0, 0)
    return h * 3600 + mi * 60 + s


def niche(api, queries, lang, region, per_query):
    since = (datetime.now(timezone.utc) - timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%SZ")
    allrows = []
    for q in queries:
        res = api.search().list(part="snippet", q=q, type="video", order="viewCount", publishedAfter=since,
                                relevanceLanguage=lang, regionCode=region, maxResults=per_query,
                                videoDuration="medium" if "#shorts" not in q else "short").execute()
        ids = [i["id"]["videoId"] for i in res.get("items", [])]
        if not ids:
            continue
        vids = api.videos().list(part="snippet,statistics,contentDetails", id=",".join(ids)).execute()["items"]
        chans = {c["id"]: c for c in api.channels().list(
            part="snippet,statistics", id=",".join({v["snippet"]["channelId"] for v in vids})).execute()["items"]}
        for v in vids:
            c = chans.get(v["snippet"]["channelId"], {})
            subs = int(c.get("statistics", {}).get("subscriberCount") or 0)
            views = int(v["statistics"].get("viewCount") or 0)
            allrows.append({
                "query": q, "id": v["id"], "title": v["snippet"]["title"], "channel": v["snippet"]["channelTitle"],
                "channel_subs": subs, "channel_videos": int(c.get("statistics", {}).get("videoCount") or 0),
                "channel_created": c.get("snippet", {}).get("publishedAt", "")[:10],
                "published": v["snippet"]["publishedAt"][:10], "views": views,
                "likes": int(v["statistics"].get("likeCount") or 0),
                "comments": int(v["statistics"].get("commentCount") or 0),
                "minutes": round(iso_dur(v["contentDetails"].get("duration")) / 60, 1),
                "outlier": round(views / max(subs, 1000), 2),
                "thumb": (v["snippet"]["thumbnails"].get("high") or v["snippet"]["thumbnails"]["default"])["url"],
                "description": v["snippet"].get("description", "")[:400],
                "tags": v["snippet"].get("tags", [])[:15]})
        print(f"query '{q}': {len(vids)} videos")
    (OUT / "niche.json").write_text(json.dumps(allrows, indent=1, ensure_ascii=False))
    contact_sheet(allrows)


def contact_sheet(rows):
    """Top thumbnails (by views) in one image, so the styles can be compared at a glance."""
    import urllib.request
    from io import BytesIO

    from PIL import Image, ImageDraw
    top = sorted(rows, key=lambda r: -r["views"])
    seen, pick = set(), []
    for r in top:
        if r["id"] not in seen:
            seen.add(r["id"])
            pick.append(r)
    for n, chunk in enumerate([pick[i:i + 24] for i in range(0, min(len(pick), 72), 24)]):
        sheet = Image.new("RGB", (4 * 480, 6 * 300), "white")
        d = ImageDraw.Draw(sheet)
        for k, r in enumerate(chunk):
            try:
                img = Image.open(BytesIO(urllib.request.urlopen(r["thumb"], timeout=20).read())).convert("RGB")
                img = img.resize((480, 270))
            except Exception:
                continue
            x, y = (k % 4) * 480, (k // 4) * 300
            sheet.paste(img, (x, y))
            d.text((x + 4, y + 273), f"{r['views']:,} views · {r['minutes']}m · {r['channel'][:28]}", fill="black")
        sheet.save(OUT / f"thumbs_{n + 1}.jpg", quality=85)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["names", "niche"])
    ap.add_argument("--items", required=True, help="names or queries, separated by ;")
    ap.add_argument("--search", action="store_true")
    ap.add_argument("--lang", default="en")
    ap.add_argument("--region", default="US")
    ap.add_argument("--per-query", type=int, default=25)
    a = ap.parse_args()
    items = [x.strip() for x in a.items.split(";") if x.strip()]
    api = yt()
    if a.mode == "names":
        names(api, items, a.search)
    else:
        niche(api, items, a.lang, a.region, a.per_query)
