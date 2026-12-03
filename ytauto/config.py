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


class Config:
    def __init__(self, data: dict, root: Path = ROOT):
        self.data = data
        self.root = root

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
        return self.root / "work"

    @property
    def data_dir(self) -> Path:
        return self.root / "data"

    @property
    def secrets_dir(self) -> Path:
        return self.root / "secrets"

    @property
    def fonts_dir(self) -> Path:
        return self.root / "assets" / "fonts"

    @property
    def music_dir(self) -> Path:
        return self.root / "assets" / "music"


def load_config(path: str | Path | None = None) -> Config:
    cfg_path = Path(path) if path else ROOT / "config.yaml"
    _load_env(ROOT / ".env")
    with open(cfg_path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    cfg = Config(data, ROOT)
    for d in ("work", "data", "logs", "secrets", "output"):
        (ROOT / d).mkdir(exist_ok=True)
    return cfg
