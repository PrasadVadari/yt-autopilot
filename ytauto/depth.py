"""2.5D movie camera (Prasad 15 Dec: one picture for 10 s is boring; he wants it to feel like a movie).

Depth Anything V2 Small (Apache-2.0, ONNX, runs on the CPU in ~1 s) guesses how near every pixel is. The cinema
engine then moves near things (people) a little more than far things (walls, sky) while the camera moves: the
picture gets depth like a real camera shot. Free, no GPU. Any failure = no depth = the normal flat camera."""
from __future__ import annotations

import logging
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger("ytauto.depth")

URL = "https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model.onnx"
MODEL = Path("models/depth_anything_v2_small.onnx")
SIZE = 518                                   # model input (multiple of 14)
_sess = None
_broken = ""          # 16 Dec: one failed download = no depth for the whole run (never retry 100 times)


def _session():
    global _sess, _broken
    if _broken:
        raise RuntimeError(f"depth model unavailable: {_broken}")
    if _sess is None:
        try:
            import onnxruntime as ort
            if not MODEL.exists():
                import requests
                MODEL.parent.mkdir(parents=True, exist_ok=True)
                r = requests.get(URL, timeout=(20, 180))
                r.raise_for_status()
                tmp = MODEL.with_suffix(".part")
                tmp.write_bytes(r.content)
                tmp.rename(MODEL)
            _sess = ort.InferenceSession(str(MODEL), providers=["CPUExecutionProvider"])
        except Exception as e:
            _broken = str(e)[:200]
            raise
    return _sess


def depth_path(img: Path) -> Path:
    img = Path(img)
    return img.with_name(img.stem + "_depth.png")


def normalize(raw: np.ndarray) -> np.ndarray:
    """Raw model output (bigger = nearer) -> 0..1, robust to a few extreme pixels, smoothed so edges don't tear."""
    lo, hi = np.percentile(raw, 2), np.percentile(raw, 98)
    d = np.clip((raw - lo) / max(1e-6, hi - lo), 0, 1).astype(np.float32)
    return cv2.GaussianBlur(d, (0, 0), 3)


def estimate(img: Path) -> Path | None:
    """Writes <picture>_depth.png (8-bit, picture size) once; returns its path or None."""
    img = Path(img)
    out = depth_path(img)
    if out.exists():
        return out
    try:
        im = cv2.cvtColor(cv2.imread(str(img), cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
        x = cv2.resize(im, (SIZE, SIZE), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
        x = (x - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
        x = x.transpose(2, 0, 1)[None]
        s = _session()
        raw = s.run(None, {s.get_inputs()[0].name: x})[0].reshape(SIZE, SIZE)
        d = normalize(raw)
        d = cv2.resize(d, (im.shape[1], im.shape[0]), interpolation=cv2.INTER_CUBIC)
        # 15 Dec test: hard edges made people's outlines smear. Grow the near areas a little and soften them,
        # so the stretch happens in the plain background just outside the person, not on the person
        w = im.shape[1]
        k = max(3, int(w * 0.02)) | 1
        d = cv2.GaussianBlur(cv2.dilate(d, np.ones((k, k), np.uint8)), (0, 0), max(1.0, w * 0.009))
        cv2.imwrite(str(out), np.clip(d * 255, 0, 255).astype(np.uint8))
        return out
    except Exception as e:  # never stop a video for this
        log.warning("depth: %s: %s", img.name, e)
        return None


def estimate_all(paths, log_=None) -> int:
    n = 0
    for p in dict.fromkeys(str(p) for p in paths if p):
        if estimate(Path(p)):
            n += 1
    (log_ or log).info("depth: %d pictures got a depth map (2.5D camera)", n)
    return n
