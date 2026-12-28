"""Reels-style renderer: AI illustrations + smooth camera moves, parallax-ish drift, particles, transitions.

Every clip is <= 3.2 s (fast pacing). Images come from aiimage.fetch; a clip whose image fails falls back to the
procedural landscape frame. If most images fail the caller is told (NoImages) so it can use another renderer.
"""
import math, os, subprocess
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from . import aiimage

W, H, FPS = 1080, 1920, 30
CLIP_MAX = 3.7
TRANS = .42
PAD = 1.28  # source is resized to cover W*PAD x H*PAD so moves never reveal borders


class NoImages(RuntimeError):
    pass


SETTING_EN = {
    "volcano": "a massive erupting volcano with glowing lava rivers, towering ash clouds and lightning",
    "mountain": "majestic snow-capped mountains with misty valleys and golden light",
    "sea": "a vast ocean at golden hour with dramatic clouds and a tropical shore",
    "tsunami": "a gigantic tsunami wave rising over a coastal village under a stormy sky",
    "lake": "a calm mysterious mountain lake surrounded by forest and mist",
    "temple": "an ancient grand stone temple with intricate carvings at sunset",
    "village": "a traditional village with wooden houses, rice fields and warm light",
    "forest": "a dense mystical tropical rainforest with god rays and fog",
    "night": "a dark moonlit night with deep blue sky, stars and eerie atmosphere",
    "deep": "the deep dark ocean with bioluminescent creatures and rays of light",
}
ACT_EN = {
    "flee": "terrified people running away in panic", "swept": "people swept away by the disaster",
    "mourn": "grieving people kneeling in sorrow", "boom": "a huge explosion shockwave",
    "watch": "people watching the horizon in awe", "travel": "a lone traveller walking a long journey",
    "build": "workers building with great effort", "dig": "people digging the earth",
    "meet": "two people meeting face to face", "reject": "a person turning away in anger",
    "pray": "people praying with folded hands", "stone": "a petrified stone statue figure",
    "queen": "a royal queen standing proud", "sink": "a ship sinking into dark water",
    "sail": "an old wooden ship sailing", "komodo": "a giant komodo dragon", "bite": "a dragon attacking",
    "dragonrun": "a gigantic serpent dragon", "celebrate": "people celebrating joyfully",
    "cold": "people shivering in freezing cold", "medusa": "a mythical snake-haired gorgon", "gaze": "a mysterious glowing stare",
    "hero": "a brave hero with a sword and shield", "dive": "a diver exploring underwater", "fish": "fishermen at sea",
}
REGION_EN = {
    "minang": "Minangkabau culture, rumah gadang roofs, traditional red and gold clothing",
    "jawa": "Javanese culture, batik clothing, blangkon, joglo houses and ancient temples",
    "ntt": "East Nusa Tenggara culture, ikat woven cloth, savanna and Komodo island",
    "greek": "ancient Greek mythology, marble columns, togas and Mediterranean sea",
    "nusantara": "Indonesian archipelago culture, tropical islands and traditional clothing",
}
ANGLES = ["epic wide establishing shot", "medium shot with characters in the foreground", "dramatic low angle close-up",
          "cinematic aerial view", "over-the-shoulder shot with depth of field", "silhouette against dramatic sky"]
STYLE = os.environ.get("AI_STYLE", "cinematic 3D animated movie still, hyper detailed, volumetric lighting, rich color "
                       "grading, sharp focus, 8k, vertical 9:16 composition, no text, no watermark")


def prompt_for(shot, title, sub):
    s = SETTING_EN.get(shot.get("setting"), SETTING_EN["mountain"])
    a = ACT_EN.get(shot.get("act"), "people in the scene")
    r = REGION_EN.get(shot.get("region") or "nusantara", REGION_EN["nusantara"])
    return f"{ANGLES[sub % len(ANGLES)]}, {a}, {s}, {r}, scene from the story '{title}', {STYLE}"


def ease(x):
    x = min(max(x, 0.), 1.)
    return x * x * x * (x * (x * 6 - 15) + 10)


MOVES = ["push", "pull", "left", "right", "rise", "diag"]


