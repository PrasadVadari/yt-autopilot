"""Orchestrator: runs the agents in order with checkpoints, so a crash or power cut resumes from the last
finished step. Each step's output is a file in work/<id>/, and a step is skipped if its output exists."""
from __future__ import annotations

import os
import shutil
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .db import DB
from .llm import Claude, UsageLimitError, read_json
from .log import get_logger
from . import youtube_client as ytc

log = get_logger("pipeline")

LONG_STEPS = [
    ("research", "researched"),
    ("script", "scripted"),
    ("voice", "voiced"),
    ("visuals", "visuals_ready"),
    ("render", "rendered"),
    ("package", "packaged"),
]
MAX_ATTEMPTS = 3


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        k32.GetExitCodeProcess(h, ctypes.byref(code))
        k32.CloseHandle(h)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


class RunLock:
    """Prevents two runs at once (e.g. scheduled task + manual run). A lock left behind by a run that was
    killed (power cut, laptop sleep) is detected and removed automatically."""

    def __init__(self, path: Path, stale_hours: int = 8):
        self.path, self.stale = path, stale_hours

    def __enter__(self):
        if self.path.exists():
            try:
                pid = int(self.path.read_text().strip() or 0)
            except (ValueError, OSError):
                pid = 0
            age = time.time() - self.path.stat().st_mtime
            if _pid_alive(pid) and pid != os.getpid() and age < self.stale * 3600:
                raise RuntimeError(f"Another run is active (pid {pid}). Wait for it to finish.")
            log.warning("removing stale lock from an interrupted run (pid %s)", pid)
        self.path.write_text(str(os.getpid()))
        return self

    def __exit__(self, *exc):
        self.path.unlink(missing_ok=True)


class KeepAwake:
    """Stops Windows from going to sleep while a run is working (released when the run ends)."""

    def __enter__(self):
        if os.name == "nt":
            try:
                import ctypes
                ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)  # CONTINUOUS|SYSTEM_REQUIRED
            except Exception:
                pass
        return self

    def __exit__(self, *exc):
        if os.name == "nt":
            try:
                import ctypes
                ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
            except Exception:
                pass


