"""Loads config.yaml and .env. All paths are resolved relative to the project root."""
from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent


def _load_env(path: Path) -> None:
    """Minimal .env loader (KEY=VALUE lines). Existing environment variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


DEFAULT_CHANNEL = "dhande"


def deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def channel_files(root: Path = ROOT) -> dict[str, Path]:
    d = root / "channels"
    return {p.stem: p for p in sorted(d.glob("*.yaml"))} if d.exists() else {}


def list_channels(root: Path = ROOT) -> list[dict]:
    """Every channel config in channels/*.yaml: id, name, active, state branch, production days."""
    out = []
    for cid, path in channel_files(root).items():
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        out.append({"id": cid, "name": (data.get("channel") or {}).get("name", cid),
                    "active": bool(data.get("active", True)), "active_since": str(data.get("active_since") or ""),
                    "state_branch": "state" if cid == DEFAULT_CHANNEL else f"state-{cid}",
                    "days": (data.get("production") or {}).get("days")})
    return out


class Config:
    def __init__(self, data: dict, root: Path = ROOT):
        self.data = data
        self.root = root

    @property
    def channel_id(self) -> str:
        return str(self.get("channel.id", DEFAULT_CHANNEL))

    def get(self, dotted: str, default: Any = None) -> Any:
        cur: Any = self.data
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    def path(self, rel: str) -> Path:
        p = Path(rel)
        return p if p.is_absolute() else self.root / p

    def with_overrides(self, overrides: dict) -> "Config":
        data = copy.deepcopy(self.data)
        for dotted, val in overrides.items():
            cur = data
            parts = dotted.split(".")
            for part in parts[:-1]:
                cur = cur.setdefault(part, {})
            cur[parts[-1]] = val
        return Config(data, self.root)

    # Common directories
    @property
    def work_dir(self) -> Path:
        # the first channel keeps the original folders, so its history needs no migration
        cid = self.channel_id
        return self.root / "work" if cid == DEFAULT_CHANNEL else self.root / "work" / cid

    @property
    def data_dir(self) -> Path:
        cid = self.channel_id
        return self.root / "data" if cid == DEFAULT_CHANNEL else self.root / "data" / cid

    @property
    def state_branch(self) -> str:
        cid = self.channel_id
        return "state" if cid == DEFAULT_CHANNEL else f"state-{cid}"

    @property
    def secrets_dir(self) -> Path:
        cid = self.channel_id
        return self.root / "secrets" if cid == DEFAULT_CHANNEL else self.root / "secrets" / cid

    @property
    def fonts_dir(self) -> Path:
        return self.root / "assets" / "fonts"

    @property
    def music_dir(self) -> Path:
        return self.root / "assets" / "music"


def load_config(path: str | Path | None = None, channel: str | None = None) -> Config:
    """config.yaml holds the defaults; channels/<id>.yaml overrides them for one channel.
    The channel comes from the argument, the YT_CHANNEL environment variable, or the default channel."""
    cfg_path = Path(path) if path else ROOT / "config.yaml"
    _load_env(ROOT / ".env")
    with open(cfg_path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    cid = (channel or os.environ.get("YT_CHANNEL", "") or DEFAULT_CHANNEL).strip()
    over_path = cfg_path.parent / "channels" / f"{cid}.yaml"
    if over_path.exists():
        with open(over_path, encoding="utf-8") as f:
            data = deep_merge(data, yaml.safe_load(f) or {})
    data.setdefault("channel", {})["id"] = cid
    cfg = Config(data, ROOT)
    for d in ("work", "data", "logs", "secrets", "output"):
        (ROOT / d).mkdir(exist_ok=True)
    return cfg


SECRET_NAMES = ("YOUTUBE_TOKEN_JSON", "YOUTUBE_TOKEN_JSON_MONEY_BEHIND_BRANDS", "YOUTUBE_TOKEN_JSON_RECEIPT_MATH",
                "YOUTUBE_TOKEN_JSON_LAUNCH_LEDGER", "GOOGLE_CLIENT_SECRET_JSON")


def cloud_secrets() -> dict:
    """23 Dec: a public repo makes GitHub hold every run that passes toJSON(secrets) ("action required"), so the
    workflows pass the token secrets one by one. ALL_SECRETS is still read if a workflow sets it."""
    import json as _json
    import os as _os
    try:
        out = _json.loads(_os.environ.get("ALL_SECRETS", "") or "{}")
    except ValueError:
        out = {}
    for k in SECRET_NAMES:
        if _os.environ.get(k) and not out.get(k):
            out[k] = _os.environ[k]
    return out
