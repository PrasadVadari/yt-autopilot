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


def _motion_filter(motion: str, W: int, H: int, dur: float) -> str:
    """Slow camera move so no shot is ever a frozen frame (style v2)."""
    D = max(dur, 0.5)
    cover = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"
    if motion == "zoom_out":
        return f"{cover},scale=w='{W}*(1.12-0.12*t/{D:.3f})':h=-2:eval=frame,crop={W}:{H}"
    if motion in ("pan_left", "pan_right"):
        x = f"(iw-{W})*t/{D:.3f}" if motion == "pan_right" else f"(iw-{W})*(1-t/{D:.3f})"
        return f"scale={int(W * 1.15)}:{int(H * 1.15)}:force_original_aspect_ratio=increase,crop={W}:{H}:x='{x}':y='(ih-{H})/2'"
    if motion == "push":
        return f"scale={W}:{H},scale=w='{W}*(1+0.035*t/{D:.3f})':h=-2:eval=frame,crop={W}:{H}"
    return f"{cover},scale=w='{W}*(1+0.12*t/{D:.3f})':h=-2:eval=frame,crop={W}:{H}"


def render_beat_clip(cfg, wd: Path, b: dict, out: Path, W: int, H: int, fps: int) -> None:
    dur = float(b["duration"])
    bdir = wd / b["dir"]
    enc = video_encode_args(cfg)
    if b.get("mode") == "image":
        mf = _motion_filter(b.get("motion", "zoom_in"), W, H, dur)
        inputs = ["-loop", "1", "-framerate", str(fps), "-t", f"{dur:.3f}", "-i", str(b["image"])]
        if b.get("overlay"):
            inputs += ["-i", str(bdir / b["overlay"])]
            fc = f"[0:v]{mf},setsar=1,eq=contrast=1.04:saturation=1.05[base];[base][1:v]overlay=0:0,format=yuv420p[v]"
        else:
            fc = f"[0:v]{mf},setsar=1,eq=contrast=1.04:saturation=1.05,format=yuv420p[v]"
        run_ffmpeg([*inputs, "-filter_complex", fc, "-map", "[v]", "-t", f"{dur:.3f}", "-an", "-r", str(fps),
                    *enc, str(out.resolve())])
        return
    lst = bdir / "frames.txt"
    lines = []
    for fr in b["frames"]:
        lines += [f"file '{fr['file']}'", f"duration {max(fr['sec'], 1 / fps):.4f}"]
    lines.append(f"file '{b['frames'][-1]['file']}'")
    lst.write_text("\n".join(lines) + "\n", encoding="utf-8")
    vf = (f"fps={fps},scale={W}:{H},setsar=1,tpad=stop_mode=clone:stop_duration=3,"
          f"{_motion_filter(b.get('motion', 'push'), W, H, dur)},format=yuv420p")
    run_ffmpeg(["-f", "concat", "-safe", "0", "-i", "frames.txt", "-vf", vf, "-t", f"{dur:.3f}", "-an",
                "-r", str(fps), *enc, str(out.resolve())], cwd=bdir)


def render_scene(cfg, wd: Path, entry: dict, out: Path, W: int, H: int, fps: int) -> None:
    dur = float(entry["duration"])
    sdir = wd / entry["dir"]
    enc = video_encode_args(cfg)
    if entry.get("mode") == "clip":  # pre-rendered (whiteboard) scene
        shutil.copy(wd / entry["clip"], out)
        return
    if entry.get("mode") == "beats":
        parts = []
        for i, b in enumerate(entry["beats"], 1):
            part = out.with_name(f"{out.stem}_b{i:02d}.mp4")
            if not part.exists():
                render_beat_clip(cfg, wd, b, part, W, H, fps)
            parts.append(part)
        _concat(parts, out)
        return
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
    real = [p for p in files if not p.name.startswith("_gen")]
    files = real or files  # a generated pad is used only when no real track exists
    if not files or float(cfg.get("video.music_volume", 0)) <= 0:
        return None
    return random.Random(seed).choice(files)


