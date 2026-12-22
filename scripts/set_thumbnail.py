"""Replace the thumbnail of one uploaded video (no new upload, no Cloudflare). Env: YT_CHANNEL, YOUTUBE_ID, THUMB."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from googleapiclient.http import MediaFileUpload  # noqa: E402

from ytauto import youtube_client as ytc  # noqa: E402
from ytauto.config import load_config  # noqa: E402

import run  # noqa: E402

cfg = load_config(channel=os.environ["YT_CHANNEL"])
run._write_cloud_secrets(cfg)  # token secret -> secrets/token.json (same as every cloud run)
vid, thumb = os.environ["YOUTUBE_ID"].strip(), Path(os.environ["THUMB"])
if not thumb.exists() or thumb.stat().st_size > 2_000_000:
    raise SystemExit(f"thumbnail missing or over 2 MB: {thumb}")
yt = ytc.youtube(cfg)
yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(thumb), mimetype="image/jpeg")).execute()
print(f"thumbnail of {vid} replaced with {thumb}")
