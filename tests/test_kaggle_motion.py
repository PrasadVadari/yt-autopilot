import json

from ytauto import kaggle_motion as km


def test_job_sizes(monkeypatch):
    j = km.job("Costco hot dog!", "a.jpg", "moves", model="ltx")
    assert (j["width"], j["height"], j["frames"]) == (768, 448, 97) and j["name"] == "Costco_hot_dog_"
    v = km.job("s", "a.jpg", "moves", model="wan", vertical=True)
    assert (v["width"], v["height"]) == (704, 1280) and (v["frames"] - 1) % 4 == 0
    for m, d in km.DEFAULTS.items():
        assert all(x % 32 == 0 for x in d["long"] + d["short"])


def test_pack(tmp_path, monkeypatch):
    monkeypatch.setenv("KAGGLE_USERNAME", "prasad")
    monkeypatch.delenv("KAGGLE_API_TOKEN", raising=False)
    monkeypatch.setattr(km, "_USER", None)
    pic = tmp_path / "p.jpg"
    pic.write_bytes(b"jpg")
    ds, kd = km.pack([km.job("a", "p.jpg", "x")], {"p.jpg": pic}, tmp_path / "w")
    meta = json.loads((kd / "kernel-metadata.json").read_text())
    assert meta["id"] == "prasad/yt-motion" and meta["enable_gpu"] == "true" and meta["is_private"] == "true"
    assert meta["dataset_sources"] == ["prasad/yt-motion-jobs"] and (kd / "motion_kernel.py").exists()
    assert json.loads((ds / "jobs.json").read_text())["jobs"][0]["image"] == "p.jpg"
    assert (ds / "p.jpg").exists()


def test_status_and_summary():
    assert km.parse_status('u/k has status "KernelWorkerStatus.COMPLETE"') == "complete"
    assert km.parse_status('u/k has status "running"') == "running"
    assert km.parse_status('has status "ERROR"') == "error"
    rep = {"status": "complete", "info": {"gpus": ["Tesla T4"], "total_s": 900},
           "clips": [{"name": "a", "model": "ltx", "width": 768, "height": 448, "gen_s": 120, "video_s": 4},
                     {"name": "b", "model": "wan", "error": "OOM"}]}
    s = "\n".join(km.summary(rep))
    assert "30 GPU s per second" in s and "OOM" in s