def mix_audio(cfg, narration: Path, out: Path, total: float, seed: int, sfx: Path | None = None) -> None:
    voice_chain = "highpass=f=70,lowpass=f=12000,acompressor=threshold=-20dB:ratio=3:attack=5:release=120:makeup=2"
    music = pick_music(cfg, seed)
    fx_vol = float(cfg.get("video.sfx_volume", 0.45))
    inputs = ["-i", str(narration)]
    if music:
        inputs += ["-stream_loop", "-1", "-i", str(music)]
    if sfx:
        inputs += ["-i", str(sfx)]
    fx_idx = 2 if music else 1
    if music:
        vol = float(cfg.get("video.music_volume", 0.07))
        fc = (f"[0:a]{voice_chain},asplit=2[vo][sc];"
              f"[1:a]volume={vol},afade=t=in:d=2,afade=t=out:st={max(0, total - 3):.2f}:d=3[mu];"
              f"[mu][sc]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=400[duck];")
        if sfx:
            fc += (f"[{fx_idx}:a]aresample=48000,volume={fx_vol}[fx];"
                   f"[vo][duck][fx]amix=inputs=3:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[a]")
        else:
            fc += "[vo][duck]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[a]"
    elif sfx:
        fc = (f"[0:a]{voice_chain}[vo];[{fx_idx}:a]aresample=48000,volume={fx_vol}[fx];"
              f"[vo][fx]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[a]")
    else:
        run_ffmpeg(["-i", str(narration), "-af", f"{voice_chain},loudnorm=I=-14:TP=-1.5:LRA=11",
                    "-ar", "48000", "-c:a", "aac", "-b:a", "192k", str(out)])
        return
    run_ffmpeg([*inputs, "-filter_complex", fc, "-map", "[a]", "-t", f"{total:.3f}", "-ar", "48000",
                "-c:a", "aac", "-b:a", "192k", str(out)])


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


