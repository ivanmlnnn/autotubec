"""HD 3D landscape renderer in numpy: procedural terrain, water, sky, particles, moving camera, crossfades."""
import math, os, subprocess
import numpy as np
from . import actors

FPS = 30
XFADE = 0.45
_rng = np.random.default_rng(7)


def _noise_texture(n=512):
    out = np.zeros((n, n), np.float32)
    for cells, amp in ((8, .5), (16, .25), (32, .13), (64, .07), (128, .05)):
        g = _rng.random((cells, cells)).astype(np.float32)
        x = np.arange(n) * cells / n
        i = x.astype(int)
        f = (x - i).astype(np.float32)
        f = f * f * (3 - 2 * f)
        j = (i + 1) % cells
        a = g[i][:, i] * (1 - f) + g[i][:, j] * f
        b = g[j][:, i] * (1 - f) + g[j][:, j] * f
        out += amp * (a * (1 - f[:, None]) + b * f[:, None])
    return (out - out.min()) / (out.max() - out.min())


NOISE = _noise_texture()


def noise(x, z):
    n = NOISE.shape[0]
    xf, zf = np.floor(x), np.floor(z)
    fx, fz = x - xf, z - zf
    i, j = xf.astype(np.int32) & (n - 1), zf.astype(np.int32) & (n - 1)  # n is a power of two
    i2, j2 = (i + 1) & (n - 1), (j + 1) & (n - 1)
    a = NOISE[j, i] * (1 - fx) + NOISE[j, i2] * fx
    b = NOISE[j2, i] * (1 - fx) + NOISE[j2, i2] * fx
    return a * (1 - fz) + b * fz


def smooth(a, b, x):
    k = np.clip((x - a) / (b - a), 0, 1)
    return k * k * (3 - 2 * k)


def paint(base, color, mask):
    """Blend a flat colour over per-sample colours; mask is 0..1."""
    return base + (np.asarray(color, np.float32) - base) * mask[..., None]


def flat(shape, color):
    return np.broadcast_to(np.asarray(color, np.float32), shape + (3,)).copy()


# ---- worlds: return height, colour, emissive(0..1), water mask ----
def waves(x, z, t, amp):
    return amp * (np.sin(x * .55 + t * 1.6) + np.sin(z * .41 - t * 1.9) + np.sin((x + z) * .23 + t * 1.1)
                  + 1.6 * (noise(x * 3 + t * 5, z * 3 - t * 3) - .5))


def add_water(h, col, x, z, t, level, amp, deep):
    w = level + waves(x, z, t, amp)
    wet = w > h
    col = np.where(wet[..., None], np.asarray(deep, np.float32), col)
    foam = smooth(.5, 0, w - h) * wet
    col = paint(col, (215, 230, 235), foam * .7)
    return np.where(wet, w, h), col, wet


def volcano(x, z, t):
    r = np.hypot(x, z)
    ang = np.arctan2(z, x)
    n = noise(x * 2.2, z * 2.2)
    cone = 34 * np.clip(1 - r / 58, 0, 1) ** 1.5
    crater = smooth(8.5, 5, r)
    h = cone - crater * 6 + (n - .5) * 5 + 2 * noise(x * .6, z * .6)
    h = h + 1.2 * np.abs(np.sin(ang * 13 + n * 5)) * smooth(45, 12, r) * (1 - crater)
    col = paint(flat(x.shape, (58, 40, 36)), (98, 74, 62), n)
    col = paint(col, (34, 62, 36), smooth(8, 2, h) * .8)
    streams = smooth(.93, 1, np.sin(ang * 6 + noise(r * 1.5, ang * 9) * 4)) * smooth(30, 9, r)
    glow = np.maximum(crater * .95, streams) * (.8 + .2 * math.sin(t * 7))
    col = paint(col, (255, 116, 22), glow)
    col = paint(col, (255, 214, 90), glow * smooth(.55, .8, noise(x * 5 + t * 4, z * 5)))
    return h, col, glow, np.zeros(x.shape, bool)


def mountain(x, z, t):
    ridge = 1 - np.abs(noise(x * .9, z * .9) * 2 - 1)
    r = np.hypot(x, z)
    h = ridge ** 2 * 22 * smooth(4, 30, r) + 24 * np.clip(1 - r / 34, 0, 1) ** 1.3 + 4 * noise(x * 3, z * 3) - 3
    col = paint(flat(x.shape, (52, 92, 52)), (116, 104, 92), smooth(6, 13, h))
    col = paint(col, (238, 242, 250), smooth(17, 22, h + 4 * noise(x * 6, z * 6)))
    h, col, wet = add_water(h, col, x, z, t, .5, .05, (30, 90, 120))
    return h, col, None, wet


