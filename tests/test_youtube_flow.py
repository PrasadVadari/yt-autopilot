"""Exercises publisher + analytics code paths with a fake YouTube service (no network)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ytauto.config import load_config  # noqa: E402
from ytauto.db import DB  # noqa: E402
from ytauto.llm import write_json  # noqa: E402


class _Req:
    def __init__(self, result, log, name):
        self.result, self.log, self.name, self.calls = result, log, name, 0

    def execute(self):
        self.log.append(self.name)
        return self.result

    def next_chunk(self):
        self.calls += 1
        self.log.append(self.name)
        return None, self.result


class FakeYT:
    def __init__(self):
        self.log, self.bodies, self.n = [], [], 0

    def videos(self):
        outer = self

        class V:
            def insert(self, part, body, media_body):
                outer.n += 1
                outer.bodies.append(body)
                return _Req({"id": f"yt{outer.n}"}, outer.log, "videos.insert")
        return V()

    def thumbnails(self):
        outer = self

        class T:
            def set(self, videoId, media_body):
                return _Req({}, outer.log, "thumbnails.set")
        return T()

    def captions(self):
        outer = self

        class C:
            def insert(self, part, body, media_body):
                return _Req({}, outer.log, "captions.insert")
        return C()

    def channels(self):
        outer = self

        class Ch:
            def list(self, **kw):
                return _Req({"items": [{"statistics": {"subscriberCount": "120", "viewCount": "5000",
                                                       "videoCount": "3"}, "snippet": {}}]}, outer.log, "channels.list")
        return Ch()


class FakeYA:
    def reports(self):
        class R:
            def query(self, **kw):
                if kw["dimensions"] == "day":
                    return _Req({"columnHeaders": [{"name": n} for n in ("day", "views", "estimatedMinutesWatched",
                                 "subscribersGained", "subscribersLost")], "rows": [["2026-11-28", 300, 900.0, 4, 1]]}, [], "q")
                return _Req({"columnHeaders": [{"name": n} for n in ("video", "views", "estimatedMinutesWatched",
                             "averageViewDuration", "averageViewPercentage", "subscribersGained", "likes", "comments")],
                             "rows": [["yt1", 1000, 3000.0, 180, 35.5, 9, 40, 5]]}, [], "q")
        return R()


def test_publish_and_analytics(tmp_path, monkeypatch):
    from ytauto import youtube_client as ytc
    from ytauto.agents import analytics, publisher
    cfg = load_config()
    cfg.root = tmp_path
    (tmp_path / "data").mkdir()
    wd = tmp_path / "work" / "video_0001"
    (wd / "short_1").mkdir(parents=True)
    for f in ("final.mp4", "thumbnail.jpg", "captions_hi.srt", "short_1/short.mp4"):
        (wd / f).write_bytes(b"0" * 1000)
    write_json(wd / "seo.json", {"title": "T", "description": "D", "tags": ["a"], "thumbnail": "thumbnail.jpg"})
    db = DB(tmp_path / "data" / "ytauto.db")
    vid = db.create_video(status="approved", workdir="work/video_0001", topic="x")
    db.create_video(kind="short", parent_id=vid, status="approved", workdir="work/video_0001",
                    meta={"file": "short_1/short.mp4", "hook_text": "HOOK", "title": "Short title"})
    fake = FakeYT()
    monkeypatch.setattr(ytc, "youtube", lambda c: fake)
    monkeypatch.setattr(ytc, "analytics", lambda c: FakeYA())
    publisher.publish_approved(cfg, db)
    v = db.get_video(vid)
    assert v["status"] == "scheduled" and v["youtube_id"] == "yt1"
    sh = db.list_videos(kind="short")[0]
    assert sh["status"] == "scheduled" and sh["youtube_id"] == "yt2" and "#Shorts" in sh["title"]
    assert fake.bodies[0]["status"]["containsSyntheticMedia"] is False
    assert fake.bodies[0]["status"]["privacyStatus"] == "private" and fake.bodies[0]["status"]["publishAt"].endswith("Z")
    assert "youtu.be/yt1" in fake.bodies[1]["snippet"]["description"]
    assert "thumbnails.set" in fake.log and "captions.insert" in fake.log
    analytics.refresh(cfg, db)
    s = analytics.summary(cfg, db)
    assert s["subscribers"] == 120 and s["watch_hours_long_365d"] == 50.0 and s["views_28d"] == 300


def test_orphan_short_is_uploaded_later(tmp_path, monkeypatch):
    """Dashboard closed after the long video uploaded: the Short must still be uploaded on the next run."""
    from ytauto import youtube_client as ytc
    from ytauto.agents import publisher
    cfg = load_config()
    cfg.root = tmp_path
    (tmp_path / "data").mkdir()
    wd = tmp_path / "work" / "video_0007"
    (wd / "short_1").mkdir(parents=True)
    (wd / "short_1" / "short.mp4").write_bytes(b"0" * 1000)
    write_json(wd / "seo.json", {"title": "T", "description": "D", "tags": ["a"], "thumbnail": "thumbnail.jpg"})
    db = DB(tmp_path / "data" / "ytauto.db")
    vid = db.create_video(status="scheduled", workdir="work/video_0007", youtube_id="ytLONG",
                          publish_at="2026-12-05T13:00:00+00:00")
    sid = db.create_video(kind="short", parent_id=vid, status="approved", workdir="work/video_0007",
                          meta={"file": "short_1/short.mp4", "hook_text": "HOOK", "title": "S"})
    fake = FakeYT()
    monkeypatch.setattr(ytc, "youtube", lambda c: fake)
    publisher.publish_approved(cfg, db)
    sh = db.get_video(sid)
    assert sh["status"] == "scheduled" and sh["publish_at"].startswith("2026-12-05T13:00")  # same moment as its long video
    assert "youtu.be/ytLONG" in fake.bodies[0]["snippet"]["description"]
