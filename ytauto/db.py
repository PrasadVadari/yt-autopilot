"""SQLite store: videos, pipeline events, analytics metrics. One file: data/ytauto.db"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT 'long',          -- long | short
    parent_id INTEGER,                          -- for shorts: the long video id
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    status TEXT NOT NULL,                       -- see STATUSES
    step TEXT,                                  -- last step reached / failed
    attempts INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    topic TEXT,
    title TEXT,
    workdir TEXT,
    youtube_id TEXT,
    publish_at TEXT,                            -- UTC ISO
    review_note TEXT,
    meta TEXT NOT NULL DEFAULT '{}'             -- json: paths, structure, durations, etc.
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    video_id INTEGER,
    level TEXT NOT NULL,
    step TEXT,
    message TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS video_metrics (
    youtube_id TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    views INTEGER, minutes_watched REAL, avg_view_sec REAL, avg_view_pct REAL,
    subs_gained INTEGER, likes INTEGER, comments INTEGER, revenue_inr REAL,
    PRIMARY KEY (youtube_id)
);
CREATE TABLE IF NOT EXISTS channel_daily (
    day TEXT PRIMARY KEY,
    views INTEGER, minutes_watched REAL, subs_gained INTEGER, subs_lost INTEGER, revenue_inr REAL
);
CREATE TABLE IF NOT EXISTS channel_snapshot (
    ts TEXT PRIMARY KEY,
    subscribers INTEGER, total_views INTEGER, video_count INTEGER
);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
"""