def cam(move, k, t, strong=False):
    """-> (zoom, cx, cy) with centre offsets in 0..1 of the free margin"""
    e = ease(k)
    z0, z1 = (1.0, 1.32 if strong else 1.16)
    if move == "push":
        z, cx, cy = z0 + (z1 - z0) * e, .5, .5 - .08 * e
    elif move == "pull":
        z, cx, cy = z1 - (z1 - z0) * e + .0, .5, .45 + .08 * e
    elif move == "left":
        z, cx, cy = 1.1 + .04 * e, .75 - .5 * e, .5
    elif move == "right":
        z, cx, cy = 1.1 + .04 * e, .25 + .5 * e, .5
    elif move == "rise":
        z, cx, cy = 1.1 + .05 * e, .5, .85 - .7 * e
    else:
        z, cx, cy = 1.04 + .12 * e, .3 + .4 * e, .7 - .35 * e
    # tiny handheld drift so it feels filmed, not slid
    cx += .012 * math.sin(t * 1.7) + .006 * math.sin(t * 3.1)
    cy += .012 * math.cos(t * 1.3)
    return z, cx, cy


def prepare(path_or_arr):
    if isinstance(path_or_arr, Image.Image):
        im = path_or_arr
    elif isinstance(path_or_arr, np.ndarray):
        im = Image.fromarray(np.clip(path_or_arr, 0, 255).astype(np.uint8))
    else:
        im = Image.open(path_or_arr).convert("RGB")
    tw, th = int(W * PAD), int(H * PAD)
    sc = max(tw / im.width, th / im.height)
    im = im.resize((int(im.width * sc + .5), int(im.height * sc + .5)), Image.LANCZOS)
    l, t = (im.width - tw) // 2, (im.height - th) // 2
    im = im.crop((l, t, l + tw, t + th))
    return im.filter(ImageFilter.UnsharpMask(radius=2, percent=70, threshold=2))


def view(src, z, cx, cy):
    tw, th = src.size
    vw, vh = tw / PAD / z, th / PAD / z  # visible region in source pixels
    x0 = (tw - vw) * min(max(cx, 0), 1)
    y0 = (th - vh) * min(max(cy, 0), 1)
    return src.transform((W, H), Image.EXTENT, (x0, y0, x0 + vw, y0 + vh), Image.BICUBIC)


