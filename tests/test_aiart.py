import base64
import io

import pytest
from PIL import Image

from ytauto import aiart


class FakeResp:
    def __init__(self, status=200, img=None):
        self.status_code, self.ok, self.headers = status, status < 400, {"content-type": "application/json"}
        self._img = img

    def json(self):
        if self.status_code >= 400:
            return {"success": False, "errors": [{"message": "x"}]}
        buf = io.BytesIO()
        self._img.save(buf, "JPEG")
        return {"success": True, "result": {"image": base64.b64encode(buf.getvalue()).decode()}}


class FakeSession:
    def __init__(self, resp):
        self.resp, self.calls = resp, []

    def post(self, url, **kw):
        self.calls.append((url, kw))
        return self.resp


@pytest.fixture
def keys(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acc")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "tok")


def test_generate_klein_with_ref_cache_and_budget(tmp_path, keys):
    ref = tmp_path / "ref.png"
    Image.new("RGB", (900, 1200), "white").save(ref)
    s = FakeSession(FakeResp(img=Image.new("RGB", (1024, 576), "red")))
    b = aiart.Budget(tmp_path / "b.json")
    out = aiart.generate("a hotel lobby", tmp_path / "a.jpg", refs=[ref], budget=b, session=s,
                         cache_dir=tmp_path / "cache")
    assert Image.open(out).size == (1024, 576)
    url, kw = s.calls[0]
    assert url.endswith("flux-2-klein-4b") and "input_image_0" in kw["files"]
    assert Image.open(io.BytesIO(kw["files"]["input_image_0"][1])).width < 512
    assert b._load()["images"] == 1 and b._load()["used"] == pytest.approx((4 * 26.05 + 5.37) * aiart.REAL_FACTOR, abs=0.01)
    aiart.generate("a hotel lobby", tmp_path / "b.jpg", refs=[ref], budget=b, session=s, cache_dir=tmp_path / "cache")
    assert len(s.calls) == 1                      # second time from cache


def test_schnell_crops_square_and_budget_stops(tmp_path, keys):
    s = FakeSession(FakeResp(img=Image.new("RGB", (1024, 1024), "blue")))
    b = aiart.Budget(tmp_path / "b.json", limit=80)
    out = aiart.generate("rocket", tmp_path / "r.jpg", model=aiart.SCHNELL, budget=b, session=s)
    assert Image.open(out).size == (1024, 576) and "json" in s.calls[0][1]
    with pytest.raises(aiart.ArtUnavailable):
        aiart.generate("rocket 2", tmp_path / "r2.jpg", model=aiart.SCHNELL, budget=b, session=s)


def test_errors_and_no_keys(tmp_path, monkeypatch):
    monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID", raising=False)
    with pytest.raises(aiart.ArtUnavailable):
        aiart.generate("x", tmp_path / "x.jpg")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "a")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "t")
    with pytest.raises(aiart.ArtUnavailable):
        aiart.generate("x", tmp_path / "x.jpg", session=FakeSession(FakeResp(status=429)))
