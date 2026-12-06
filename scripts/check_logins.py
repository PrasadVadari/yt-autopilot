"""Shows which YouTube channel each YOUTUBE_TOKEN_JSON* GitHub secret logs into (no secret is printed)."""
import json
import os

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

secrets = json.loads(os.environ.get("ALL_SECRETS") or "{}")
names = sorted(k for k in secrets if k.startswith("YOUTUBE_TOKEN_JSON"))
bad = 0
for name in names:
    try:
        creds = Credentials.from_authorized_user_info(json.loads(secrets[name]))
        if not creds.valid:
            creds.refresh(Request())
        yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
        items = yt.channels().list(part="snippet,statistics,status", mine=True).execute().get("items", [])
        for c in items:
            print(f"{name}: OK -> '{c['snippet']['title']}' ({c['id']}), subscribers "
                  f"{c['statistics'].get('subscriberCount')}, long uploads allowed: "
                  f"{c['status'].get('longUploadsStatus')}")
        if not items:
            print(f"{name}: logged in, but this Google login has no YouTube channel")
            bad += 1
    except Exception as e:
        print(f"{name}: FAILED ({type(e).__name__}: {str(e)[:150]})")
        bad += 1
raise SystemExit(1 if bad else 0)