# Pipeline statuses (long videos)
STATUSES = [
    "new", "researched", "scripted", "voiced", "visuals_ready", "rendered", "packaged",
    "awaiting_review", "approved", "rejected", "scheduled", "published", "failed",
]


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class DB:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self.conn() as c:
            c.executescript(SCHEMA)

    def conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.path, timeout=30)
        c.row_factory = sqlite3.Row
        return c

    # ---------- videos ----------
    def create_video(self, kind: str = "long", parent_id: int | None = None, **fields: Any) -> int:
        ts = now_iso()
        meta = json.dumps(fields.pop("meta", {}), ensure_ascii=False)
        cols = {"kind": kind, "parent_id": parent_id, "created_at": ts, "updated_at": ts,
                "status": fields.pop("status", "new"), "meta": meta, **fields}
        keys = ",".join(cols)
        qs = ",".join("?" for _ in cols)
        with self._lock, self.conn() as c:
            cur = c.execute(f"INSERT INTO videos ({keys}) VALUES ({qs})", list(cols.values()))
            return int(cur.lastrowid)

    def update_video(self, vid: int, **fields: Any) -> None:
        if "meta" in fields and isinstance(fields["meta"], dict):
            fields["meta"] = json.dumps(fields["meta"], ensure_ascii=False)
        fields["updated_at"] = now_iso()
        sets = ",".join(f"{k}=?" for k in fields)
        with self._lock, self.conn() as c:
            c.execute(f"UPDATE videos SET {sets} WHERE id=?", [*fields.values(), vid])

    def merge_meta(self, vid: int, **updates: Any) -> dict:
        v = self.get_video(vid)
        meta = v["meta"]
        meta.update(updates)
        self.update_video(vid, meta=meta)
        return meta

    def _row(self, r: sqlite3.Row | None) -> dict | None:
        if r is None:
            return None
        d = dict(r)
        d["meta"] = json.loads(d.get("meta") or "{}")
        return d

    def get_video(self, vid: int) -> dict:
        with self.conn() as c:
            r = c.execute("SELECT * FROM videos WHERE id=?", (vid,)).fetchone()
        v = self._row(r)
        if v is None:
            raise KeyError(f"video {vid} not found")
        return v

    def list_videos(self, status: str | list[str] | None = None, kind: str | None = None,
                    parent_id: int | None = None, limit: int = 500) -> list[dict]:
        q = "SELECT * FROM videos WHERE 1=1"
        args: list[Any] = []
        if status:
            sts = [status] if isinstance(status, str) else status
            q += f" AND status IN ({','.join('?' for _ in sts)})"
            args += sts
        if kind:
            q += " AND kind=?"
            args.append(kind)
        if parent_id is not None:
            q += " AND parent_id=?"
            args.append(parent_id)
        q += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        with self.conn() as c:
            return [self._row(r) for r in c.execute(q, args).fetchall()]

    # ---------- events ----------
    def event(self, level: str, message: str, video_id: int | None = None, step: str | None = None) -> None:
        with self._lock, self.conn() as c:
            c.execute("INSERT INTO events (ts, video_id, level, step, message) VALUES (?,?,?,?,?)",
                      (now_iso(), video_id, level, step, message[:4000]))

    def events(self, level: str | None = None, limit: int = 200) -> list[dict]:
        q = "SELECT * FROM events"
        args: list[Any] = []
        if level:
            q += " WHERE level=?"
            args.append(level)
        q += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        with self.conn() as c:
            return [dict(r) for r in c.execute(q, args).fetchall()]

    # ---------- key/value ----------
    def kv_get(self, k: str, default: Any = None) -> Any:
        with self.conn() as c:
            r = c.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return json.loads(r["v"]) if r else default

    def kv_set(self, k: str, v: Any) -> None:
        with self._lock, self.conn() as c:
            c.execute("INSERT INTO kv (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                      (k, json.dumps(v, ensure_ascii=False)))

    # ---------- metrics ----------
    def upsert_video_metrics(self, rows: list[dict]) -> None:
        with self._lock, self.conn() as c:
            for r in rows:
                c.execute("""INSERT INTO video_metrics (youtube_id, fetched_at, views, minutes_watched, avg_view_sec,
                    avg_view_pct, subs_gained, likes, comments, revenue_inr) VALUES (?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(youtube_id) DO UPDATE SET fetched_at=excluded.fetched_at, views=excluded.views,
                    minutes_watched=excluded.minutes_watched, avg_view_sec=excluded.avg_view_sec,
                    avg_view_pct=excluded.avg_view_pct, subs_gained=excluded.subs_gained, likes=excluded.likes,
                    comments=excluded.comments, revenue_inr=excluded.revenue_inr""",
                          (r["youtube_id"], now_iso(), r.get("views"), r.get("minutes_watched"), r.get("avg_view_sec"),
                           r.get("avg_view_pct"), r.get("subs_gained"), r.get("likes"), r.get("comments"),
                           r.get("revenue_inr")))

    def upsert_channel_daily(self, rows: list[dict]) -> None:
        with self._lock, self.conn() as c:
            for r in rows:
                c.execute("""INSERT INTO channel_daily (day, views, minutes_watched, subs_gained, subs_lost, revenue_inr)
                    VALUES (?,?,?,?,?,?) ON CONFLICT(day) DO UPDATE SET views=excluded.views,
                    minutes_watched=excluded.minutes_watched, subs_gained=excluded.subs_gained,
                    subs_lost=excluded.subs_lost, revenue_inr=excluded.revenue_inr""",
                          (r["day"], r.get("views"), r.get("minutes_watched"), r.get("subs_gained"),
                           r.get("subs_lost"), r.get("revenue_inr")))

    def add_channel_snapshot(self, subscribers: int, total_views: int, video_count: int) -> None:
        with self._lock, self.conn() as c:
            c.execute("INSERT OR REPLACE INTO channel_snapshot VALUES (?,?,?,?)",
                      (now_iso(), subscribers, total_views, video_count))

    def latest_snapshot(self) -> dict | None:
        with self.conn() as c:
            r = c.execute("SELECT * FROM channel_snapshot ORDER BY ts DESC LIMIT 1").fetchone()
        return dict(r) if r else None

    def video_metrics_map(self) -> dict[str, dict]:
        with self.conn() as c:
            return {r["youtube_id"]: dict(r) for r in c.execute("SELECT * FROM video_metrics").fetchall()}

    def channel_daily(self, days: int = 365) -> list[dict]:
        with self.conn() as c:
            return [dict(r) for r in c.execute(
                "SELECT * FROM channel_daily ORDER BY day DESC LIMIT ?", (days,)).fetchall()]
