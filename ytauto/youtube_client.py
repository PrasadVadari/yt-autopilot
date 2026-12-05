"""Google OAuth + YouTube Data / Analytics API clients (free; your own Google Cloud project)."""
from __future__ import annotations

from pathlib import Path

from .log import get_logger

log = get_logger("youtube")

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",      # thumbnails, captions, comments
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
    "https://www.googleapis.com/auth/yt-analytics-monetary.readonly",  # revenue after YPP
]


class NotAuthorized(RuntimeError):
    pass


def _paths(cfg) -> tuple[Path, Path]:
    """Each channel has its own token; all channels share one Google OAuth client (secrets/client_secret.json)."""
    secret = cfg.secrets_dir / "client_secret.json"
    if not secret.exists():
        secret = cfg.root / "secrets" / "client_secret.json"
    return secret, cfg.secrets_dir / "token.json"


def authorize_interactive(cfg) -> None:
    """One-time browser login. Run: python run.py auth"""
    from google_auth_oauthlib.flow import InstalledAppFlow

    secret, token = _paths(cfg)
    if not secret.exists():
        raise NotAuthorized(f"Missing {secret}. Download the OAuth client JSON from Google Cloud (see guide).")
    flow = InstalledAppFlow.from_client_secrets_file(str(secret), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")
    token.write_text(creds.to_json(), encoding="utf-8")
    log.info("YouTube authorization saved to %s", token)


def credentials(cfg):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    _, token = _paths(cfg)
    if not token.exists():
        raise NotAuthorized("YouTube not connected yet. Run: python run.py auth")
    creds = Credentials.from_authorized_user_file(str(token), SCOPES)
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as e:
                raise NotAuthorized(f"YouTube login expired ({e}). Run again: python run.py auth") from e
            token.write_text(creds.to_json(), encoding="utf-8")
        else:
            raise NotAuthorized("YouTube login invalid. Run: python run.py auth")
    return creds


def is_authorized(cfg) -> bool:
    try:
        credentials(cfg)
        return True
    except Exception:
        return False


def youtube(cfg):
    from googleapiclient.discovery import build
    return build("youtube", "v3", credentials=credentials(cfg), cache_discovery=False)


def analytics(cfg):
    from googleapiclient.discovery import build
    return build("youtubeAnalytics", "v2", credentials=credentials(cfg), cache_discovery=False)


def is_quota_error(e: Exception) -> bool:
    s = str(e)
    return "quotaExceeded" in s or "uploadLimitExceeded" in s or "rateLimitExceeded" in s


def channel_scheduled_times(yt, max_pages: int = 3) -> dict[str, str]:
    """youtube_id -> publishAt (UTC iso, '+00:00') for this channel's private videos that have a schedule.
    Lets the cloud avoid slots already used by videos it does not know about (e.g. ones scheduled from the laptop)."""
    from datetime import datetime, timezone
    ch = yt.channels().list(part="contentDetails", mine=True).execute()
    items = ch.get("items") or []
    if not items:
        return {}
    uploads = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    ids: list[str] = []
    token = None
    for _ in range(max_pages):
        r = yt.playlistItems().list(part="contentDetails", playlistId=uploads, maxResults=50, pageToken=token).execute()
        ids += [i["contentDetails"]["videoId"] for i in r.get("items", [])]
        token = r.get("nextPageToken")
        if not token:
            break
    out: dict[str, str] = {}
    for k in range(0, len(ids), 50):
        r = yt.videos().list(part="status", id=",".join(ids[k:k + 50])).execute()
        for v in r.get("items", []):
            pa = (v.get("status") or {}).get("publishAt")
            if pa:
                dt = datetime.fromisoformat(pa.replace("Z", "+00:00")).astimezone(timezone.utc).replace(microsecond=0)
                out[v["id"]] = dt.isoformat()
    return out