class Pipeline:
    def __init__(self, cfg, mock_handler=None):
        self.cfg = cfg
        from . import whiteboard
        whiteboard.apply_theme(cfg.get("look.theme", "paper"))  # each channel has its own board look
        self.db = DB(cfg.data_dir / "ytauto.db")
        self.claude = Claude(cfg, mock_handler=mock_handler)

    # ---------------------------------------------------------- steps
    def _step(self, name: str, vid: int) -> None:
        from .agents import editor, package, research, script, visuals, voice
        if name == "research":
            research.run(self.cfg, self.db, self.claude, vid)
        elif name == "script":
            script.run(self.cfg, self.db, self.claude, vid)
        elif name == "voice":
            voice.run(self.cfg, self.db, vid)
        elif name == "visuals":
            visuals.run(self.cfg, self.db, vid)
        elif name == "render":
            editor.run(self.cfg, self.db, vid)
        elif name == "package":
            package.run(self.cfg, self.db, self.claude, vid)
            self._make_shorts(vid)
        else:
            raise ValueError(name)

    def _make_shorts(self, vid: int) -> None:
        from .agents import editor
        v = self.db.get_video(vid)
        wd = self.cfg.path(v["workdir"])
        shorts = editor.run_shorts(self.cfg, self.db, vid)
        seo = read_json(wd / "seo.json", {}) or {}
        existing = self.db.list_videos(kind="short", parent_id=vid)
        if not existing:
            short_titles = seo.get("short_titles") or []
            for i, sh in enumerate(shorts):
                title = short_titles[i] if i < len(short_titles) else None
                self.db.create_video(kind="short", parent_id=vid, status="packaged", topic=v["topic"],
                                     title=title or sh.get("hook_text"), workdir=v["workdir"],
                                     meta={**sh, "title": title or sh.get("hook_text")})
        editor.cleanup_intermediates(wd)

    def new_video(self) -> int:
        vid = self.db.create_video(kind="long", status="new")
        # relative to the project root: work/video_NNNN (first channel) or work/<channel>/video_NNNN
        wd = (self.cfg.work_dir / f"video_{vid:04d}").relative_to(self.cfg.root).as_posix()
        (self.cfg.root / wd).mkdir(parents=True, exist_ok=True)
        self.db.update_video(vid, workdir=wd)
        self.db.event("INFO", "new video started", vid, "new")
        return vid

    def advance(self, vid: int) -> bool:
        """Run all remaining steps for one video. Returns True when it reached review."""
        v = self.db.get_video(vid)
        order = [s for s, _ in LONG_STEPS]
        done_status = {st: i for i, (_, st) in enumerate(LONG_STEPS)}
        start = 0
        if v["status"] in done_status:
            start = done_status[v["status"]] + 1
        elif v["status"] == "failed" and v.get("step") in order:
            start = order.index(v["step"])
        for name, status in LONG_STEPS[start:]:
            self.db.update_video(vid, step=name)
            t0 = time.time()
            try:
                self._step(name, vid)
            except UsageLimitError as e:
                self.db.update_video(vid, status="failed", error=f"Claude usage limit: {e}"[:2000])
                self.db.event("WARNING", f"Claude Pro usage limit reached during {name}; will resume next run", vid, name)
                raise
            except Exception as e:
                attempts = v.get("attempts", 0) + 1
                self.db.update_video(vid, status="failed", attempts=attempts, error=f"{e}"[:2000])
                self.db.event("ERROR", f"{name} failed: {e}\n{traceback.format_exc()[-1500:]}", vid, name)
                log.error("video %d step %s failed: %s", vid, name, e)
                return False
            self.db.update_video(vid, status=status, error=None)
            self.db.event("INFO", f"{name} done in {time.time() - t0:.0f}s", vid, name)
        nxt = "awaiting_review" if self.cfg.get("publishing.require_review", True) else "approved"
        self.db.update_video(vid, status=nxt)
        for sh in self.db.list_videos(kind="short", parent_id=vid):
            self.db.update_video(sh["id"], status=nxt)
        self.db.event("INFO", f"video ready: {nxt}", vid, "review")
        return True

    # ---------------------------------------------------------- jobs
    def resume_failed(self) -> None:
        for v in self.db.list_videos(kind="long", status="failed"):
            if v.get("attempts", 0) >= MAX_ATTEMPTS:
                continue
            if v.get("step") == "publish":
                continue
            log.info("resuming video %d from %s", v["id"], v.get("step"))
            self.advance(v["id"])
        # videos interrupted mid-way (power cut) are in an intermediate status
        for v in self.db.list_videos(kind="long", status=[s for _, s in LONG_STEPS[:-1]] + ["new"]):
            age = datetime.now(timezone.utc) - datetime.fromisoformat(v["updated_at"])
            if age > timedelta(minutes=30):
                self.advance(v["id"])

    def produce(self, count: int | None = None) -> list[int]:
        count = count or int(self.cfg.get("production.long_videos_per_run", 1))
        pending_review = len(self.db.list_videos(kind="long", status="awaiting_review"))
        if pending_review >= 4:
            log.warning("%d videos waiting for your review; not making more until you review", pending_review)
            self.db.event("WARNING", f"{pending_review} videos waiting for review; production paused")
            return []
        made = []
        with KeepAwake():
            for _ in range(count):
                vid = self.new_video()
                if self.advance(vid):
                    made.append(vid)
        return made

    def publish(self) -> None:
        from .agents import publisher
        if not ytc.is_authorized(self.cfg):
            log.warning("YouTube not connected; skipping publish (run: python run.py auth)")
            return
        publisher.mark_published(self.db)
        publisher.publish_approved(self.cfg, self.db)
        publisher.post_pinned_comments(self.cfg, self.db)

    def analytics(self) -> None:
        from .agents import analytics
        if not ytc.is_authorized(self.cfg):
            return
        try:
            analytics.refresh(self.cfg, self.db)
        except Exception as e:
            self.db.event("ERROR", f"analytics refresh failed: {e}", None, "analytics")
            log.error("analytics failed: %s", e)

    def optimize(self, force: bool = False) -> None:
        from .agents import analytics
        try:
            analytics.optimize(self.cfg, self.db, self.claude, force=force)
        except UsageLimitError:
            raise
        except Exception as e:
            self.db.event("ERROR", f"optimizer failed: {e}", None, "optimize")

    def cleanup(self) -> None:
        keep = int(self.cfg.get("storage.keep_published_video_days", 21))
        cutoff = datetime.now(timezone.utc) - timedelta(days=keep)
        for v in self.db.list_videos(kind="long", status="published"):
            if v.get("publish_at") and datetime.fromisoformat(v["publish_at"]) < cutoff and not v["meta"].get("cleaned"):
                wd = self.cfg.path(v["workdir"])
                for f in list(wd.glob("*.mp4")) + list(wd.glob("short_*/*.mp4")) + list(wd.glob("*.m4a")) + \
                        list(wd.glob("*.wav")):
                    f.unlink(missing_ok=True)
                shutil.rmtree(wd / "audio", ignore_errors=True)
                self.db.merge_meta(v["id"], cleaned=True)
                log.info("cleaned local files of video %d", v["id"])
        rejected_cut = datetime.now(timezone.utc) - timedelta(days=7)
        for v in self.db.list_videos(kind="long", status="rejected"):
            if datetime.fromisoformat(v["updated_at"]) < rejected_cut and not v["meta"].get("cleaned"):
                shutil.rmtree(self.cfg.path(v["workdir"]), ignore_errors=True)
                self.db.merge_meta(v["id"], cleaned=True)

    def nightly(self) -> None:
        """The scheduled night run: analytics -> optimise -> resume -> produce -> publish -> cleanup."""
        with RunLock(self.cfg.data_dir / "run.lock"), KeepAwake():
            self.db.event("INFO", "nightly run started")
            log.info("nightly run started")
            self.analytics()
            try:
                self.optimize()
                self.resume_failed()
                self.produce()
            except UsageLimitError:
                log.warning("stopped early: Claude usage limit; everything resumes on the next run")
            self.publish()
            self.cleanup()
            self.db.event("INFO", "nightly run finished")

    def daily(self) -> None:
        """Light evening run: publish what you approved + refresh analytics."""
        with RunLock(self.cfg.data_dir / "run.lock"), KeepAwake():
            log.info("daily run started")
            self.publish()
            self.analytics()
