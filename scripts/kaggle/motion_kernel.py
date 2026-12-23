"""Runs on a Kaggle GPU (free, about 30 GPU hours a week): turns our still pictures into short MOVING clips.

23 Dec (Prasad: "I want smoother video at free of cost", the characters should move like in the Past Pilot
reference). The GitHub job packs pictures + jobs.json into a private Kaggle dataset and pushes this script as a
private GPU kernel; when it finishes, the job downloads /kaggle/working (clips/*.mp4 + report.json).

jobs.json: {"jobs": [{"name", "image", "prompt", "model": "ltx"|"wan", "width", "height", "frames", "steps",
                      "fps", "seed"}], "fps_out": 30, "max_clip_minutes": 25}
Every clip is also smoothed to fps_out with motion interpolation (ffmpeg minterpolate), so 24 fps model output
plays as smooth 30 fps video. Each model and clip is timed; a model whose clip runs past max_clip_minutes is
skipped for the rest of the run (the report says so), so one slow model can't eat the week's GPU hours."""
import glob
import json
import os
import subprocess
import sys
import time
import traceback

os.environ.setdefault("HF_HOME", "/tmp/hf")
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
OUT = "/kaggle/working" if os.path.isdir("/kaggle/working") else os.path.abspath("motion-out")
CLIPS = os.path.join(OUT, "clips")
os.makedirs(CLIPS, exist_ok=True)

MODELS = {
    "ltx": "Lightricks/LTX-Video",                       # 2B, fast; image-to-video
    "wan": "Wan-AI/Wan2.2-TI2V-5B-Diffusers",            # 5B, Apache 2.0, better motion, slower
}
NEG = ("worst quality, inconsistent motion, blurry, jittery, distorted, deformed face, extra fingers, morphing, "
       "flicker, text, letters, watermark")
T_START = time.time()


def pip():
    t = time.time()
    import socket
    try:
        socket.gethostbyname("pypi.org")
    except OSError:
        raise SystemExit("NO_INTERNET: this Kaggle kernel has no internet. Kaggle turns on internet (and GPUs) "
                         "for kernels only after the account's phone number is verified in Kaggle's settings.")
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "diffusers==0.35.2", "accelerate>=1.2",
                    "transformers>=4.52,<4.58", "sentencepiece", "ftfy", "imageio", "imageio-ffmpeg"], check=True)
    return round(time.time() - t, 1)


def find_jobs():
    for p in glob.glob("/kaggle/input/**/jobs.json", recursive=True) + glob.glob("jobs.json"):
        return p
    raise SystemExit("jobs.json not found under /kaggle/input")


