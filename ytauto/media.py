"""FFmpeg helpers (works on Windows and Linux)."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from .log import get_logger

log = get_logger("media")


class MediaError(RuntimeError):
    pass


def ffmpeg_bin() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise MediaError("ffmpeg not found. Install it (see the setup guide) and reopen the terminal.")
    return exe


def ffprobe_bin() -> str:
    exe = shutil.which("ffprobe")
    if not exe:
        raise MediaError("ffprobe not found (it comes with ffmpeg).")
    return exe


def run_ffmpeg(args: list[str], cwd: Path | None = None, timeout: int = 3600) -> None:
    cmd = [ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y", *args]
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout)
    if proc.returncode != 0:
        raise MediaError(f"ffmpeg failed: {proc.stderr[-1500:]}\nCMD: {' '.join(cmd)[:800]}")


def duration(path: Path) -> float:
    proc = subprocess.run([ffprobe_bin(), "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
                          capture_output=True, text=True)
    try:
        return float(json.loads(proc.stdout)["format"]["duration"])
    except Exception as e:
        raise MediaError(f"cannot read duration of {path}: {proc.stderr}") from e


def has_video_stream(path: Path) -> bool:
    proc = subprocess.run([ffprobe_bin(), "-v", "error", "-select_streams", "v", "-show_entries", "stream=codec_type",
                           "-of", "json", str(path)], capture_output=True, text=True)
    try:
        return len(json.loads(proc.stdout).get("streams", [])) > 0
    except Exception:
        return False


def video_encode_args(cfg) -> list[str]:
    return ["-c:v", "libx264", "-preset", str(cfg.get("video.preset", "veryfast")),
            "-crf", str(cfg.get("video.crf", 20)), "-pix_fmt", "yuv420p"]


def fmt_ts(seconds: float, sep: str = ",") -> str:
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def chapter_ts(seconds: float) -> str:
    s = int(seconds)
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
