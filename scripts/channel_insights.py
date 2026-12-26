"""Read-only YouTube Analytics for every channel token: where views come from and how long people watch (last 28 days).
Analytics data lags 1-3 days. No secret is printed."""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import os
from datetime import date, timedelta

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from ytauto.config import cloud_secrets

secrets = cloud_secrets()
end = date.today().isoformat()
start = (date.today() - timedelta(days=28)).isoformat()
for name in sorted(k for k in secrets if k.startswith("YOUTUBE_TOKEN_JSON")):
    print("=" * 20, name.replace("YOUTUBE_TOKEN_JSON_", ""))
    try:
        creds = Credentials.from_authorized_user_info(json.loads(secrets[name]))
        if not creds.valid:
            creds.refresh(Request())
        ya = build("youtubeAnalytics", "v2", credentials=creds, cache_discovery=False)
        yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
        ch = yt.channels().list(part="statistics,snippet", mine=True).execute()["items"][0]
        print("channel:", ch["snippet"]["title"], "| subs:", ch["statistics"].get("subscriberCount"),
              "| total views:", ch["statistics"].get("viewCount"), "| videos:", ch["statistics"].get("videoCount"))
        r = ya.reports().query(ids="channel==MINE", startDate=start, endDate=end, metrics="views",
                               dimensions="insightTrafficSourceType", sort="-views").execute()
        print("traffic sources:", [(row[0], row[1]) for row in r.get("rows", [])])
        r = ya.reports().query(ids="channel==MINE", startDate=start, endDate=end,
                               metrics="views,averageViewDuration,averageViewPercentage,subscribersGained",
                               dimensions="video", sort="-views", maxResults=15).execute()
        ids = [row[0] for row in r.get("rows", [])]
        titles = {}
        if ids:
            for v in yt.videos().list(part="snippet,status", id=",".join(ids)).execute().get("items", []):
                titles[v["id"]] = f'{v["id"]} [{v["status"]["privacyStatus"]}] ' + v["snippet"]["title"][:55]
        for row in r.get("rows", []):
            print(f"  {titles.get(row[0], row[0])} | views={row[1]} avg_watch={row[2]}s avg%={row[3]:.0f} subs+={row[4]}")
    except Exception as e:
        print("error:", str(e)[:300])
