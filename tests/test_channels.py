"""Multi-channel config: channels/<id>.yaml over config.yaml, separate folders and state branches."""
from ytauto.config import DEFAULT_CHANNEL, deep_merge, list_channels, load_config


def test_deep_merge_keeps_unrelated_keys():
    base = {"a": {"x": 1, "y": 2}, "b": 1}
    assert deep_merge(base, {"a": {"y": 3}}) == {"a": {"x": 1, "y": 3}, "b": 1}
    assert base["a"]["y"] == 2  # base not changed


def test_default_channel_keeps_v1_paths():
    cfg = load_config()
    assert cfg.channel_id == DEFAULT_CHANNEL
    assert cfg.data_dir == cfg.root / "data" and cfg.work_dir == cfg.root / "work"
    assert cfg.state_branch == "state" and cfg.secrets_dir == cfg.root / "secrets"
    assert cfg.get("auth.youtube_token_secret") == "YOUTUBE_TOKEN_JSON"


def test_other_channel_is_isolated(monkeypatch):
    monkeypatch.setenv("YT_CHANNEL", "launch-ledger")
    cfg = load_config()
    assert cfg.channel_id == "launch-ledger"
    assert cfg.data_dir == cfg.root / "data" / "launch-ledger"
    assert cfg.work_dir == cfg.root / "work" / "launch-ledger"
    assert cfg.state_branch == "state-launch-ledger"
    assert cfg.get("voice.voice")  # defaults still come from config.yaml


def test_list_channels_has_first_channel():
    ids = [c["id"] for c in list_channels()]
    assert "dhande" in ids


def test_plan_channels_by_night():
    from datetime import datetime, timezone
    from ytauto.cloud import plan_channels, production_day
    chans = [{"id": "dhande", "active": True, "days": ["Tue", "Fri"]},
             {"id": "space", "active": True, "days": ["Wed"]},
             {"id": "off", "active": False, "days": ["Tue"]}]
    tue_22 = datetime(2026, 12, 8, 16, 30, tzinfo=timezone.utc)   # Tue 22:00 IST
    wed_02 = datetime(2026, 12, 8, 20, 30, tzinfo=timezone.utc)   # Wed 02:00 IST = still Tuesday night
    wed_22 = datetime(2026, 12, 9, 16, 30, tzinfo=timezone.utc)
    assert production_day(tue_22) == "Tue" and production_day(wed_02) == "Tue"
    assert plan_channels(chans, now=tue_22) == ["dhande"]
    assert plan_channels(chans, now=wed_02) == ["dhande"]
    assert plan_channels(chans, now=wed_22) == ["space"]
    assert plan_channels(chans, requested="off") == ["off"]        # manual run may test an inactive channel
    assert plan_channels(chans, requested="nope") == []
    assert plan_channels(chans, now=tue_22, paused_all=True) == []


def test_new_video_folder_per_channel(tmp_path, monkeypatch):
    from ytauto.pipeline import Pipeline
    monkeypatch.setenv("YT_CHANNEL", "launch-ledger")
    cfg = load_config()
    cfg.root = tmp_path
    p = Pipeline(cfg)
    vid = p.new_video()
    assert p.db.get_video(vid)["workdir"] == f"work/launch-ledger/video_{vid:04d}"
    assert (tmp_path / "data" / "launch-ledger").is_dir()
    assert (tmp_path / "work" / "launch-ledger" / f"video_{vid:04d}").is_dir()