def sea(x, z, t):
    r = np.hypot(x - 14, z - 20)
    h = 11 * np.clip(1 - r / 17, 0, 1) - 2 + 3 * noise(x * 2, z * 2) * smooth(20, 8, r)
    r2 = np.hypot(x + 30, z - 42)
    h = np.maximum(h, 14 * np.clip(1 - r2 / 22, 0, 1) - 2)
    col = paint(flat(x.shape, (196, 172, 124)), (36, 90, 52), smooth(.9, 2.2, h))
    h, col, wet = add_water(h, col, x, z, t, 0, .28, (14, 66, 112))
    return h, col, None, wet


def tsunami(x, z, t):
    beach = smooth(-6, -26, z) * 3.5 - 1.2 + noise(x * 2, z * 2)
    col = paint(flat(x.shape, (170, 144, 100)), (50, 96, 50), smooth(1.6, 2.6, beach))
    crest = 24 - (t * 5.5) % 34
    dz = z - crest + 3 * (noise(x * 1.3, x * .2) - .5)
    wave = 12 * np.exp(-(dz / np.where(dz < 0, 1.8, 6.0)) ** 2)
    w = waves(x, z, t, .22) + wave
    wet = w > beach
    col = np.where(wet[..., None], np.asarray((12, 74, 96), np.float32), col)
    col = paint(col, (232, 244, 246), smooth(7.5, 11, wave + 2.5 * (noise(x * 4, z * 4 + t * 9) - .5)) * wet)
    return np.where(wet, w, beach), col, None, wet


def lake(x, z, t):
    r = np.hypot(x, z)
    rim = 17 * smooth(24, 44, r) * (.6 + .8 * noise(x * 1.4, z * 1.4)) - 3
    island = 7 * np.clip(1 - np.hypot(x * .8, z * 1.4) / 13, 0, 1) - 1 + noise(x * 3, z * 3)
    h = np.maximum(rim, island)
    col = paint(flat(x.shape, (60, 112, 60)), (110, 98, 80), smooth(8, 14, h))
    h, col, wet = add_water(h, col, x, z, t, 0, .07, (20, 82, 118))
    return h, col, None, wet


def temple(x, z, t):
    m = np.maximum(np.abs(x), np.abs(z))
    round_ = np.hypot(x, z)
    ground = 2.5 * noise(x * 1.2, z * 1.2) - 1
    steps = np.clip(np.floor((22 - m) / 3) + 1, 0, 5) * 1.9
    top = np.where(round_ < 9, 9.5 + np.floor((9 - round_) / 2.6).clip(0, 2) * 1.3, 0)
    built = np.maximum(steps, top)
    cx, cz = np.mod(x, 3.0) - 1.5, np.mod(z, 3.0) - 1.5
    bell = np.sqrt(np.clip(1.1 - cx * cx - cz * cz, 0, None)) * 1.5
    ring = ((np.abs(round_ - 7.6) < 1.4) | ((np.abs(m - 14.5) < 1.4) & (round_ > 9)))
    built = built + bell * ring
    built = np.maximum(built, np.where(round_ < 3.2, 13.5 + np.sqrt(np.clip(10.2 - round_ ** 2, 0, None)) * 1.3, 0))
    built = np.maximum(built, np.where(round_ < .5, 21, 0))
    on = built > .5
    stone = paint(flat(x.shape, (96, 92, 88)), (158, 148, 134), noise(x * 7, z * 7))
    stone = paint(stone, (66, 62, 60), smooth(.82, .95, np.abs(np.sin(x * 4.2) * np.sin(z * 4.2))))
    tree = np.clip(1 - np.hypot(np.mod(x, 4.2) - 2.1, np.mod(z, 4.2) - 2.1) / 1.8, 0, 1) * 3.6 * (m > 30)
    grass = paint(flat(x.shape, (54, 100, 48)), (26, 68, 36), smooth(0, 1.5, tree))
    return np.where(on, built, ground + tree), np.where(on[..., None], stone, grass), None, np.zeros(x.shape, bool)


