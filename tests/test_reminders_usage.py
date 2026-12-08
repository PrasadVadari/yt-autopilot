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
