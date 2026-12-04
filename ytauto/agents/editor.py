"""Editing agent: builds each scene clip, joins them, mixes narration + ducked background music, normalises
loudness (-14 LUFS, YouTube's target), writes exact subtitles (SRT) and chapter markers. Also renders Shorts
(9:16, blurred background, burned-in Devanagari captions, hook title)."""
from __future__ import annotations

import os
import random
import shutil
from pathlib import Path

from PIL import Image, ImageDraw

from ..llm import read_json, write_json
from ..log import get_logger
from ..media import MediaError, duration, fmt_ts, run_ffmpeg, video_encode_args

log = get_logger("editor")


def _posix_rel(target: Path, start: Path) -> str:
    return os.path.relpath(target, start).replace("\\", "/")


def render_scene(cfg, wd: Path, entry: dict, out: Path, W: int, H: int, fps: int) -> None:
    dur = float(entry["duration"])
    sdir = wd / entry["dir"]
    enc = video_encode_args(cfg)
    if entry.get("mode") == "stock":
        clip = Path(entry["clip"])
        vf = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps={fps},"
              f"eq=saturation=0.92:contrast=1.03[base];[base][1:v]overlay=0:0,format=yuv420p[v]")
        run_ffmpeg(["-stream_loop", "-1", "-i", str(clip), "-i", str(sdir / entry["overlay"]),
                    "-filter_complex", vf, "-map", "[v]", "-t", f"{dur:.3f}", "-an", "-r", str(fps), *enc, str(out)])
        return
    lst = sdir / "frames.txt"
    lines = []
    for fr in entry["frames"]:
        lines += [f"file '{fr['file']}'", f"duration {max(fr['sec'], 1 / fps):.4f}"]
    lines.append(f"file '{entry['frames'][-1]['file']}'")
    lst.write_text("\n".join(lines) + "\n", encoding="utf-8")
    vf = f"fps={fps},scale={W}:{H},setsar=1,tpad=stop_mode=clone:stop_duration=3,format=yuv420p"
    run_ffmpeg(["-f", "concat", "-safe", "0", "-i", "frames.txt", "-vf", vf, "-t", f"{dur:.3f}", "-an",
                "-r", str(fps), *enc, str(out.resolve())], cwd=sdir)


def _concat(files: list[Path], out: Path, copy: bool = True) -> None:
    lst = out.with_suffix(".txt")
    lst.write_text("".join(f"file '{f.resolve().as_posix()}'\n" for f in files), encoding="utf-8")
    args = ["-f", "concat", "-safe", "0", "-i", str(lst)]
    run_ffmpeg(args + (["-c", "copy"] if copy else []) + [str(out)])


def pick_music(cfg, seed: int) -> Path | None:
    files = sorted([p for p in cfg.music_dir.glob("*") if p.suffix.lower() in (".mp3", ".wav", ".m4a", ".ogg")])
    if not files or float(cfg.get("video.music_volume", 0)) <= 0:
        return None
    return random.Random(seed).choice(files)


def mix_audio(cfg, narration: Path, out: Path, total: float, seed: int) -> None:
    voice_chain = "highpass=f=70,lowpass=f=12000,acompressor=threshold=-20dB:ratio=3:attack=5:release=120:makeup=2"
    music = pick_music(cfg, seed)
    if music:
        vol = float(cfg.get("video.music_volume", 0.07))
        fc = (f"[0:a]{voice_chain},asplit=2[vo][sc];"
              f"[1:a]volume={vol},afade=t=in:d=2,afade=t=out:st={max(0, total - 3):.2f}:d=3[mu];"
              f"[mu][sc]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=400[duck];"
              f"[vo][duck]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[a]")
        run_ffmpeg(["-i", str(narration), "-stream_loop", "-1", "-i", str(music), "-filter_complex", fc,
                    "-map", "[a]", "-t", f"{total:.3f}", "-ar", "48000", "-c:a", "aac", "-b:a", "192k", str(out)])
    else:
        run_ffmpeg(["-i", str(narration), "-af", f"{voice_chain},loudnorm=I=-14:TP=-1.5:LRA=11",
                    "-ar", "48000", "-c:a", "aac", "-b:a", "192k", str(out)])


def subtitle_chunks(text: str, start: float, end: float, max_words: int) -> list[tuple[float, float, str]]:
    words = text.split()
    if not words:
        return []
    chunks = [" ".join(words[i:i + max_words]) for i in range(0, len(words), max_words)]
    total_chars = sum(len(c) for c in chunks) or 1
    out, t = [], start
    for c in chunks:
        d = (end - start) * len(c) / total_chars
        out.append((t, t + d, c))
        t += d
    return out


