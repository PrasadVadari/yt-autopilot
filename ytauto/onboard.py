"""New channel from the phone: the "New channel" issue form -> channels/<id>.yaml (switched off).
`activate` / `deactivate` comments on that issue switch the channel on or off."""
from __future__ import annotations

import re
from pathlib import Path

import yaml

ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,39}$")
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
TIMEZONES = {"America/New_York", "America/Chicago", "America/Los_Angeles", "Europe/London", "Asia/Kolkata"}
RESERVED = {"dhande", "state", "template", "all"}

FIELDS = {  # issue form label -> key
    "Channel id": "id", "Channel name": "name", "Language": "language", "Niche": "niche", "Audience": "audience",
    "Seed keywords": "keywords", "Never cover": "banned",
    "Production night (India time, 22:00-02:00)": "night", "Day the long video goes public": "publish_day",
    "Public time (channel's time zone, HH:MM)": "publish_time", "Time zone of the audience": "timezone",
}

V3_QUALITY = {
    "en": {"min_scenes": 14, "max_scenes": 28, "min_words": 700, "max_words": 950},
    "hi": {"min_scenes": 14, "max_scenes": 28, "min_words": 600, "max_words": 900},
}
BANNED_PHRASES = {
    "en": ["buy now", "guaranteed returns", "you should invest", "financial advice:", "can't lose"],
    "hi": ["खरीद लीजिए", "ज़रूर खरीदें", "गारंटीड रिटर्न", "पक्का मुनाफ़ा", "buy now", "guaranteed returns"],
}
DEFAULT_VOICE = {"en": "am_michael", "hi": "hm_psi"}
# each new channel gets a look and an English voice no other channel uses yet (no shared template)
THEME_ORDER = ["blueprint", "ledger", "kraft", "paper"]
EN_VOICE_ORDER = ["am_michael", "af_heart", "bm_george", "af_bella", "am_fenrir"]


def unused(order: list[str], used: set[str]) -> str:
    return next((x for x in order if x not in used), order[-1])


def parse_form(body: str) -> dict:
    """GitHub issue forms arrive as '### Label' + value blocks."""
    out: dict[str, str] = {}
    for block in re.split(r"^### ", body or "", flags=re.M)[1:]:
        label, _, value = block.partition("\n")
        key = FIELDS.get(label.strip())
        if key:
            value = value.strip()
            out[key] = "" if value == "_No response_" else value
    return out


def _lines(text: str) -> list[str]:
    return [x.strip(" -•\t") for x in (text or "").splitlines() if x.strip(" -•\t")]


def validate(form: dict, existing: set[str]) -> list[str]:
    p = []
    cid = form.get("id", "").strip().lower()
    if not ID.match(cid):
        p.append("Channel id: only lowercase letters, digits and -, 2-40 characters (e.g. launch-ledger)")
    elif cid in RESERVED or cid in existing:
        p.append(f"Channel id `{cid}` is already used")
    for k in ("name", "niche", "audience"):
        if not form.get(k, "").strip():
            p.append(f"{k} is empty")
    if not 3 <= len(_lines(form.get("keywords", ""))) <= 12:
        p.append("Seed keywords: write 3-12 phrases, one per line")
    if form.get("night") not in DAYS or form.get("publish_day") not in DAYS:
        p.append("Production night and public day must be weekdays (Mon-Sun)")
    if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", form.get("publish_time", "").strip()):
        p.append("Public time must look like 12:00")
    if form.get("timezone") not in TIMEZONES:
        p.append("Time zone not in the list")
    return p


def secret_name(cid: str) -> str:
    return "YOUTUBE_TOKEN_JSON_" + cid.upper().replace("-", "_")


def channel_yaml(form: dict, used_themes: set | None = None, used_voices: set | None = None) -> dict:
    cid = form["id"].strip().lower()
    lang = "en" if form.get("language", "").startswith("en") else "hi"
    return {
        "active": False,
        "channel": {
            "name": form["name"].strip(), "language": lang, "niche": form["niche"].strip(),
            "audience": form["audience"].strip(), "seed_keywords": _lines(form["keywords"]), "past_topics": [],
            "banned_topics": _lines(form.get("banned", "")),
        },
        "auth": {"youtube_token_secret": secret_name(cid)},
        "production": {"style": "v3", "days": [form["night"]], "target_minutes": [5, 6]},
        "publishing": {"timezone": form["timezone"], "long_video_days": [form["publish_day"]],
                       "long_video_time": form["publish_time"].strip(), "shorts_time": "10:00",
                       "default_tags": []},
        "voice": {"engine": "kokoro", "voice": unused(EN_VOICE_ORDER, used_voices or set()) if lang == "en"
                  else DEFAULT_VOICE[lang]},
        "look": {"theme": unused(THEME_ORDER, used_themes or set())},
        "quality": {**V3_QUALITY[lang], "banned_phrases": BANNED_PHRASES[lang]},
        "limits": {"max_long_videos_per_week": 1},
    }


def write_channel(root: Path, data: dict, cid: str, issue: int | None = None) -> Path:
    path = root / "channels" / f"{cid}.yaml"
    head = (f"# Channel created from issue #{issue}. Switched off until `activate` is written on that issue.\n"
            if issue else "")
    path.write_text(head + yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


def set_active(root: Path, cid: str, active: bool) -> Path:
    path = root / "channels" / f"{cid}.yaml"
    text = path.read_text(encoding="utf-8")
    new, n = re.subn(r"^active:\s*\w+", f"active: {'true' if active else 'false'}", text, count=1, flags=re.M)
    if not n:
        new = f"active: {'true' if active else 'false'}\n" + text
    if active:
        from datetime import datetime, timedelta, timezone
        today = (datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)).date().isoformat()
        if re.search(r"^active_since:", new, flags=re.M):
            new = re.sub(r"^active_since:.*$", f"active_since: '{today}'", new, count=1, flags=re.M)
        else:
            new = re.sub(r"^(active:\s*\w+)", r"\1\nactive_since: '" + today + "'", new, count=1, flags=re.M)
    path.write_text(new, encoding="utf-8")
    return path


def next_steps(cid: str, name: str) -> str:
    return f"""✅ **Channel `{cid}` ({name}) ban gaya — abhi OFF hai.** File: `channels/{cid}.yaml`

**Aage ke 3 kaam (sirf ek baar):**
1. **YouTube login (laptop par):** `C:\\yt-autopilot\\yt-autopilot` folder me ye chalayein:
   `set YT_CHANNEL={cid}` aur phir `python run.py auth` → browser me **{name}** channel chunein.
   Isse `secrets\\{cid}\\token.json` banega.
2. **GitHub secret:** Settings → Secrets → Actions → *New repository secret*.
   Name: `{secret_name(cid)}` · Value: us `token.json` file ka pura text. (Token kabhi chat me na bhejein.)
3. **Pilot video:** Actions → *Pilot video* → channel = `{cid}`. Video Private me aayega, aap dekh lein.

Pilot pasand aaye to yahan **`activate`** likhein — tab se channel apni raat par apne aap video banayega.
Band karna ho to **`deactivate`**."""