ASS_HEAD = """[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Kar,Noto Sans Devanagari,{size},&H00FFFFFF,&H00A0A0A0,&H00101010,&H78000000,1,0,0,0,100,100,0,0,1,4,1,2,160,160,{margin},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _ts(x: float) -> str:
    cs = int(round(max(0.0, x) * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    sec, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{sec:02d}.{cs:02d}"


def build_karaoke_ass(cfg, script: dict, voice: dict, W: int, H: int, max_words: int = 6) -> str:
    """Burned captions: words light up as they are spoken; emphasis words in the accent colour."""
    accent = str(cfg.get("video.theme.accent", "#F5B83D")).lstrip("#")
    acc_bgr = f"&H00{accent[4:6]}{accent[2:4]}{accent[0:2]}&"
    emph_by_scene = {sc.get("id"): {str(w).strip("।?!,. ") for w in (sc.get("emphasis") or [])}
                     for sc in script.get("scenes", [])}
    lines, offset = [], 0.0
    for sc in voice["scenes"]:
        emph = emph_by_scene.get(sc.get("id"), set())
        for snt in sc["sentences"]:
            for a, b, chunk in subtitle_chunks(snt["text"], offset + snt["start"], offset + snt["end"], max_words):
                words = chunk.split()
                total_chars = sum(len(w) for w in words) or 1
                span = max(0.2, b - a)
                parts = []
                for w in words:
                    k = max(1, int(round(span * 100 * len(w) / total_chars)))
                    clean = w.strip("।?!,. ")
                    hit = clean in emph or any(e and e in clean for e in emph if len(e) > 2)
                    parts.append(("{\\kf%d\\1c%s}" % (k, acc_bgr) if hit else "{\\kf%d}" % k) + w +
                                 ("{\\1c&H00FFFFFF&}" if hit else ""))
                lines.append(f"Dialogue: 0,{_ts(a)},{_ts(b)},Kar,,0,0,0,,{' '.join(parts)}")
        offset += sc["duration"]
    head = ASS_HEAD.format(W=W, H=H, size=int(cfg.get("video.caption_size", 64)), margin=int(cfg.get("video.caption_margin", 56)))
    return head + "\n".join(lines) + "\n"


PLAIN_HEAD = """[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Noto Sans Devanagari,{size},&H00222222,&H00222222,&H00FFFFFF,&H00FFFFFF,1,0,0,0,100,100,0,0,1,5,0,2,160,160,{margin},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def build_plain_ass(cfg, voice: dict, W: int, H: int, max_words: int = 7) -> str:
    """Normal captions (Prasad, 5 Dec): whole phrase at once, dark text with a white outline for the whiteboard."""
    lines, offset = [], 0.0
    for sc in voice["scenes"]:
        for snt in sc["sentences"]:
            for a, b, chunk in subtitle_chunks(snt["text"], offset + snt["start"], offset + snt["end"], max_words):
                lines.append(f"Dialogue: 0,{_ts(a)},{_ts(b)},Cap,,0,0,0,,{chunk}")
        offset += sc["duration"]
    head = PLAIN_HEAD.format(W=W, H=H, size=int(cfg.get("video.caption_size", 60)), margin=int(cfg.get("video.caption_margin", 40)))
    return head + "\n".join(lines) + "\n"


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
    if str(cfg.get("production.style", "v1")) in ("v2", "v3"):
        from ..music_synth import ensure_music
        ensure_music(cfg)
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
    sfx = None
    if cfg.get("video.sfx", True) and all(e.get("mode") == "clip" for e in visuals["scenes"]):
        from .. import sfx as sfxmod
        try:
            sfx = sfxmod.build_track([(wd / e["clip"], float(e["duration"])) for e in visuals["scenes"]], total,
                                     wd / "sfx.wav")
        except Exception as e:  # sound effects are a bonus; never lose a video over them
            log.warning("sound effects skipped: %s", e)
            sfx = None
    mix_audio(cfg, narration, audio, total, seed=vid, sfx=sfx)
    final = wd / "final.mp4"
    style = str(cfg.get("production.style", "v1"))
    if style in ("v2", "v3") and cfg.get("video.burn_captions", True):
        ass = build_plain_ass(cfg, voice, W, H) if style == "v3" else build_karaoke_ass(cfg, script, voice, W, H)
        (wd / "karaoke.ass").write_text(ass, encoding="utf-8")
        fontsdir = _posix_rel(cfg.fonts_dir, wd)
        run_ffmpeg(["-i", "video_only.mp4", "-i", "mix.m4a", "-filter_complex",
                    f"[0:v]ass=karaoke.ass:fontsdir={fontsdir}:shaping=complex,format=yuv420p[v]", "-map", "[v]", "-map", "1:a",
                    *video_encode_args(cfg), "-c:a", "copy", "-t", f"{total:.3f}", "-movflags", "+faststart",
                    "final.mp4"], cwd=wd)
    else:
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


def _hook_picture(scenes: dict, chosen: list) -> str | None:
    """A striking AI picture for the Short's hook: the first picture of the second chosen scene (so the hook and
    the first scene do not sit on the same picture), else any other picture of the Short."""
    pics = []
    for sid in chosen:
        for b in scenes[sid].get("beats") or []:
            img = b.get("img") if isinstance(b, dict) and b.get("type") == "scene" else None
            if img and Path(img).exists() and img not in pics:
                pics.append(img)
    if not pics:
        return None
    first = next((b.get("img") for b in scenes[chosen[0]].get("beats") or []
                  if isinstance(b, dict) and b.get("type") == "scene" and b.get("img")), None) if chosen else None
    return next((p for p in pics if p != first), pics[0])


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


def _paper_colour(video: Path) -> str:
    """Board background as it looks after encoding (a fixed RGB value shows a visible seam around the board)."""
    from ..whiteboard import BG
    png = video.with_name("paper.png")
    try:
        run_ffmpeg(["-i", str(video), "-frames:v", "1", "-vf", "crop=8:8:4:4", str(png)])
        with Image.open(png) as im:
            r, g, b = im.convert("RGB").getpixel((4, 4))
        return "0x%02X%02X%02X" % (r, g, b)
    except Exception:
        return "0x%02X%02X%02X" % tuple(BG[:3])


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
    visual = str(cfg.get("production.visual", "board"))
    motion_short = visual in ("motion", "cinema")
    sfx_track = None
    hook_pic = None
    if motion_short:
        # the Short is drawn natively in 9:16 (not a crop of the long video): a hook headline, then the scenes
        from .. import motion, whiteboard
        from .. import sfx as sfxmod
        scenes = {sc["id"]: sc for sc in script["scenes"]}
        theme = str(cfg.get("look.theme", "paper"))
        parts = []
        renderer = motion
        if visual == "cinema":
            from .. import aiart, cinema
            aiart.make_shots(cfg, script, wd, attach_only=True)  # pictures of the long video
            renderer = cinema
        hook_pic = _hook_picture(scenes, chosen) if visual == "cinema" else None
        if hook_d > 0 and hook_pic:
            # 23 Dec (Prasad): the Short opened on a plain gradient. Now the hook plays over an AI picture with a
            # camera move; the headline (hook.png) is laid on top in the final step.
            hp = sdir / "v_hook.mp4"
            cinema.render_scene_clip(cfg.fonts_dir, theme, [{"at": 0, "type": "scene", "img": hook_pic, "scene": "hook",
                                                             "camera": "push-in", "char": False}],
                                     [(0.0, hook_d)], hook_d, hp, fps=int(cfg.get("video.fps", 30)),
                                     encode_args=video_encode_args(cfg), size=(W, H), seed=99)
            parts.append((hp, hook_d))
        elif hook_d > 0:
            hp = sdir / "v_hook.mp4"
            motion.render_scene_clip(cfg.fonts_dir, theme, [{"at": 0, "type": "headline",
                                     "text": short.get("hook_narration") or short.get("hook_text", ""),
                                     "highlight": ""}], [(0.0, hook_d)], hook_d, hp, fps=int(cfg.get("video.fps", 30)),
                                     encode_args=video_encode_args(cfg), size=(W, H), seed=99)
            parts.append((hp, hook_d))
        for sid in chosen:
            sv = vmap[sid]
            vp = sdir / f"v_scene_{sid:03d}.mp4"
            renderer.render_scene_clip(cfg.fonts_dir, theme, scenes[sid].get("beats") or [], whiteboard.sentence_times(sv),
                                     float(sv["duration"]), vp, fps=int(cfg.get("video.fps", 30)),
                                     encode_args=video_encode_args(cfg), sent_texts=whiteboard.sentence_texts(sv), words=sv.get("words"),
                                     size=(W, H), seed=sid)
            parts.append((vp, float(sv["duration"])))
        _concat([p_ for p_, _ in parts], seg)
        if cfg.get("video.sfx", True):
            try:
                sfx_track = sfxmod.build_track(parts, total, sdir / "sfx.wav")
            except Exception as e:
                log.warning("short sound effects skipped: %s", e)
    else:
        _concat([wd / "clips" / f"scene_{sid:03d}.mp4" for sid in chosen], seg)
    wavs = ([wd / "audio" / hook["wav"]] if hook else []) + [wd / "audio" / vmap[s]["wav"] for s in chosen]
    nar = sdir / "narration.wav"
    _concat(wavs, nar, copy=False)
    audio = sdir / "mix.m4a"
    mix_audio(cfg, nar, audio, total, seed=sh_index, sfx=sfx_track)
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
    # caption file for YouTube's CC track (uploaded with the Short)
    (sdir / "captions.srt").write_text("\n".join(f"{i}\n{fmt_ts(a)} --> {fmt_ts(b)}\n{x}\n"
                                                 for i, (a, b, x) in enumerate(events, 1)), encoding="utf-8")
    burn = bool(cfg.get("shorts.burn_captions", True))
    _hook_png(cfg, short.get("hook_text", ""), sdir / "hook.png", W)
    fontsdir = _posix_rel(cfg.fonts_dir, sdir)
    fg_h = int(W * 9 / 16)
    if motion_short:
        head = (f"[0:v][1:v]overlay=0:{int(H * 0.08)}:enable='between(t,0,{hook_d:.3f})',format=yuv420p[v2];"
                if hook_d > 0 and hook_pic else "[0:v]format=yuv420p[v2];")
        fc = head + (f"[v2]ass=captions.ass:fontsdir={fontsdir}:shaping=complex,format=yuv420p[v]"
                     if burn else "[v2]null[v]")
    elif str(cfg.get("production.style", "v1")) == "v3":
        # whiteboard: no blurred copy; crop the drawing area (slots sit at x 400-1520 of 1920) and put it large
        # on the same paper colour, so a phone screen shows big drawings instead of a small strip
        cw = 1480
        fg_h = int(round(1080 * W / cw / 2) * 2)
        paper = _paper_colour(seg)
        fc = (f"color=c={paper}:s={W}x{H}:r={cfg.get('video.fps', 30)}[bg];"
              f"[0:v]tpad=start_duration={hook_d:.3f}:start_mode=clone,crop={cw}:1080:{(1920 - cw) // 2}:0,"
              f"scale={W}:{fg_h}[fg];[bg][fg]overlay=0:{int(H * 0.27)}:shortest=1[v1];"
              f"[v1][1:v]overlay=0:{int(H * 0.06)}[v2];"
              + (f"[v2]ass=captions.ass:fontsdir={fontsdir}:shaping=complex,format=yuv420p[v]" if burn
                 else "[v2]format=yuv420p[v]"))
    else:
        fc = (f"[0:v]tpad=start_duration={hook_d:.3f}:start_mode=clone,split=2[a][b];"
              f"[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=30:2,eq=brightness=-0.25[bg];"
              f"[b]scale={W}:{fg_h}[fg];[bg][fg]overlay=0:{int(H * 0.30)}[v1];"
              f"[v1][1:v]overlay=0:{int(H * 0.08)}[v2];"
              + (f"[v2]ass=captions.ass:fontsdir={fontsdir}:shaping=complex,format=yuv420p[v]" if burn
                 else "[v2]format=yuv420p[v]"))
    out = sdir / "short.mp4"
    run_ffmpeg(["-i", "segment.mp4", "-i", "hook.png", "-i", "mix.m4a", "-filter_complex", fc,
                "-map", "[v]", "-map", "2:a", "-t", f"{total:.3f}", "-r", str(cfg.get('video.fps', 30)),
                *video_encode_args(cfg), "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "short.mp4"],
               cwd=sdir)
    res = {"file": str(out.relative_to(wd)), "seconds": round(duration(out), 2), "scene_ids": chosen,
           "hook_text": short.get("hook_text", "")}
    engine = str(cfg.get("shorts.engine", "classic"))
    if visual == "cinema" and (engine == "hyperframes" or cfg.get("shorts.hf_shadow", False)):
        res.update(_hyperframes_short(cfg, sdir, short, script, voice, chosen, hook_d, total, use=engine == "hyperframes"))
    return res


def _hyperframes_short(cfg, sdir: Path, short: dict, script: dict, voice: dict, chosen: list, hook_d: float,
                       total: float, use: bool) -> dict:
    """22 Dec: the same Short drawn by HyperFrames (ytauto/hf_short.py), with the classic audio mix.
    use=False (shadow): saved as short_hf.mp4 for review only. use=True: it becomes short.mp4 and the classic one
    is kept as short_classic.mp4. Any failure keeps the classic Short."""
    from .. import hf_short
    try:
        folder = hf_short.build(cfg, sdir, short, script, voice, chosen, hook_d, total)
        silent = sdir / "hf_silent.mp4"
        secs = hf_short.render(folder, silent)
        hf = sdir / "short_hf.mp4"
        run_ffmpeg(["-i", "hf_silent.mp4", "-i", "mix.m4a", "-map", "0:v", "-map", "1:a", "-t", f"{total:.3f}",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "short_hf.mp4"], cwd=sdir)
        if abs(duration(hf) - total) > 1.0:
            raise hf_short.HFError(f"length {duration(hf):.1f}s, expected {total:.1f}s")
        silent.unlink(missing_ok=True)
        log.info("hyperframes short rendered in %.0fs", secs)
        if use:
            shutil.move(str(sdir / "short.mp4"), str(sdir / "short_classic.mp4"))
            shutil.copy(hf, sdir / "short.mp4")
        return {"hyperframes": "used" if use else "shadow", "hf_seconds": round(secs)}
    except Exception as e:  # noqa: BLE001 - never lose a Short over the new renderer
        log.warning("hyperframes short failed, classic Short kept: %s", e)
        return {"hyperframes": f"failed: {str(e)[:200]}"}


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
