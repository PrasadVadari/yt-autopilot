"""Test (15 Dec, Prasad): can a free open model turn our AI pictures into short MOVING clips?
Runs LTX-Video image-to-video on a Modal T4 GPU (L4 needs a card) (free $1 credit). Hard cap: 40 min GPU (~$0.53)."""
import io
import json
import pathlib
import time

import modal

app = modal.App("yt-ltx-test")
cache = modal.Volume.from_name("hf-cache", create_if_missing=True)
image = (modal.Image.debian_slim(python_version="3.11")
         .pip_install("torch==2.5.1", "diffusers==0.32.2", "transformers==4.47.1", "accelerate==1.2.1",
                      "sentencepiece", "imageio", "imageio-ffmpeg", "pillow")
         .env({"HF_HOME": "/cache"}))
NEG = "worst quality, inconsistent motion, blurry, jittery, distorted, deformed face, extra fingers, text"


@app.function(gpu="T4", image=image, volumes={"/cache": cache}, timeout=2400)
def make(jobs: list, steps: int = 40, frames: int = 97):
    import torch
    from diffusers import LTXImageToVideoPipeline
    from diffusers.utils import export_to_video
    from PIL import Image
    t = time.time()
    pipe = LTXImageToVideoPipeline.from_pretrained("Lightricks/LTX-Video", torch_dtype=torch.float16)
    pipe.enable_model_cpu_offload()   # T4 has 16 GB
    pipe.vae.enable_tiling()
    cache.commit()
    load = time.time() - t
    out = []
    for name, data, prompt in jobs:
        img = Image.open(io.BytesIO(data)).convert("RGB")
        w, h = img.size
        if w / h > 2:
            nw = 2 * h
            img = img.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
        else:
            nh = w // 2
            img = img.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
        img = img.resize((768, 384), Image.LANCZOS)
        t = time.time()
        vid = pipe(image=img, prompt=prompt, negative_prompt=NEG, width=768, height=384, num_frames=frames,
                   num_inference_steps=steps, generator=torch.Generator("cuda").manual_seed(7)).frames[0]
        p = f"/tmp/{name}.mp4"
        export_to_video(vid, p, fps=24)
        out.append((name, pathlib.Path(p).read_bytes(), round(time.time() - t, 1)))
        print(name, "seconds:", out[-1][2], flush=True)
    return round(load, 1), out


@app.local_entrypoint()
def main(spec: str, outdir: str = "modal-test"):
    jobs = [(j["name"], pathlib.Path(j["image"]).read_bytes(), j["prompt"]) for j in json.loads(pathlib.Path(spec).read_text())]
    t = time.time()
    load, out = make.remote(jobs)
    od = pathlib.Path(outdir)
    od.mkdir(exist_ok=True)
    rep = [f"model load: {load}s", f"total wall: {round(time.time() - t, 1)}s"]
    for name, data, sec in out:
        (od / f"{name}.mp4").write_bytes(data)
        rep.append(f"{name}: {sec}s for 4 s of video (768x384, 97 frames)")
    (od / "report.txt").write_text("\n".join(rep) + "\n")
    print("\n".join(rep))