def build_srt(voice: dict, max_words: int = 12) -> tuple[str, list[float]]:
    lines, idx, offset, starts = [], 1, 0.0, []
    for sc in voice["scenes"]:
        starts.append(offset)
        for s in sc["sentences"]:
            for a, b, txt in subtitle_chunks(s["text"], offset + s["start"], offset + s["end"], max_words):
                lines.append(f"{idx}\n{fmt_ts(a)} --> {fmt_ts(b)}\n{txt}\n")
                idx += 1
        offset += sc["duration"]
    return "\n".join(lines), starts


def build_chapters(script: dict, starts: list[float], total: float) -> list[tuple[float, str]]:
    chapters: list[tuple[float, str]] = []
    for sc, st in zip(script["scenes"], starts):
        sec = str(sc.get("section") or "").strip() or "Intro"
        if not chapters or chapters[-1][1] != sec:
            chapters.append((st, sec))
    merged: list[tuple[float, str]] = []
    for i, (st, name) in enumerate(chapters):  # YouTube: each chapter >= 10 s, first at 0:00
        nxt = chapters[i + 1][0] if i + 1 < len(chapters) else total
        if merged and nxt - st < 12:
            continue
        merged.append((st, name))
    if merged:
        merged[0] = (0.0, merged[0][1])
    return merged if len(merged) >= 3 else []


def run(cfg, db, vid: int) -> dict:
    v = db.get_video(vid)
    wd = cfg.path(v["workdir"])
    out_json = wd / "render.json"
    if out_json.exists() and (wd / "final.mp4").exists():
        return read_json(out_json)
    W, H, fps = int(cfg.get("video.width", 1920)), int(cfg.get("video.height", 1080)), int(cfg.get("video.fps", 30))
    script = read_json(wd / "script.json")
    voice = read_json(wd / "voice.json")
    visuals = read_json(wd / "visuals.json")
    clips_dir = wd / "clips"
    clips_dir.mkdir(exist_ok=True)
    clips = []
    for entry in visuals["scenes"]:
        out = clips_dir / f"scene_{entry['id']:03d}.mp4"
        if not out.exists():
            render_scene(cfg, wd, entry, out, W, H, fps)
        clips.append(out)
        log.info("rendered clip %d", entry["id"])
    video_only = wd / "video_only.mp4"
    _concat(clips, video_only)
    narration = wd / "narration.wav"
    _concat([wd / "audio" / s["wav"] for s in voice["scenes"]], narration, copy=False)
    total = duration(narration)
    audio = wd / "mix.m4a"
    mix_audio(cfg, narration, audio, total, seed=vid)
    final = wd / "final.mp4"
    run_ffmpeg(["-i", str(video_only), "-i", str(audio), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "copy",
                "-t", f"{total:.3f}", "-movflags", "+faststart", str(final)])
    srt, starts = build_srt(voice)
    (wd / "captions_hi.srt").write_text(srt, encoding="utf-8")
    chapters = build_chapters(script, starts, total)
    res = {"final": "final.mp4", "seconds": round(duration(final), 2), "captions": "captions_hi.srt",
           "chapters": [[round(a, 2), b] for a, b in chapters], "scene_starts": [round(s, 3) for s in starts]}
    write_json(out_json, res)
    log.info("final video: %.1f min", res["seconds"] / 60)
    return res


# ------------------------------------------------------------------ Shorts
def _ass(cfg, events: list[tuple[float, float, str]], W: int, H: int) -> str:
    def ts(x: float) -> str:
        cs = int(round(x * 100))
        h, cs = divmod(cs, 360000)
        m, cs = divmod(cs, 6000)
        s, cs = divmod(cs, 100)
        return f"{h}:{m:02d}:{s:02d}.{cs:02d}"
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Noto Sans Devanagari,84,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,6,2,2,70,70,560,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    body = "".join(f"Dialogue: 0,{ts(a)},{ts(b)},Cap,,0,0,0,,{t}\n" for a, b, t in events)
    return head + body