class Fx:
    def __init__(self, setting, seed=3):
        rng = np.random.default_rng(seed)
        self.rng = rng
        vy, vx = np.ogrid[-1:1:H * 1j, -1:1:W * 1j]
        self.vig = (1 - .34 * np.clip(vx ** 2 * .8 + vy ** 2 * .7 - .22, 0, 1)).astype(np.float32)[..., None]
        kind = {"volcano": (255, 140, 50), "tsunami": (220, 235, 255), "deep": (140, 220, 255), "night": (200, 220, 255)}
        self.col = kind.get(setting, (255, 235, 190))
        s = 28
        yy, xx = np.mgrid[-1:1:s * 1j, -1:1:s * 1j]
        a = np.clip(1 - np.hypot(xx, yy), 0, 1) ** 1.8
        sp = np.zeros((s, s, 4), np.uint8)
        sp[..., :3] = self.col
        sp[..., 3] = (a * 255).astype(np.uint8)
        self.sprite = Image.fromarray(sp, "RGBA")
        self.p = rng.uniform(0, 1, (46, 6))  # x, y, speed, size, phase, depth

    def apply(self, img, t, setting):
        im = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8)).convert("RGBA")
        for x, y, sp, size, ph, d in self.p:
            fall = -1 if setting in ("volcano", "deep") else 1
            py = (y + fall * t * (.03 + .07 * sp)) % 1.0
            px = (x + .03 * math.sin(t * .8 + ph * 6.28)) % 1.0
            r = int(6 + 20 * size * d)
            spr = self.sprite.resize((r, r))
            if d > .25:
                im.alpha_composite(spr, (int(px * W) - r // 2, int(py * H) - r // 2))
        return np.asarray(im.convert("RGB"), dtype=np.float32)


def grade(img, t, rng):
    img = img * .965 + 6  # lifted blacks / filmic
    mean = img.mean(axis=2, keepdims=True)
    img = mean + (img - mean) * 1.12  # saturation
    img += rng.normal(0, 2.2, img.shape[:2] + (1,)).astype(np.float32)  # fine grain
    return img


def build_clips(shots, durations, title):
    clips, t = [], 0.0
    for i, (shot, dur) in enumerate(zip(shots, durations)):
        n = max(1, math.ceil(dur / CLIP_MAX - .05))
        for j in range(n):
            clips.append({"shot": shot, "start": t + dur * j / n, "end": t + dur * (j + 1) / n, "sub": j,
                          "idx": i, "move": MOVES[(len(clips) * 5 + j) % len(MOVES)], "prompt": prompt_for(shot, title, len(clips))})
        t += dur
    return clips


def render(shots, durations, out_path, progress=None, title="", cache=None, log=None, fallback_frame=None):
    cache = Path(cache or Path(out_path).parent)
    clips = build_clips(shots, durations, title)
    ok = 0
    for n, c in enumerate(clips):
        p = aiimage.fetch(c["prompt"], 100 + n, cache, log=log)
        if p is None and fallback_frame is not None:
            c["img"] = prepare(fallback_frame(c["shot"], n))
        elif p is None:
            c["img"] = None
        else:
            c["img"] = prepare(p)
            ok += 1
        if progress:
            progress(n + 1, len(clips) * 2)
    if ok < max(1, len(clips) // 2):
        raise NoImages(f"Gambar AI hanya {ok}/{len(clips)} berhasil")
    for c in clips:  # last resort for the odd failed image: reuse the nearest good one
        if c["img"] is None:
            c["img"] = next(x["img"] for x in sorted(clips, key=lambda x: abs(x["idx"] - c["idx"])) if x["img"] is not None)
    total = sum(durations)
    frames = int(round(total * FPS))
    fx = {}
    rng = np.random.default_rng(1)
    proc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                             "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "17",
                             "-pix_fmt", "yuv420p", str(out_path)], stdin=subprocess.PIPE)

    def shot_frame(c, t):
        k = (t - c["start"]) / max(.01, c["end"] - c["start"])
        z, cx, cy = cam(c["move"], k, t, strong=(c["idx"] == 0 and c["sub"] == 0))
        return view(c["img"], z, cx, cy), k

    try:
        for f in range(frames):
            t = f / FPS
            cur = next((i for i, c in enumerate(clips) if t < c["end"]), len(clips) - 1)
            c = clips[cur]
            img, k = shot_frame(c, min(t, c["end"]))
            arr = np.asarray(img, dtype=np.float32)
            nxt = clips[cur + 1] if cur + 1 < len(clips) else None
            if nxt is not None and c["end"] - t < TRANS / 2:  # outgoing half of the transition
                p = ease(.5 + (t - c["end"]) / TRANS)
                b = np.asarray(shot_frame(nxt, max(t, nxt["start"]))[0], dtype=np.float32)
                kind = ["dissolve", "zoom", "slide", "dissolve", "flash"][cur % 5]
                if kind == "slide":
                    s = int(W * p)
                    out = np.empty_like(arr)
                    out[:, :W - s] = arr[:, s:]
                    out[:, W - s:] = b[:, :s]
                    arr = out
                elif kind == "zoom":
                    arr = arr * (1 - p) + b * p
                    arr = arr * (1 + .12 * math.sin(math.pi * p))
                elif kind == "flash":
                    arr = arr * (1 - p) + b * p + 70 * math.sin(math.pi * p)
                else:
                    arr = arr * (1 - p) + b * p
            elif cur > 0 and t - c["start"] < TRANS / 2:  # incoming half
                prev = clips[cur - 1]
                p = ease(.5 + (t - c["start"]) / TRANS)
                a = np.asarray(shot_frame(prev, min(t, prev["end"]))[0], dtype=np.float32)
                kind = ["dissolve", "zoom", "slide", "dissolve", "flash"][(cur - 1) % 5]
                if kind == "slide":
                    s = int(W * p)
                    out = np.empty_like(arr)
                    out[:, :W - s] = a[:, s:]
                    out[:, W - s:] = arr[:, :s]
                    arr = out
                elif kind == "zoom":
                    arr = a * (1 - p) + arr * p
                    arr = arr * (1 + .12 * math.sin(math.pi * p))
                elif kind == "flash":
                    arr = a * (1 - p) + arr * p + 70 * math.sin(math.pi * p)
                else:
                    arr = a * (1 - p) + arr * p
            st = c["shot"].get("setting")
            fxo = fx.setdefault(st, Fx(st))
            arr = fxo.apply(arr, t, st)
            arr = grade(arr * fxo.vig, t, rng)
            proc.stdin.write(np.clip(arr, 0, 255).astype(np.uint8).tobytes())
            if progress and f % 90 == 0:
                progress(len(clips) + int(len(clips) * f / frames), len(clips) * 2)
        proc.stdin.close()
        if proc.wait() != 0:
            raise RuntimeError("ffmpeg gagal menyusun animasi")
    finally:
        if proc.poll() is None:
            proc.kill()
    return Path(out_path)
