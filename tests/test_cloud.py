"""Cloud review flow with fake YouTube + fake GitHub API (no network)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ytauto.config import load_config  # noqa: E402
from ytauto.db import DB  # noqa: E402
from ytauto.llm import write_json  # noqa: E402
from tests.test_youtube_flow import FakeYT, _Req  # noqa: E402


class FakeYT2(FakeYT):
    def __init__(self):
        super().__init__()
        self.updates, self.deleted = [], []

    def videos(self):
        base = super().videos()
        outer = self

        class V:
            def insert(self, part, body, media_body):
                return base.insert(part, body, media_body)

            def update(self, part, body):
                outer.updates.append(body)
                return _Req({}, outer.log, "videos.update")

            def delete(self, id):
                outer.deleted.append(id)
                return _Req({}, outer.log, "videos.delete")
        return V()


def _setup(tmp_path, monkeypatch):
    from ytauto import cloud, youtube_client as ytc
    cfg = load_config()
    cfg.root = tmp_path
    (tmp_path / "data").mkdir()
    wd = tmp_path / "work" / "video_0001"
    (wd / "short_1").mkdir(parents=True)
    for f in ("final.mp4", "thumbnail.jpg", "captions_hi.srt", "short_1/short.mp4"):
        (wd / f).write_bytes(b"0" * 100)
    write_json(wd / "seo.json", {"title": "Test Title", "description": "D", "tags": ["a"], "thumbnail": "thumbnail.jpg"})
    write_json(wd / "script.json", {"summary": "S", "sources": [{"title": "Src", "url": "https://x.y", "used_for": "n"}]})
    write_json(wd / "render.json", {"seconds": 600})
    db = DB(tmp_path / "data" / "ytauto.db")
    vid = db.create_video(status="awaiting_review", workdir="work/video_0001", topic="t", title="Test Title")
    db.create_video(kind="short", parent_id=vid, status="awaiting_review", workdir="work/video_0001",
                    meta={"file": "short_1/short.mp4", "hook_text": "HOOK", "title": "Short A"})
    fake = FakeYT2()
    monkeypatch.setattr(ytc, "youtube", lambda c: fake)
    calls = []

    def fake_gh(method, path, **kw):
        calls.append((method, path, kw.get("json")))
        if method == "POST" and path == "/issues":
            return {"number": 7}
        if method == "GET":
            return []
        return {}
    monkeypatch.setattr(cloud, "gh", fake_gh)
    monkeypatch.setenv("GITHUB_REPOSITORY", "PrasadVadari/yt-autopilot")
    return cfg, db, vid, fake, calls


def test_parse_decision():
    from ytauto.cloud import parse_decision
    assert parse_decision("Approve") == ("approve", "")
    assert parse_decision("reject: numbers galat hain") == ("reject", ": numbers galat hain")
    assert parse_decision("nice video") == (None, "")


def test_review_upload_and_approve(tmp_path, monkeypatch):
    from ytauto import cloud
    cfg, db, vid, fake, calls = _setup(tmp_path, monkeypatch)
    assert cloud.upload_for_review(cfg, db, vid) == 7
    assert all("publishAt" not in b["status"] for b in fake.bodies)          # private, not scheduled
    issue = [c for c in calls if c[1] == "/issues"][0][2]
    assert "studio.youtube.com/video/yt1" in issue["body"] and "approve" in issue["body"]
    assert cloud.upload_for_review(cfg, db, vid) == 7                         # idempotent
    assert len(fake.bodies) == 2
    assert cloud.apply_decision(cfg, db, 7, "approve") == "approve"
    assert db.get_video(vid)["status"] == "scheduled"
    assert len(fake.updates) == 2 and all(u["status"]["publishAt"].endswith("Z") for u in fake.updates)
    assert any(c[0] == "PATCH" and c[2] == {"state": "closed"} for c in calls)
    md = cloud.status_markdown(cfg, db)
    assert "Subscribers" in md and "Test Title" in md


def test_reject_deletes(tmp_path, monkeypatch):
    from ytauto import cloud
    cfg, db, vid, fake, calls = _setup(tmp_path, monkeypatch)
    cloud.upload_for_review(cfg, db, vid)
    assert cloud.apply_decision(cfg, db, 7, "reject wrong numbers") == "reject"
    assert fake.deleted == ["yt1", "yt2"] and db.get_video(vid)["status"] == "rejected"


def test_avoids_and_fixes_foreign_slot_clash(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from ytauto import cloud, youtube_client as ytc
    from ytauto.agents.publisher import next_long_slot
    cfg, db, vid, fake, calls = _setup(tmp_path, monkeypatch)
    cloud.upload_for_review(cfg, db, vid)
    first = next_long_slot(cfg, db).replace(microsecond=0)
    taken = {"laptopvid": first.isoformat()}
    monkeypatch.setattr(ytc, "channel_scheduled_times", lambda yt: dict(taken))
    # approve skips the slot already used by a video scheduled outside this database
    cloud.apply_decision(cfg, db, 7, "approve")
    assert db.get_video(vid)["publish_at"] != first.isoformat()
    # an older clash (scheduled before this fix) is moved by fix_slot_clashes
    clash = datetime.fromisoformat(db.get_video(vid)["publish_at"])
    taken["other"] = clash.isoformat()
    msgs = cloud.fix_slot_clashes(cfg, db, fake)
    new = db.get_video(vid)["publish_at"]
    assert msgs and new not in taken.values() and db.get_video(vid)["status"] == "scheduled"
    assert datetime.fromisoformat(new) > clash - timedelta(days=1) and datetime.fromisoformat(new).tzinfo == timezone.utc


def test_recent_long_video_guard(tmp_path, monkeypatch):
    from ytauto import cloud
    cfg, db, vid, fake, calls = _setup(tmp_path, monkeypatch)
    assert cloud.recent_long_video(db, hours=30)["id"] == vid
    db.update_video(vid, created_at="2020-01-01T00:00:00+00:00")
    assert cloud.recent_long_video(db, hours=30) is None


def test_pause_resume_and_weekly_cap(tmp_path, monkeypatch):
    from ytauto import cloud
    cfg, db, vid, fake, calls = _setup(tmp_path, monkeypatch)
    assert cloud.parse_control("pause all") == "pause" and cloud.parse_control("Resume all") == "resume"
    assert cloud.parse_control("please pause it later") is None
    cloud.apply_control(cfg, db, 1, "pause")
    assert cloud.is_paused(db)
    cloud.apply_control(cfg, db, 1, "resume")
    assert not cloud.is_paused(db)
    cloud.apply_control(cfg, db, 1, "pause all")  # every channel: label on the issue, not this channel's switch
    assert ("POST", "/issues/1/labels", {"labels": ["paused-all"]}) in calls
    assert cloud.control_scope("pause all") == "all" and cloud.control_scope("pause") == "channel"
    assert cloud.videos_this_week(db) == 1


def test_global_pause_fail_safe(monkeypatch, tmp_path):
    from ytauto import cloud
    cfg, db, vid, fake, calls = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(cloud, "gh", lambda m, p, **k: [{"number": 3}])
    assert cloud.is_paused(db, check_global=True)
    def broken(m, p, **k):
        raise RuntimeError("github down")
    monkeypatch.setattr(cloud, "gh", broken)
    assert cloud.is_paused(db, check_global=True)  # production: unknown = paused
    assert not cloud.is_paused(db, check_global=True, fail_safe=False)  # dashboard text only


def test_channel_labels(monkeypatch):
    from ytauto import cloud
    from ytauto.config import load_config
    assert cloud.issue_labels(load_config(channel="dhande"), "review") == ["review"]
    assert cloud.issue_labels(load_config(channel="launch-ledger"), "review") == ["review", "ch:launch-ledger"]
    assert cloud.channel_from_labels(["review", "ch:launch-ledger"]) == "launch-ledger"
    assert cloud.channel_from_labels(["ch:../x", "status"]) is None


def test_produce_blocker_matches_produce_rules(tmp_path, monkeypatch):
    from ytauto import cloud
    cfg, db, vid, fake, calls = _setup(tmp_path, monkeypatch)
    db.update_video(vid, status="scheduled")
    assert "guard 30 h" in cloud.produce_blocker(cfg, db)
    assert cloud.produce_blocker(cfg, db, force=True) is None
    db.update_video(vid, status="voiced")  # half-made, abandoned by cloud-produce: does not block
    assert cloud.produce_blocker(cfg, db) is None
    db.kv_set("paused", True)
    assert "paused" in cloud.produce_blocker(cfg, db, force=True)


def test_inspector_parts(tmp_path):
    import numpy as np, soundfile as sf
    from ytauto.agents import inspector
    sr = 24000
    voice = np.concatenate([0.2 * np.ones(sr), np.zeros(int(sr * 3)), 0.2 * np.ones(sr)]).astype(np.float32)
    sf.write(tmp_path / "n.wav", voice, sr)
    probs, info = inspector.check_narration(tmp_path / "n.wav")
    assert probs and info["longest_silence_s"] >= 2.9
    sf.write(tmp_path / "ok.wav", 0.2 * np.ones(sr * 3, dtype=np.float32), sr)
    assert inspector.check_narration(tmp_path / "ok.wav")[0] == []
    script = {"scenes": [{"narration": "x", "board": [{"type": "stack", "value": 108, "unit": "L"}]}]}
    assert inspector.check_title({"title": "₹108 L Ka Byaj"}, script) == []
    assert inspector.check_title({"title": "₹99 L Ka Byaj"}, script)


def test_auto_publish_when_review_off(tmp_path, monkeypatch):
    from ytauto import cloud
    from ytauto.llm import write_json
    cfg, db, vid, fake, calls = _setup(tmp_path, monkeypatch)
    cfg = cfg.with_overrides({"publishing.require_review": False}); cfg.root = tmp_path
    write_json(tmp_path / "work" / "video_0001" / "inspection.json", {"ok": True, "problems": [], "warnings": []})
    done = []
    monkeypatch.setattr(cloud, "schedule_approved", lambda c, d, v, note="", yt=None: done.append(v) or ["ok"])
    assert cloud.upload_for_review(cfg, db, vid) is None
    assert done == [vid] and not any(m == "POST" and p == "/issues" for m, p, _ in calls)
    # a failed inspection always goes to Prasad, even with review off
    vid2 = db.create_video(status="awaiting_review", workdir="work/video_0001", topic="t", title="T2")
    write_json(tmp_path / "work" / "video_0001" / "inspection.json", {"ok": False, "problems": ["x"], "warnings": []})
    assert cloud.upload_for_review(cfg, db, vid2) == 7


def test_retention_at():
    from ytauto.agents.analytics import retention_at
    curve = [(0.01, 1.0), (0.1, 0.62), (0.5, 0.40), (1.0, 0.2)]
    assert retention_at(curve, 0.09) == 0.62 and retention_at([], 0.1) is None


def test_inspector_hook_and_package(tmp_path):
    from ytauto.agents import inspector
    good = {"scenes": [{"id": 1, "narration": "A rocket launch costs $67 million. Fuel is under 1%.",
                        "board": [{"at": 0, "type": "text", "text": "$67M"}]}]}
    p, w = inspector.check_hook(good, {}, True)
    assert p == [] and w == []
    bad = {"scenes": [{"id": 1, "narration": "Hey guys, welcome back to the channel, in this video we are going to talk "
                                              "about rockets and money and many other things today.", "board": []}]}
    p, w = inspector.check_hook(bad, {}, True)
    assert any("greeting" in x for x in p) and any("words" in x for x in p + w)
    from PIL import Image
    Image.new("RGB", (1280, 720)).save(tmp_path / "thumbnail.jpg")
    p, w = inspector.check_package({"title": "DEMO", "description": "x", "thumbnail": "thumbnail.jpg"},
                                   {"sources": []}, tmp_path, True)
    assert p == [] and any("source" in x for x in w) and any("short" in x for x in w)


def test_alarm_and_missed_night(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from ytauto import cloud
    cfg, db, vid, fake, calls = _setup(tmp_path, monkeypatch)
    sent = []

    def gh(method, path, **kw):
        sent.append((method, path, kw.get("json")))
        if method == "GET":
            return []
        return {"number": 42}
    monkeypatch.setattr(cloud, "gh", gh)
    monkeypatch.setattr(cloud, "owner", lambda: "owner")
    assert "login" in cloud.explain_error(Exception("invalid_grant: Token has been expired or revoked."))
    assert cloud.raise_alarm(cfg, "test", "body") == 42
    # a week after "today" in these tests: the video made by _setup (real now) must not count for that Monday
    now = datetime(2027, 1, 6, 2, 30, tzinfo=timezone.utc)  # Wed 08:00 IST
    cfg = cfg.with_overrides({"active": True})  # the default channel (dhande) may be paused in channels/*.yaml
    monkeypatch.setattr(cloud, "globally_paused", lambda fail_safe=True: False)  # no live GitHub call in tests
    msgs = cloud.check_missed_nights(cfg, db, {"days": ["Mon"]}, now=now)
    assert msgs and "2027-01-04" in msgs[0]
    assert cloud.check_missed_nights(cfg, db, {"days": ["Mon"]}, now=now) == []  # only once per night


def test_no_missed_alarm_before_channel_started(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from ytauto import cloud
    cfg, db, vid, fake, calls = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(cloud, "gh", lambda m, p, **k: [] if m == "GET" else {"number": 1})
    monkeypatch.setattr(cloud, "owner", lambda: "owner")
    now = datetime(2026, 12, 16, 2, 30, tzinfo=timezone.utc)
    assert cloud.check_missed_nights(cfg, db, {"days": ["Mon"], "active_since": "2026-12-15"}, now=now) == []