def _hook_png(cfg, text: str, path: Path, W: int) -> None:
    from .visuals import Fonts, hex_rgb
    f = Fonts(cfg.fonts_dir)
    img = Image.new("RGBA", (W, 420), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    size, lines = f.fit(text.upper(), "black", 92, W - 120, 3, min_size=54)
    y = 210 - len(lines) * size * 1.15 / 2
    for ln in lines:
        f.draw(d, (W / 2, y), ln, "black", size, hex_rgb(cfg.get("video.theme.text")) + (255,), anchor="mt",
               stroke=8, stroke_fill=(0, 0, 0, 255))
        y += size * 1.15
    img.save(path)


def render_short(cfg, wd: Path, sh_index: int, short: dict, script: dict, voice: dict) -> dict:
    W, H = int(cfg.get("shorts.width", 1080)), int(cfg.get("shorts.height", 1920))
    max_s = float(cfg.get("shorts.max_seconds", 58))
    sdir = wd / f"short_{sh_index}"
    sdir.mkdir(exist_ok=True)
    vmap = {s["id"]: s for s in voice["scenes"]}
    hook = short.get("hook_audio")
    hook_d = float(hook["duration"]) if hook else 0.0
    chosen, total = [], hook_d
    for sid in short["scene_ids"]:
        d = vmap[sid]["duration"]
        if total + d > max_s and chosen:
            break
        chosen.append(sid)
        total += d
    total = min(total, max_s)
    seg = sdir / "segment.mp4"
    _concat([wd / "clips" / f"scene_{sid:03d}.mp4" for sid in chosen], seg)
    wavs = ([wd / "audio" / hook["wav"]] if hook else []) + [wd / "audio" / vmap[s]["wav"] for s in chosen]
    nar = sdir / "narration.wav"
    _concat(wavs, nar, copy=False)
    audio = sdir / "mix.m4a"
    mix_audio(cfg, nar, audio, total, seed=sh_index)
    events, t = [], 0.0
    if hook:
        for s in hook["sentences"]:
            events += subtitle_chunks(s["text"], s["start"], s["end"], 4)
        t = hook_d
    for sid in chosen:
        for s in vmap[sid]["sentences"]:
            events += subtitle_chunks(s["text"], t + s["start"], t + s["end"], 4)
        t += vmap[sid]["duration"]
    events = [(a, min(b, total), x) for a, b, x in events if a < total]
    (sdir / "captions.ass").write_text(_ass(cfg, events, W, H), encoding="utf-8")
    _hook_png(cfg, short.get("hook_text", ""), sdir / "hook.png", W)
    fontsdir = _posix_rel(cfg.fonts_dir, sdir)
    fg_h = int(W * 9 / 16)
    fc = (f"[0:v]tpad=start_duration={hook_d:.3f}:start_mode=clone,split=2[a][b];"
          f"[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=30:2,eq=brightness=-0.25[bg];"
          f"[b]scale={W}:{fg_h}[fg];[bg][fg]overlay=0:{int(H * 0.30)}[v1];"
          f"[v1][1:v]overlay=0:{int(H * 0.08)}[v2];"
          f"[v2]ass=captions.ass:fontsdir={fontsdir}:shaping=complex,format=yuv420p[v]")
    out = sdir / "short.mp4"
    run_ffmpeg(["-i", "segment.mp4", "-i", "hook.png", "-i", "mix.m4a", "-filter_complex", fc,
                "-map", "[v]", "-map", "2:a", "-t", f"{total:.3f}", "-r", str(cfg.get('video.fps', 30)),
                *video_encode_args(cfg), "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "short.mp4"],
               cwd=sdir)
    return {"file": str(out.relative_to(wd)), "seconds": round(duration(out), 2), "scene_ids": chosen,
            "hook_text": short.get("hook_text", "")}


def run_shorts(cfg, db, vid: int) -> list[dict]:
    v = db.get_video(vid)
    wd = cfg.path(v["workdir"])
    out = wd / "shorts.json"
    if out.exists():
        return read_json(out)
    script = read_json(wd / "script.json")
    voice = read_json(wd / "voice.json")
    res = []
    for i, sh in enumerate((script.get("shorts") or [])[: int(cfg.get("production.shorts_per_video", 2))], 1):
        try:
            res.append(render_short(cfg, wd, i, sh, script, voice))
            log.info("short %d rendered", i)
        except MediaError as e:
            log.error("short %d failed: %s", i, e)
    write_json(out, res)
    return res


def cleanup_intermediates(wd: Path) -> None:
    for sub in ("visuals", "clips"):
        shutil.rmtree(wd / sub, ignore_errors=True)
    for f in ("video_only.mp4", "video_only.txt", "narration.txt"):
        (wd / f).unlink(missing_ok=True)
    for sdir in wd.glob("short_*"):
        for f in ("segment.mp4", "segment.txt", "narration.txt"):
            (sdir / f).unlink(missing_ok=True)
