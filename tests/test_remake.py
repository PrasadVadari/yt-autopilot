import json

import run as runmod
from ytauto import cloud
from ytauto.config import load_config


def test_remake_builds_first_then_deletes_old(tmp_path, monkeypatch):
    cfg = load_config(channel="dhande")
    monkeypatch.setattr(type(cfg), "data_dir", property(lambda self: tmp_path), raising=False)
    from ytauto.db import DB
    db = DB(tmp_path / "ytauto.db")
    wd = tmp_path / "work" / "video_0001"
    wd.mkdir(parents=True)
    vid = db.create_video(kind="long", status="awaiting_review", workdir=str(wd), youtube_id="OLD1")
    db.merge_meta(vid, issue=26)
    db.create_video(kind="short", parent_id=vid, status="awaiting_review", youtube_id="OLD2")
    (wd / "seo.json").write_text(json.dumps({"title": "T", "description": "d", "tags": []}))
    (wd / "script.json").write_text(json.dumps({"scenes": []}))
    (wd / "voice.json").write_text("{}")
    calls = []

    class P:
        def __init__(self, c):
            self.db = db

        def advance(self, v):
            calls.append(("advance", (wd / "voice.json").exists(), (wd / "thumbnail.jpg").exists()))
            db.update_video(v, status="awaiting_review")
            return True

    monkeypatch.setattr(runmod, "_write_cloud_secrets", lambda c: None)
    monkeypatch.setattr("ytauto.pipeline.Pipeline", P)
    monkeypatch.setattr(cfg, "path", lambda p: wd, raising=False)
    monkeypatch.setattr("ytauto.youtube_client.youtube", lambda c: object())
    monkeypatch.setattr("ytauto.agents.publisher.delete_video", lambda yt, yid: calls.append(("delete", yid)))
    monkeypatch.setattr(cloud, "gh", lambda m, path, **k: calls.append(("gh", m, path)))
    monkeypatch.setattr(cloud, "upload_for_review", lambda c, d, v: calls.append(("upload", v)) or 99)
    monkeypatch.setenv("VIDEO_ID", str(vid))
    assert runmod.cmd_cloud_remake(cfg) == 0
    assert calls[0] == ("advance", False, True)  # old step files gone, new thumbnail ready before the steps
    assert ("delete", "OLD1") in calls and ("delete", "OLD2") in calls
    assert calls.index(("delete", "OLD1")) > 0 and calls[-1] == ("upload", vid)
    assert ("gh", "PATCH", "/issues/26") in calls
    assert "remake" not in db.get_video(vid)["meta"] and "issue" not in db.get_video(vid)["meta"]