def fit(img, w, h):
    """Crop to the clip's aspect, then resize (no stretching)."""
    from PIL import Image
    iw, ih = img.size
    if iw / ih > w / h:
        nw = int(ih * w / h)
        img = img.crop(((iw - nw) // 2, 0, (iw - nw) // 2 + nw, ih))
    else:
        nh = int(iw * h / w)
        img = img.crop((0, (ih - nh) // 2, iw, (ih - nh) // 2 + nh))
    return img.resize((w, h), Image.LANCZOS)


def smooth(src, dst, fps):
    import imageio_ffmpeg
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    vf = f"minterpolate=fps={fps}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1"
    subprocess.run([ff, "-y", "-loglevel", "error", "-i", src, "-vf", vf, "-c:v", "libx264", "-crf", "17",
                    "-pix_fmt", "yuv420p", dst], check=True)


def load(model, dtype):
    import torch
    t = time.time()
    if model == "ltx":
        from diffusers import LTXImageToVideoPipeline
        pipe = LTXImageToVideoPipeline.from_pretrained(MODELS["ltx"], torch_dtype=dtype)
        pipe.enable_model_cpu_offload()
        pipe.vae.enable_tiling()
    elif model == "wan":
        from diffusers import AutoencoderKLWan, WanImageToVideoPipeline
        from transformers import UMT5EncoderModel
        vae = AutoencoderKLWan.from_pretrained(MODELS["wan"], subfolder="vae", torch_dtype=torch.float32)
        # 23 Dec: the text encoder (about 13 GB in 16-bit) filled a whole 16 GB T4 by itself, so it stays in the
        # machine's memory and encodes each prompt on the CPU (bf16, a few seconds); the video model and VAE get
        # the first GPU to themselves.
        te = UMT5EncoderModel.from_pretrained(MODELS["wan"], subfolder="text_encoder", torch_dtype=torch.bfloat16)
        pipe = WanImageToVideoPipeline.from_pretrained(MODELS["wan"], vae=vae, text_encoder=te, torch_dtype=dtype)
        # no VAE tiling: Wan 2.2's VAE works on patches and its tiled path fails (23 Dec, third try)
        pipe.text_encoder = None
        pipe._te = te
        pipe.transformer.to("cuda:0")
        pipe.vae.to("cuda:0")
    else:
        raise ValueError(f"unknown model {model}")
    return pipe, round(time.time() - t, 1)


def wan_decode(pipe, latents):
    """Decode Wan latents with the video model parked in CPU memory, so the VAE has the GPU's room."""
    import torch
    pipe.transformer.to("cpu")
    torch.cuda.empty_cache()
    try:
        vae = pipe.vae
        latents = latents.to(vae.device, vae.dtype)
        mean = torch.tensor(vae.config.latents_mean).view(1, vae.config.z_dim, 1, 1, 1).to(latents)
        std = 1.0 / torch.tensor(vae.config.latents_std).view(1, vae.config.z_dim, 1, 1, 1).to(latents)
        with torch.no_grad():
            video = vae.decode(latents / std + mean, return_dict=False)[0]
        return pipe.video_processor.postprocess_video(video, output_type="np")[0]
    finally:
        torch.cuda.empty_cache()
        pipe.transformer.to("cuda:0")


def make(pipe, model, job, dtype):
    import torch
    from diffusers.utils import export_to_video
    from PIL import Image
    w, h = int(job["width"]), int(job["height"])
    img = fit(Image.open(job["path"]).convert("RGB"), w, h)
    gen = torch.Generator("cuda").manual_seed(int(job.get("seed", 7)))
    kw = dict(image=img, prompt=job["prompt"], negative_prompt=NEG, width=w, height=h,
              num_frames=int(job["frames"]), num_inference_steps=int(job["steps"]), generator=gen)
    kw["guidance_scale"] = float(job.get("guidance", 3.0 if model == "ltx" else 5.0))
    if job.get("_emb") is not None:          # prompts encoded up front (text encoder already freed)
        pe, ne = job["_emb"]
        kw.pop("prompt"), kw.pop("negative_prompt")
        kw.update(prompt_embeds=pe.to("cuda:0"), negative_prompt_embeds=ne.to("cuda:0"))
    t = time.time()
    if model == "wan":
        frames = wan_decode(pipe, pipe(output_type="latent", **kw).frames)
    else:
        frames = pipe(**kw).frames[0]
    gen_s = round(time.time() - t, 1)
    raw = os.path.join(CLIPS, f"{job['name']}_{model}.mp4")
    export_to_video(frames, raw, fps=int(job.get("fps", 24)))
    return raw, gen_s


def main():
    """Each model runs in its own process (23 Dec: Wan crashed while loading because LTX was still in memory on
    Kaggle's 29 GB machine), then the parts are merged into report.json."""
    if "--model" in sys.argv:
        return run_model(sys.argv[sys.argv.index("--model") + 1])
    info = {"pip_s": pip()}
    spec = json.load(open(find_jobs()))
    results = []
    for model in sorted({j.get("model", "ltx") for j in spec["jobs"]}, key=lambda m: m != "ltx"):
        part = os.path.join(OUT, f"part_{model}.json")
        me = globals().get("__file__") or "/kaggle/src/script.py"
        p = subprocess.run([sys.executable, os.path.abspath(me), "--model", model])
        if os.path.exists(part):
            got = json.load(open(part))
            info.update(got["info"])
            results += got["clips"]
            os.remove(part)
        else:
            results.append({"model": model, "error": f"the {model} process ended with code {p.returncode} "
                            "before writing results (out of memory?)"})
    info["total_s"] = round(time.time() - T_START, 1)
    rep = {"info": info, "clips": results}
    json.dump(rep, open(os.path.join(OUT, "report.json"), "w"), indent=1)
    print(json.dumps(rep, indent=1), flush=True)


def run_model(only):
    import torch
    info = {}
    spec_path = find_jobs()
    base = os.path.dirname(spec_path)
    spec = json.load(open(spec_path))
    fps_out = int(spec.get("fps_out", 30))
    cap = float(spec.get("max_clip_minutes", 25)) * 60
    info["gpus"] = [torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())]
    major = torch.cuda.get_device_capability(0)[0] if torch.cuda.is_available() else 0
    dtype = torch.bfloat16 if major >= 8 else torch.float16       # T4 / P100 have no fast bf16
    info["dtype"] = str(dtype)
    results, skipped = [], {}
    jobs = spec["jobs"]
    for model in [only]:
        try:
            pipe, load_s = load(model, dtype)
        except Exception as e:                                   # keep going with the other model
            results.append({"model": model, "error": f"load: {e}", "trace": traceback.format_exc()[-1500:]})
            continue
        info[f"load_{model}_s"] = load_s
        if getattr(pipe, "_te", None) is not None:
            # 23 Dec (fourth try): the whole Kaggle machine died once the video model was parked in memory next
            # to the 13 GB text encoder. Encode every prompt first, then free the text encoder.
            import gc
            t = time.time()
            for j in jobs:
                if j.get("model", "ltx") == model:
                    pipe.text_encoder = pipe._te
                    pe, ne = pipe.encode_prompt(prompt=j["prompt"], negative_prompt=NEG,
                                                do_classifier_free_guidance=True, device=torch.device("cpu"))
                    j["_emb"] = (pe, ne)
            pipe.text_encoder, pipe._te = None, None
            gc.collect()
            info[f"encode_{model}_s"] = round(time.time() - t, 1)
        for job in [j for j in jobs if j.get("model", "ltx") == model]:
            job = dict(job, path=os.path.join(base, job["image"]))
            rec = {k: job.get(k) for k in ("name", "model", "width", "height", "frames", "steps", "fps")}
            if model in skipped:
                rec["skipped"] = skipped[model]
                results.append(rec)
                continue
            try:
                torch.cuda.reset_peak_memory_stats()
                raw, gen_s = make(pipe, model, job, dtype)
                rec.update(gen_s=gen_s, video_s=round(int(job["frames"]) / int(job.get("fps", 24)), 2),
                           peak_gb=round(torch.cuda.max_memory_allocated() / 2**30, 1), file=os.path.basename(raw))
                t = time.time()
                sm = raw.replace(".mp4", f"_{fps_out}fps.mp4")
                smooth(raw, sm, fps_out)
                rec.update(smooth_s=round(time.time() - t, 1), smooth_file=os.path.basename(sm))
                if gen_s > cap:
                    skipped[model] = f"previous clip took {gen_s:.0f}s, over the {cap:.0f}s cap"
            except Exception as e:
                rec.update(error=str(e)[:500], trace=traceback.format_exc()[-1500:])
                torch.cuda.empty_cache()
            results.append(rec)
            print(json.dumps(rec), flush=True)
        del pipe
        torch.cuda.empty_cache()
    json.dump({"info": info, "clips": results}, open(os.path.join(OUT, f"part_{only}.json"), "w"))


if __name__ == "__main__":
    main()