def village(x, z, t):
    ground = 3 * noise(x * .7, z * .7) - 1.5
    gx, gz = np.floor(x / 7), np.floor(z / 7)
    seed = noise(gx * 37.7, gz * 91.3)
    lx, lz = x - gx * 7 - 3.5, z - gz * 7 - 3.5
    m = np.maximum(np.abs(lx), np.abs(lz) * 1.2)
    house = (seed > .42) & (m < 2.1) & (np.hypot(x, z) > 5)
    roof = house & (m < 1.75)
    h = ground + np.where(house, 2.2, 0) + np.where(roof, (1.75 - m) * 1.3, 0)
    col = paint(flat(x.shape, (96, 118, 58)), (156, 126, 80), smooth(.45, .65, noise(x * 1.5, z * 1.5)))
    col = np.where(house[..., None], np.asarray((200, 168, 122), np.float32), col)
    col = np.where(roof[..., None], paint(flat(x.shape, (150, 62, 42)), (96, 66, 48), smooth(.4, .7, seed)), col)
    col = paint(col, (44, 30, 24), (house & ~roof & (np.abs(lx) < .5)).astype(np.float32))
    return h, col, None, np.zeros(x.shape, bool)


def forest(x, z, t):
    ground = 9 * noise(x * .55, z * .55) - 3 + 14 * smooth(30, 80, np.hypot(x, z))
    gx, gz = np.floor(x / 3.1), np.floor(z / 3.1)
    seed = noise(gx * 53.1, gz * 17.9)
    lx, lz = x - gx * 3.1 - 1.55, z - gz * 3.1 - 1.55
    tree = np.clip(1 - np.hypot(lx, lz) / (1.1 + seed), 0, 1) * (2.5 + 5 * seed) * (np.hypot(x, z) > 6)
    col = paint(flat(x.shape, (74, 92, 46)), (20, 62, 36), smooth(0, .8, tree))
    col = paint(col, (68, 138, 66), smooth(2, 6, tree) * seed)
    h, col, wet = add_water(ground + tree, col, x, z, t, -.6, .04, (28, 80, 90))
    return h, col, None, wet


def deep(x, z, t):
    wall = smooth(9, 34, np.abs(x)) * 30
    ridge = 1 - np.abs(noise(x * 1.6, z * 1.6) * 2 - 1)
    h = wall * (.5 + noise(x, z)) + ridge * 6 - 6
    col = paint(flat(x.shape, (30, 62, 78)), (86, 118, 122), noise(x * 4, z * 4))
    vent = smooth(.8, .93, noise(x * 2.4 + 50, z * 2.4)) * smooth(12, 4, np.abs(x))
    col = paint(col, (70, 235, 210), vent)
    return h, col, vent * .9, np.zeros(x.shape, bool)


# sky top, horizon, sun colour, sun azimuth, fog density, camera height, distance, target height
WORLDS = {
    "volcano": (volcano, (22, 8, 18), (176, 62, 34), None, .006, 33, 66, 29),
    "mountain": (mountain, (44, 104, 190), (190, 216, 238), (255, 240, 200), .0065, 22, 62, 14),
    "sea": (sea, (52, 58, 122), (255, 170, 104), (255, 214, 140), .009, 9, 44, 5),
    "tsunami": (tsunami, (40, 54, 70), (150, 162, 168), None, .01, 8, 30, 6),
    "lake": (lake, (60, 120, 200), (224, 226, 222), (255, 236, 196), .006, 24, 56, 3),
    "temple": (temple, (90, 116, 180), (250, 196, 150), (255, 222, 170), .0075, 24, 54, 9),
    "village": (village, (80, 130, 200), (246, 214, 176), (255, 232, 180), .0085, 16, 40, 3),
    "forest": (forest, (66, 122, 176), (206, 224, 212), (255, 244, 210), .011, 17, 44, 4),
    "night": (mountain, (3, 5, 20), (36, 46, 92), (232, 236, 220), .008, 20, 62, 15),
    "deep": (deep, (2, 24, 52), (6, 46, 78), None, .028, 10, 34, 5),
}


