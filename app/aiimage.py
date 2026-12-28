"""AI illustration fetcher (Pollinations / Flux, no API key). Returns None on any failure so callers can fall back."""
import hashlib, io, re, time, urllib.parse
from pathlib import Path
import requests
from PIL import Image
from .config import env

URL = "https://image.pollinations.ai/prompt/{}"
GAP = 46  # anonymous limit: 1 image / 45 s per network
_last = [0.0]


def fetch(prompt, seed, cache: Path, w=768, h=1344, tries=3, log=None):
    if env("AI_IMAGES", "1") == "0":
        return None
    key = hashlib.sha256(f"{prompt}|{seed}|{w}x{h}".encode()).hexdigest()[:16]
    path = cache / f"ai_{key}.jpg"
    if path.exists():
        return path
    params = {"width": w, "height": h, "seed": seed, "model": env("AI_IMAGE_MODEL", "flux"), "nologo": "true",
              "private": "true", "enhance": "false"}
    headers = {"User-Agent": "Mozilla/5.0 autotube"}
    key_api = env("POLLINATIONS_API_KEY")
    if key_api:
        headers["Authorization"] = f"Bearer {key_api}"
    gap = 0 if key_api else GAP
    tries = max(tries, 5)
    for attempt in range(1, tries + 1):
        wait = gap - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        err = "?"
        try:
            _last[0] = time.time()
            r = requests.get(URL.format(urllib.parse.quote(prompt, safe="")), params=params, timeout=150, headers=headers)
            if r.status_code == 200 and r.headers.get("content-type", "").startswith("image"):
                im = Image.open(io.BytesIO(r.content)).convert("RGB")
                if min(im.size) >= 400:
                    im.save(path, quality=95)
                    return path
            err = f"HTTP {r.status_code}"
            m = re.search(r"[Rr]etry after (\d+)s", r.text) if r.status_code == 402 else None
            if m:
                _last[0] = time.time() + int(m.group(1)) + 2 - gap
                if log:
                    log(f"Batas gratis Pollinations, menunggu {m.group(1)} dtk", "info")
                continue
        except Exception as e:  # network, timeout, bad image
            err = type(e).__name__
        if log:
            log(f"Gambar AI gagal ({err}), percobaan {attempt}/{tries}", "warn")
        time.sleep(6 * attempt)
    return None
