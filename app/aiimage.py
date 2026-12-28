"""AI illustration fetcher (Pollinations / Flux, no API key). Returns None on any failure so callers can fall back."""
import hashlib, io, time, urllib.parse
from pathlib import Path
import requests
from PIL import Image
from .config import env

URL = "https://image.pollinations.ai/prompt/{}"


def fetch(prompt, seed, cache: Path, w=768, h=1344, tries=3, log=None):
    if env("AI_IMAGES", "1") == "0":
        return None
    key = hashlib.sha256(f"{prompt}|{seed}|{w}x{h}".encode()).hexdigest()[:16]
    path = cache / f"ai_{key}.jpg"
    if path.exists():
        return path
    params = {"width": w, "height": h, "seed": seed, "model": env("AI_IMAGE_MODEL", "flux"), "nologo": "true",
              "private": "true", "enhance": "false"}
    for attempt in range(1, tries + 1):
        try:
            r = requests.get(URL.format(urllib.parse.quote(prompt, safe="")), params=params, timeout=150,
                             headers={"User-Agent": "Mozilla/5.0 autotube"})
            if r.status_code == 200 and r.headers.get("content-type", "").startswith("image"):
                im = Image.open(io.BytesIO(r.content)).convert("RGB")
                if min(im.size) >= 400:
                    im.save(path, quality=95)
                    return path
            err = f"HTTP {r.status_code}"
        except Exception as e:  # network, timeout, bad image
            err = type(e).__name__
        if log:
            log(f"Gambar AI gagal ({err}), percobaan {attempt}/{tries}", "warn")
        time.sleep(6 * attempt)
    return None
