"""Live view/like/comment counts for given video ids (YouTube Data API, near real time). Read-only, no secret printed."""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import os
import sys

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from ytauto.config import cloud_secrets

secrets = cloud_secrets()
name = sorted(k for k in secrets if k.startswith("YOUTUBE_TOKEN_JSON"))[0]
creds = Credentials.from_authorized_user_info(json.loads(secrets[name]))
if not creds.valid:
    creds.refresh(Request())
yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
ids = ",".join(sys.argv[1:])
for v in yt.videos().list(part="snippet,statistics,status", id=ids).execute().get("items", []):
    s = v["statistics"]
    st = v['status']
    print(f"{v['id']} | kids={st.get('madeForKids')}/{st.get('selfDeclaredMadeForKids')} synthetic={st.get('containsSyntheticMedia')} upload={st.get('uploadStatus')} | lang={v['snippet'].get('defaultAudioLanguage')} cat={v['snippet'].get('categoryId')}")
    print(f"{v['id']} | {v['snippet']['title'][:60]} | privacy={v['status']['privacyStatus']} | "
          f"views={s.get('viewCount')} likes={s.get('likeCount')} comments={s.get('commentCount')} | "
          f"published={v['snippet'].get('publishedAt')}")
