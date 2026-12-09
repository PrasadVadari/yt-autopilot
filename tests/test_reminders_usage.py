from datetime import datetime, timedelta, timezone

from ytauto import cloud
from ytauto.config import load_config
from ytauto.db import DB


def _setup(tmp_path, monkeypatch):
    cfg = load_config()
    db = DB(tmp_path / "t.db")
    sent = []
    monkeypatch.setattr(cloud, "raise_alarm", lambda c, t, b: sent.append(t) or 1)
    return cfg, db, sent


def test_reminder_only_inside_30_days_and_once_a_week(tmp_path, monkeypatch):
    cfg, db, sent = _setup(tmp_path, monkeypatch)
    cfg.data["reminders"] = [{"name": "X token", "expires": "2027-01-20", "how": "renew"}]
    far = datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert cloud.check_reminders(cfg, db, far) == []
    near = datetime(2027, 1, 1, tzinfo=timezone.utc)
    assert cloud.check_reminders(cfg, db, near) == ["X token"]
    assert cloud.check_reminders(cfg, db, near + timedelta(days=3)) == []
    assert cloud.check_reminders(cfg, db, near + timedelta(days=8)) == ["X token"]
    assert len(sent) == 2


def test_real_reminders_parse(tmp_path, monkeypatch):
    cfg, db, sent = _setup(tmp_path, monkeypatch)
    assert len(cfg.get("reminders")) == 2
    assert cloud.check_reminders(cfg, db, datetime(2027, 11, 20, tzinfo=timezone.utc)) != []


def test_claude_usage_kept_and_summed(tmp_path):
    db = DB(tmp_path / "t.db")
    cloud.record_claude_usage(db, [{"task": "script", "seconds": 120, "output_tokens": 5000}])
    cloud.record_claude_usage(db, [{"task": "seo", "seconds": 60, "output_tokens": 1000}])
    w = cloud.claude_usage_week(db)
    assert w == {"calls": 2, "minutes": 3.0, "output_tokens": 6000}
    assert cloud.claude_usage_week(db, datetime.now(timezone.utc) + timedelta(days=8))["calls"] == 0


def test_claude_token_error_explained():
    msg = cloud.explain_error(RuntimeError("claude: OAuth token has expired (401)"))
    assert "setup-token" in msg


def test_originality_catches_copied_title_and_long_thumb_text(tmp_path):
    from ytauto.agents import inspector
    db = DB(tmp_path / "t.db")
    old = db.create_video(kind="long", topic="x")
    db.update_video(old, title="How Costco Really Makes Money", status="published")
    db.merge_meta(old, opener="Costco makes almost nothing on the things you buy.")
    new = db.create_video(kind="long", topic="y")
    script = {"scenes": [{"narration": "Costco makes almost nothing on the things you buy. Here is why."}]}
    p, w, opener = inspector.check_originality(db, new, {"title": "How Costco Really Makes Its Money",
                                                         "thumbnail_text": "THE SECRET COSTCO MONEY MACHINE EXPLAINED NOW"}, script)
    assert any("almost the same" in x for x in p)
    assert any("thumbnail text" in x for x in p)
    assert any("opening line" in x for x in w)
    assert opener.startswith("Costco")


def test_bold_thumbnail_all_channels(tmp_path):
    from PIL import Image
    from ytauto import whiteboard as wb
    from ytauto.agents import package
    for ch, text in [("dhande", "₹180 थाली फिर भी अमीर"), ("launch-ledger", "$4,000 BOLT ON EVERY ROCKET"),
                     ("receipt-math", "REAL COST"), ("money-behind-brands", "$2 BUFFET STILL RICH")]:
        cfg = load_config(channel=ch)
        wb.apply_theme(cfg.get("look.theme"))
        p = package.make_bold_thumbnail(cfg, tmp_path, text, "RICH", {"thumbnail_idea": {"doodle": "shop"}})
        im = Image.open(p)
        assert im.size == (1280, 720) and p.stat().st_size < 2_000_000


def test_photo_thumbnail_offline(tmp_path, monkeypatch):
    from PIL import Image
    from ytauto import thumb_photo as tp
    from ytauto import whiteboard as wb
    monkeypatch.setenv("PEXELS_API_KEY", "x")
    scene = Image.new("RGB", (1600, 1000), (200, 120, 60))
    monkeypatch.setattr(tp, "_search", lambda q, o, per_page=30: [
        {"id": "5", "alt": "food", "big": "S", "large": "S"}])
    monkeypatch.setattr(tp, "_get", lambda u: scene)
    monkeypatch.setattr(tp, "_model_path", lambda cfg: tmp_path / "missing.onnx")  # no person cut-out
    cfg = load_config(channel="money-behind-brands")
    wb.apply_theme(cfg.get("look.theme"))
    used = set()
    p, credits = tp.make_photo_thumbnail(cfg, tmp_path, "$2 BUFFET STILL RICH", "RICH", {}, "buffet", "surprised", used)
    assert Image.open(p).size == (1280, 720) and credits["background"]["id"] == "5" and "5" in used
    # a photo is never used twice on one channel
    assert tp.make_photo_thumbnail(cfg, tmp_path, "X Y", "", {}, "buffet", "none", used) is None
    monkeypatch.delenv("PEXELS_API_KEY")
    monkeypatch.delenv("PIXABAY_API_KEY", raising=False)
    assert tp.make_photo_thumbnail(cfg, tmp_path, "X Y", "", {}, "buffet", "none", set()) is None
