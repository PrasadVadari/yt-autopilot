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
    wed_11 = datetime(2026, 12, 9, 5, 30, tzinfo=timezone.utc)    # Wed 11:00 IST: a 10-hour-late GitHub run
    assert production_day(tue_22) == "Tue" and production_day(wed_02) == "Tue"
    assert plan_channels(chans, now=tue_22) == ["dhande"]
    assert plan_channels(chans, now=wed_02) == ["dhande"]
    assert plan_channels(chans, now=wed_22) == ["space", "dhande"]  # tonight first, then a possibly missed night
    assert plan_channels(chans, now=wed_11) == []                   # never in office hours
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


FORM = """### Channel id

launch-ledger

### Channel name

Launch Ledger

### Language

en (English, US audience)

### Niche

Space economy explained with numbers

### Audience

US adults 18-45

### Seed keywords

space economy
rocket launch cost
- satellite business

### Never cover

_No response_

### Production night (India time, 22:00-02:00)

Wed

### Day the long video goes public

Thu

### Public time (channel's time zone, HH:MM)

12:00

### Time zone of the audience

America/New_York
"""


def test_onboard_form_to_channel(tmp_path, monkeypatch):
    from ytauto import onboard
    form = onboard.parse_form(FORM)
    assert form["id"] == "launch-ledger" and form["banned"] == ""
    assert onboard.validate(form, set()) == []
    assert onboard.validate(form, {"launch-ledger"})  # duplicate id
    assert onboard.validate({**form, "id": "Bad Id"}, set())
    data = onboard.channel_yaml(form)
    assert data["active"] is False and data["channel"]["language"] == "en"
    assert data["channel"]["seed_keywords"] == ["space economy", "rocket launch cost", "satellite business"]
    assert data["auth"]["youtube_token_secret"] == "YOUTUBE_TOKEN_JSON_LAUNCH_LEDGER"
    (tmp_path / "channels").mkdir()
    onboard.write_channel(tmp_path, data, "launch-ledger", 12)
    from ytauto.config import list_channels
    chans = list_channels(tmp_path)
    assert chans == [{"id": "launch-ledger", "name": "Launch Ledger", "active": False, "active_since": "",
                      "state_branch": "state-launch-ledger", "days": ["Wed"]}]
    onboard.set_active(tmp_path, "launch-ledger", True)
    assert list_channels(tmp_path)[0]["active"] is True and list_channels(tmp_path)[0]["active_since"]


def test_new_channel_config_does_not_leak_first_channel(tmp_path, monkeypatch):
    """A channel made from the form must not inherit Dhande Ki Baat's keywords, topics or Hindi phrases."""
    import shutil
    from ytauto import onboard
    from ytauto.config import ROOT
    shutil.copy(ROOT / "config.yaml", tmp_path / "config.yaml")
    (tmp_path / "channels").mkdir()
    onboard.write_channel(tmp_path, onboard.channel_yaml(onboard.parse_form(FORM)), "launch-ledger")
    cfg = load_config(tmp_path / "config.yaml", channel="launch-ledger")
    assert cfg.get("channel.past_topics") == []
    assert "business hindi" not in " ".join(cfg.get("channel.seed_keywords"))
    assert cfg.get("publishing.default_tags") == []
    assert cfg.get("quality.min_words") == 700
    assert all("ी" not in x for x in cfg.get("quality.banned_phrases"))


def test_channels_do_not_share_a_template():
    from ytauto import onboard
    d, ll = load_config(channel="dhande"), load_config(channel="launch-ledger")
    assert d.get("look.theme", "paper") != ll.get("look.theme")
    assert d.get("voice.voice") != ll.get("voice.voice")
    assert ll.get("channel.structures") and ll.get("channel.format_notes")
    data = onboard.channel_yaml(onboard.parse_form(FORM), {"paper", "blueprint"}, {"hm_psi", "am_michael"})
    assert data["look"]["theme"] == "ledger" and data["voice"]["voice"] == "af_heart"


def test_theme_switch_restores_defaults():
    from ytauto import whiteboard as wb
    wb.apply_theme("blueprint"); assert wb.BG == (20, 42, 78) and wb.LATIN_FONT.startswith("Architects")
    wb.apply_theme("paper"); assert wb.BG == (250, 249, 244) and wb.PALETTE["blue"] == (84, 140, 210)


def test_weekly_cap_resets_on_monday():
    from datetime import datetime, timezone
    from ytauto.cloud import week_start
    assert week_start(datetime(2026, 12, 8, 16, 30, tzinfo=timezone.utc)).isoformat().startswith("2026-12-07T06:00")
    # Monday 03:00 IST still belongs to the week before (Sunday night)
    assert week_start(datetime(2026, 12, 6, 21, 30, tzinfo=timezone.utc)).isoformat().startswith("2026-11-30T06:00")
