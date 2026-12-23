"""Moving clips from still pictures on Kaggle's free GPU (23 Dec, Prasad: smooth motion at no cost).

Flow (runs on GitHub Actions, never on Prasad's computer):
  1. pack(): pictures + jobs.json -> a private Kaggle dataset folder; motion_kernel.py -> a private GPU kernel folder
  2. push_dataset(): new dataset version (created the first time), wait until Kaggle has processed it
  3. push_kernel(): run the kernel on a GPU with internet (model weights come from Hugging Face)
  4. wait() + fetch(): poll until it finishes, download clips/*.mp4 and report.json

Auth: GitHub secrets KAGGLE_USERNAME and KAGGLE_API_TOKEN (Kaggle's new-style API token; the CLI reads the token
from the environment, kaggle >= 1.8.0, pinned to 2.2.6 in the workflows). Nothing secret is written to disk here.
Kaggle needs a phone-verified account for GPU + internet in kernels."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KERNEL_SRC = ROOT / "scripts" / "kaggle" / "motion_kernel.py"
KERNEL_SLUG = "yt-motion"
DATASET_SLUG = "yt-motion-jobs"
CLI = os.environ.get("KAGGLE_BIN", "kaggle")

# per model: clip size and length that fit a 16 GB T4. Sizes are multiples of 32; LTX frames are 8k+1, Wan 4k+1.
DEFAULTS = {
    "ltx": {"long": (768, 448), "short": (448, 768), "frames": 97, "steps": 30, "fps": 24},
    # 23 Dec: 480p first, so the 5B model fits the free T4 with room to spare; go up to 704p once it runs
    "wan": {"long": (832, 480), "short": (480, 832), "frames": 49, "steps": 30, "fps": 24},
}


class KaggleError(RuntimeError):
    pass


def enabled() -> bool:
    return bool(os.environ.get("KAGGLE_API_TOKEN") and os.environ.get("KAGGLE_USERNAME"))


_USER: str | None = None


def token_user() -> str | None:
    """The account the API token belongs to (Kaggle tells the CLI when it checks the token)."""
    try:
        from kaggle.api.kaggle_api_extended import KaggleApi
        api = KaggleApi()
        api.authenticate()
        u = api.config_values.get("username")
        return str(u) if u else None
    except Exception:
        return None


def user(log=None) -> str:
    """Kaggle username for the dataset and kernel ids. 23 Dec: Kaggle answered 403 for every dataset under the
    KAGGLE_USERNAME secret, so the account that owns the token wins; the secret is only the fallback."""
    global _USER
    if _USER:
        return _USER
    env = os.environ.get("KAGGLE_USERNAME", "").strip()
    tok = token_user() if os.environ.get("KAGGLE_API_TOKEN") else None
    if log and tok and env:
        log("Kaggle token account " + ("matches" if tok.lower() == env.lower() else "differs from") +
            " the KAGGLE_USERNAME secret; using the token's account")
    if log and os.environ.get("KAGGLE_API_TOKEN") and not tok:
        log("Kaggle did not confirm the API token's account (token not accepted?)")
    _USER = tok or env
    if not _USER:
        raise KaggleError("no Kaggle username: the API token was not accepted and KAGGLE_USERNAME is not set")
    return _USER


def job(name: str, image: str, prompt: str, model: str = "ltx", vertical: bool = False, **over) -> dict:
    d = DEFAULTS[model]
    w, h = d["short" if vertical else "long"]
    j = {"name": re.sub(r"[^a-zA-Z0-9_-]+", "_", name)[:60], "image": image, "prompt": prompt, "model": model,
         "width": w, "height": h, "frames": d["frames"], "steps": d["steps"], "fps": d["fps"], "seed": 7}
    j.update(over)
    return j


def pack(jobs: list[dict], pictures: dict[str, Path], workdir: Path, fps_out: int = 30,
         max_clip_minutes: float = 25) -> tuple[Path, Path]:
    """pictures: file name used in jobs -> local path. Returns (dataset folder, kernel folder)."""
    workdir = Path(workdir)
    ds, kd = workdir / "dataset", workdir / "kernel"
    for d in (ds, kd):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
    missing = [j["image"] for j in jobs if j["image"] not in pictures]
    if missing:
        raise KaggleError(f"no picture for {missing}")
    for name, src in pictures.items():
        shutil.copyfile(src, ds / name)
    (ds / "jobs.json").write_text(json.dumps({"jobs": jobs, "fps_out": fps_out,
                                              "max_clip_minutes": max_clip_minutes}, indent=1))
    (ds / "dataset-metadata.json").write_text(json.dumps({
        "title": "yt motion jobs", "id": f"{user()}/{DATASET_SLUG}", "licenses": [{"name": "CC0-1.0"}]}))
    shutil.copyfile(KERNEL_SRC, kd / "motion_kernel.py")
    (kd / "kernel-metadata.json").write_text(json.dumps(kernel_metadata(), indent=1))
    return ds, kd


def kernel_metadata(accelerator: str = "NvidiaTeslaT4") -> dict:
    return {"id": f"{user()}/{KERNEL_SLUG}", "title": KERNEL_SLUG, "code_file": "motion_kernel.py",
            "language": "python", "kernel_type": "script", "is_private": "true", "enable_gpu": "true",
            "enable_internet": "true", "machine_shape": accelerator,
            "dataset_sources": [f"{user()}/{DATASET_SLUG}"], "competition_sources": [], "kernel_sources": [],
            "model_sources": []}


def _kaggle(*args, check: bool = True, timeout: int = 900) -> str:
    p = subprocess.run([CLI, *args], capture_output=True, text=True, timeout=timeout)
    out = (p.stdout or "") + (p.stderr or "")
    if check and p.returncode != 0:
        raise KaggleError(f"kaggle {' '.join(args[:2])} failed: {out.strip()[-600:]}")
    return out


def parse_status(text: str) -> str:
    """'user/slug has status "KernelWorkerStatus.COMPLETE"' (and older/newer spellings) -> complete/error/..."""
    t = text.lower()
    for word, state in (("cancel", "cancelled"), ("error", "error"), ("fail", "error"), ("complete", "complete"),
                        ("running", "running"), ("queued", "queued"), ("ready", "ready")):
        if word in t:
            return state
    return "unknown"


def push_dataset(ds: Path, wait_s: int = 900, log=print) -> None:
    ref = f"{user()}/{DATASET_SLUG}"
    out2 = ""
    out = _kaggle("datasets", "version", "-p", str(ds), "-m", f"jobs {time.strftime('%F %T')}", "-r", "skip",
                  check=False)
    # a dataset that doesn't exist yet answers 403 (not 404) to a new version: then create it
    refused = re.compile(r"40[134]|forbidden|don't have access|not found|error", re.I)
    if refused.search(out) or not re.search(r"successful|version created", out, re.I):
        log(f"new dataset version not accepted ({out.strip()[-160:]}); creating the private Kaggle dataset")
        out2 = _kaggle("datasets", "create", "-p", str(ds), "-r", "skip", check=False)
        if refused.search(out2):
            raise KaggleError(f"dataset upload failed: version: {out.strip()[-300:]} / create: {out2.strip()[-300:]}")
    log(f"dataset upload: {(out2 or out).strip()[-200:]}")
    t, errors = time.time(), 0
    while time.time() - t < wait_s:
        raw = _kaggle("datasets", "status", ref, check=False).strip()
        st = raw.lower().split()[-1].strip('".') if raw else ""
        log(f"dataset status: {raw[-160:]}")
        if re.search(r"don't have access|403|forbidden", raw, re.I):
            errors += 2                      # the dataset isn't there: give up after a minute, not 15
        if st in ("ready", "complete"):
            return
        if st == "error":
            errors += 1                      # right after a create the status can briefly read as an error
        if errors >= 6:
            raise KaggleError(f"Kaggle could not process the dataset: {raw[-300:]}")
        time.sleep(20)
    raise KaggleError("dataset still processing after %ds" % wait_s)


def push_kernel(kd: Path, accelerator: str = "NvidiaTeslaT4", timeout_s: int = 3 * 3600, log=print) -> str:
    meta = json.loads((kd / "kernel-metadata.json").read_text())
    meta["machine_shape"] = accelerator
    (kd / "kernel-metadata.json").write_text(json.dumps(meta, indent=1))
    out = _kaggle("kernels", "push", "-p", str(kd), "--accelerator", accelerator, "-t", str(int(timeout_s)))
    log(f"kernel push: {out.strip()[-300:]}")
    if re.search(r"error|invalid|not allowed|verify", out, re.I) and "successfully" not in out.lower():
        raise KaggleError(f"kernel push: {out.strip()[-600:]}")
    return meta["id"]


def wait(kernel_id: str, max_wait_s: int = 4 * 3600, poll_s: int = 60, log=print) -> str:
    t, last = time.time(), ""
    time.sleep(20)
    while time.time() - t < max_wait_s:
        st = parse_status(_kaggle("kernels", "status", kernel_id, check=False))
        if st != last:
            log(f"kaggle kernel {kernel_id}: {st} after {int(time.time() - t)}s")
            last = st
        if st in ("complete", "error", "cancelled"):
            return st
        time.sleep(poll_s)
    return "timeout"


def fetch(kernel_id: str, outdir: Path) -> dict:
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    try:
        _kaggle("kernels", "output", kernel_id, "-p", str(outdir), "-o", timeout=1800)
    except KaggleError as e:                 # a crashed kernel can have no output to list
        (outdir / "fetch-error.txt").write_text(str(e))
        return {"fetch_error": str(e)[-300:]}
    rep = next(iter(outdir.rglob("report.json")), None)
    return json.loads(rep.read_text()) if rep else {}


def run(jobs: list[dict], pictures: dict[str, Path], workdir: Path, outdir: Path, accelerator: str = "NvidiaTeslaT4",
        timeout_s: int = 3 * 3600, log=print, **pack_kw) -> dict:
    if not enabled():
        raise KaggleError("KAGGLE_USERNAME / KAGGLE_API_TOKEN not set")
    user(log)
    ds, kd = pack(jobs, pictures, workdir, **pack_kw)
    push_dataset(ds, log=log)
    kid = push_kernel(kd, accelerator, timeout_s, log=log)
    st = wait(kid, max_wait_s=timeout_s + 1800, log=log)
    rep = fetch(kid, outdir)
    rep["status"] = st
    return rep


def summary(rep: dict) -> list[str]:
    """Plain lines for the test report: seconds per clip and what a week of free GPU time buys."""
    lines = [f"status: {rep.get('status')}", f"gpus: {rep.get('info', {}).get('gpus')}",
             f"total kernel time: {rep.get('info', {}).get('total_s')} s"]
    per: dict[str, list[float]] = {}
    for c in rep.get("clips", []):
        if c.get("gen_s"):
            per.setdefault(c["model"], []).append(c["gen_s"] / max(c.get("video_s") or 1, 0.1))
            lines.append(f"{c['name']} [{c['model']} {c['width']}x{c['height']}]: {c['gen_s']} s for "
                         f"{c['video_s']} s of video, peak {c.get('peak_gb')} GB")
        else:
            lines.append(f"{c.get('name')} [{c.get('model')}]: {c.get('error') or c.get('skipped')}")
    for m, xs in per.items():
        s_per_video_s = sum(xs) / len(xs)
        week = 30 * 3600 * 0.9 / s_per_video_s           # 30 GPU h, 10% kept for model loading
        lines.append(f"{m}: {s_per_video_s:.0f} GPU s per second of moving video -> about {week / 60:.0f} minutes "
                     f"of moving video a week, {week / 60 / 6:.1f} minutes per long video (6 a week)")
    return lines