class Renderer:
    def __init__(self, width=1080, height=1920):
        self.W, self.H = width, height
        self.f = width * 1.05
        self.N = max(90, int(380 * min(1, width / 1080 + .25)))
        self.d = (1.2 * (210 / 1.2) ** np.linspace(0, 1, self.N)).astype(np.float32)
        self.col = ((np.arange(width) - width / 2) / self.f).astype(np.float32)

    def camera(self, setting, move, k):
        _, _, _, _, _, height, dist, target = WORLDS[setting]
        e = float(smooth(0, 1, k)) * .7 + k * .3
        yaw, y, r = .35, height, dist
        if move == "orbit_left":
            yaw, r = -.25 + .75 * e, dist * 1.05
        elif move == "orbit_right":
            yaw, r = .9 - .75 * e, dist * .95
        elif move == "push":
            r = dist * (1.3 - .55 * e)
        else:  # rise
            y, r, yaw = height * (.6 + .6 * e), dist * (1.05 - .1 * e), .1 + .2 * e
        if setting == "deep":
            yaw = (yaw - .35) * .25
        if setting == "tsunami":
            yaw = (yaw - .35) * .4
        horizon = float(np.clip(self.H * .50 - (y - target) * self.f / r, self.H * .12, self.H * .62))
        return (-math.sin(yaw) * r, y, -math.cos(yaw) * r), yaw, horizon

    def sky(self, setting, yaw, horizon, t):
        _, top, low, sun, *_ = WORLDS[setting]
        W, H = self.W // 2, self.H // 2
        rows = np.arange(H, dtype=np.float32) * 2
        k = np.clip(rows / max(horizon, 1), 0, 1)[:, None] ** 1.5
        img = np.repeat((np.asarray(top, np.float32) * (1 - k) + np.asarray(low, np.float32) * k)[:, None, :], W, 1)
        az = (np.arange(W, dtype=np.float32) * 2 - self.W / 2) / self.f + yaw
        if setting != "deep":
            u = az[None, :] * 70 + t * (2.5 if setting == "volcano" else 1.1)
            v = ((horizon - rows) / self.H * 260)[:, None] + 40
            u, v = np.broadcast_arrays(u, v)
            cloud = smooth(.52, .82, noise(u, v * 2.2)) * (rows[:, None] < horizon)
            tint = {"volcano": (70, 40, 40), "tsunami": (92, 100, 110), "night": (40, 46, 74)}.get(setting, (255, 246, 236))
            img = paint(img, tint, cloud * .75)
        if sun:
            sx = (.42 - yaw * .6) * self.f + self.W / 2
            sx = min(max(sx, self.W * .12), self.W * .88) / 2
            sy = max(horizon - self.H * .17, self.H * .1) / 2
            yy, xx = np.ogrid[0:H, 0:W]
            dist = np.sqrt((xx - sx) ** 2 + (yy - sy) ** 2).astype(np.float32) / (self.W / 2)
            img += np.asarray(sun, np.float32) * (np.exp(-dist * 9) * .5)[..., None]
            img = paint(img, sun, smooth(.052, .045, dist))
        if setting == "night":
            stars = np.random.default_rng(3)
            xs, ys = stars.integers(0, W, 420), (stars.random(420) * horizon / 2).astype(int)
            tw = .6 + .4 * np.sin(t * 4 + np.arange(420))
            img[np.clip(ys, 0, H - 1), xs] = (235 * tw)[:, None]
        if setting == "deep":
            beam = np.clip(np.sin(az * 14 + t * .6) * np.sin(az * 5.3 - t * .35), 0, 1)
            img += (np.asarray((40, 120, 140), np.float32) * (beam[None, :] * (1 - rows / self.H)[:, None])[..., None])
        return np.repeat(np.repeat(img, 2, 0), 2, 1)[:self.H, :self.W]

    def frame(self, setting, move, k, t, lift=0.0):
        world, top, low, sun, fog, *_ = WORLDS[setting]
        (cx, cy, cz), yaw, horizon = self.camera(setting, move, k)
        horizon -= self.H * lift  # make room for the actors below
        W, H, N = self.W, self.H, self.N
        s, c = math.sin(yaw), math.cos(yaw)
        d = self.d[:, None]
        x = (cx + d * (s + c * self.col[None, :])).astype(np.float32)
        z = (cz + d * (c - s * self.col[None, :])).astype(np.float32)
        h, color, glow, wet = world(x, z, t)
        h = h.astype(np.float32)

        # lighting from the height field itself
        dd = np.gradient(h, axis=0) / np.gradient(self.d)[:, None]
        dl = np.gradient(h, axis=1) * self.f / d
        dl, dd = np.clip(dl, -4, 4), np.clip(dd, -4, 4)
        lit = (.55 * dl + .45 * dd + .6) / np.sqrt(dl * dl + dd * dd + 1)
        lit = (.42 + .78 * np.clip(lit, 0, 1)).astype(np.float32)
        if setting == "night":
            lit *= .55
            color = color * np.asarray((.7, .8, 1.15), np.float32)
        if glow is not None:
            lit = np.maximum(lit, glow * 1.15)
        rgb = color.astype(np.float32) * lit[..., None]
        if wet.any():
            fres = (.12 + .55 * smooth(5, 80, d))[..., None]
            rgb = np.where(wet[..., None], rgb + (np.asarray(low, np.float32) - rgb) * fres, rgb)
            if sun:
                glint = smooth(.93, 1, noise(x * 9 + t * 7, z * 9 - t * 5) + .25 * noise(x, z + t)) * wet
                rgb = paint(rgb, sun, glint * .8)
        haze = (1 - np.exp(-fog * np.maximum(d - 8, 0)))[..., None]
        if glow is not None:
            haze = haze * (1 - .6 * glow[..., None])
        rgb = (rgb + (np.asarray(low, np.float32) - rgb) * haze).astype(np.float32)

        # visibility: nearest sample covering each pixel row, per column
        ys = horizon + (cy - h) * self.f / d
        ymin = np.minimum.accumulate(ys, axis=0)
        yi = np.clip(np.ceil(ymin), 0, H).astype(np.int64)
        hist = np.bincount((yi + np.arange(W) * (H + 1)).ravel(), minlength=W * (H + 1)).reshape(W, H + 1)
        idx = (N - np.cumsum(hist, axis=1)[:, :H]).T  # (H, W) = number of samples still below this row
        hit = idx < N
        i1 = np.minimum(idx, N - 1)
        i0 = np.maximum(i1 - 1, 0)
        cols = np.arange(W)[None, :]
        y0, y1 = ymin[i0, cols], ymin[i1, cols]
        rows = np.arange(H, dtype=np.float32)[:, None]
        frac = np.clip((y0 - rows) / np.maximum(y0 - y1, 1e-3), 0, 1)[..., None]
        ground = rgb[i0, cols] * (1 - frac) + rgb[i1, cols] * frac
        # per-pixel surface detail, anchored in the world so it moves with the camera
        dp = self.d[i0] * (1 - frac[..., 0]) + self.d[i1] * frac[..., 0]
        px, pz = cx + dp * (s + c * self.col[None, :]), cz + dp * (c - s * self.col[None, :])
        fade = np.clip(1 - dp / 90, 0, 1)
        grain = (noise(px * 17, pz * 17) - .5) * .42 + (noise(px * 71, pz * 71) - .5) * .22
        ground = ground * (1 + grain * fade)[..., None]
        sky = self.sky(setting, yaw, horizon, t)
        img = np.where(hit[..., None], ground, sky).astype(np.float32)
        depth = np.where(hit, self.d[i1], 1e9).astype(np.float32)
        self.particles(img, depth, setting, (cx, cy, cz), yaw, horizon, t)
        return np.clip(img, 0, 255).astype(np.uint8)

    def sprite(self, img, depth, pos, radius, color, alpha, cam, yaw, horizon):
        x, y, z = pos[0] - cam[0], pos[1] - cam[1], pos[2] - cam[2]
        fwd = x * math.sin(yaw) + z * math.cos(yaw)
        if fwd < 1.5:
            return
        side = x * math.cos(yaw) - z * math.sin(yaw)
        px, py, pr = self.W / 2 + side * self.f / fwd, horizon - y * self.f / fwd, radius * self.f / fwd
        pr = min(pr, self.W * .45)
        x0, x1 = int(max(px - pr, 0)), int(min(px + pr + 1, self.W))
        y0, y1 = int(max(py - pr, 0)), int(min(py + pr + 1, self.H))
        if x1 <= x0 or y1 <= y0 or pr < .6:
            return
        yy, xx = np.ogrid[y0:y1, x0:x1]
        r = np.sqrt((xx - px) ** 2 + (yy - py) ** 2).astype(np.float32) / pr
        a = (np.clip(1 - r, 0, 1) ** .7 * alpha) * (depth[y0:y1, x0:x1] > fwd - radius)
        region = img[y0:y1, x0:x1]
        region += (np.asarray(color, np.float32) - region) * a[..., None]

    def particles(self, img, depth, setting, cam, yaw, horizon, t):
        rng = np.random.default_rng(11)
        put = lambda p, r, c, a: self.sprite(img, depth, p, r, c, a, cam, yaw, horizon)
        if setting == "volcano":
            for i in range(70):
                k = (t * .11 + i / 70) % 1
                a, b = rng.uniform(-1, 1), rng.uniform(-1, 1)
                p = (a * (2 + 12 * k) + 9 * k * k, 28 + 34 * k, b * (2 + 12 * k))
                g = 46 + 70 * k
                put(p, 2.4 + 6.5 * k, (g + 40 * (1 - k) ** 3, g - 6, g - 4), .82 * (1 - .6 * k))
            for i in range(130):
                k = (t * rng.uniform(.35, .8) + rng.random()) % 1
                a, v = rng.uniform(0, 6.28), rng.uniform(4, 17)
                p = (math.cos(a) * v * k, 29 + 34 * k - 40 * k * k, math.sin(a) * v * k)
                put(p, .42, (255, int(rng.uniform(120, 230)), 40), 1 - k * .5)
        elif setting in ("deep", "forest", "village", "temple"):
            n, color, r = (170, (190, 232, 236), .09) if setting == "deep" else (45, (255, 232, 160), .11)
            for i in range(n):
                p = (rng.uniform(-18, 18), (rng.uniform(0, 26) + t * (.9 if setting == "deep" else .3)) % 26,
                     rng.uniform(-24, 10))
                put((p[0] + math.sin(t + i), p[1], p[2]), r, color, .75)
        elif setting == "tsunami":
            crest = 24 - (t * 5.5) % 34
            for i in range(110):
                p = (rng.uniform(-28, 28), 11 + rng.uniform(-1, 2.5) + math.sin(t * 9 + i), crest + rng.uniform(-1, 1.5))
                put(p, rng.uniform(.2, .7), (235, 244, 248), .7)


def compose(R, shot, move, k, t):
    """One finished frame: landscape, then the people or creatures acting out the sentence."""
    act = shot.get("act")
    if not act:
        return R.frame(shot["setting"], move, k, t).astype(np.float32)
    img = R.frame(shot["setting"], move, k, t, .08).astype(np.float32)
    return actors.draw(img, act, shot["setting"], shot.get("region"), t, min(k, 1.0), shot.get("index", 0))


def render(shots, durations, out_path, progress=None):
    scale = float(os.environ.get("RENDER_SCALE", "1"))
    W, H = int(1080 * scale) // 2 * 2, int(1920 * scale) // 2 * 2
    fps = FPS if scale >= 1 else 12
    R = Renderer(W, H)
    vy, vx = np.ogrid[-1:1:H * 1j, -1:1:W * 1j]
    vignette = (1 - .28 * np.clip(vx ** 2 * .7 + vy ** 2 * .7 - .25, 0, 1)).astype(np.float32)[..., None]
    proc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                             "-s", f"{W}x{H}", "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
                             "-crf", "19", "-pix_fmt", "yuv420p", str(out_path)], stdin=subprocess.PIPE)
    moves = ["push", "orbit_left", "rise", "orbit_right"]
    try:
        elapsed, written, prev = 0.0, 0, None
        for n, (shot, dur) in enumerate(zip(shots, durations)):
            move = moves[n % 4]
            start = written
            elapsed += dur
            total = max(1, round(elapsed * fps) - written)
            for i in range(total):
                t = (start + i) / fps
                img = compose(R, shot, move, i / total, t)
                if prev and i < XFADE * fps:  # crossfade out of the previous shot, which keeps moving
                    a = float(smooth(0, 1, (i + 1) / (XFADE * fps + 1)))
                    old = compose(R, prev[0], prev[1], 1 + i / total * .25, t)
                    img = old * (1 - a) + img * a
                img = img * vignette
                if n == 0 and i < .2 * fps:  # flash on the hook
                    img = img + (255 - img) * (.7 * (1 - i / (.2 * fps)))
                proc.stdin.write(img.astype(np.uint8).tobytes())
            written += total
            prev = (shot, move)
            if progress:
                progress(n + 1, len(shots))
        proc.stdin.close()
        if proc.wait() != 0:
            raise RuntimeError("ffmpeg gagal menyusun animasi")
    finally:
        if proc.poll() is None:
            proc.kill()
