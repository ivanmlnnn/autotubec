"""3D-shaded characters, creatures and props that act out each sentence in front of the landscape."""
import math
import numpy as np

LIGHT = (-.45, -.6, .66)
INK = (18, 12, 16)


# ---------- drawing primitives (screen space) ----------
def capsule(img, a, b, ra, rb, color, stone=None, alpha=1.0, outline=True):
    """Tapered, rounded, lit limb. stone = screen row below which the surface has turned grey."""
    H, W = img.shape[:2]
    if outline:
        capsule(img, a, b, ra + max(1.5, W / 400), rb + max(1.5, W / 400), INK, None, alpha, False)
    R = max(ra, rb) + 1
    x0, x1 = int(max(min(a[0], b[0]) - R, 0)), int(min(max(a[0], b[0]) + R + 1, W))
    y0, y1 = int(max(min(a[1], b[1]) - R, 0)), int(min(max(a[1], b[1]) + R + 1, H))
    if x1 <= x0 or y1 <= y0:
        return
    yy, xx = np.ogrid[y0:y1, x0:x1]
    dx, dy = b[0] - a[0], b[1] - a[1]
    k = np.clip(((xx - a[0]) * dx + (yy - a[1]) * dy) / max(dx * dx + dy * dy, 1e-6), 0, 1).astype(np.float32)
    vx, vy = (xx - a[0] - k * dx).astype(np.float32), (yy - a[1] - k * dy).astype(np.float32)
    d = np.sqrt(vx * vx + vy * vy)
    r = ra + (rb - ra) * k
    cover = np.clip(r - d + .5, 0, 1) * alpha
    base = np.asarray(color, np.float32)
    if color is not INK:
        nx, ny = vx / np.maximum(r, 1), vy / np.maximum(r, 1)
        nz = np.sqrt(np.clip(1 - nx * nx - ny * ny, 0, 1))
        lit = .5 + .65 * np.clip(nx * LIGHT[0] + ny * LIGHT[1] + nz * LIGHT[2], 0, 1)
        shade = base * lit[..., None]
        if stone is not None:
            turned = (yy + 0 * xx) > stone
            shade = np.where(turned[..., None], np.asarray((150, 148, 142), np.float32) * lit[..., None], shade)
    else:
        shade = base
    region = img[y0:y1, x0:x1]
    region += (shade - region) * cover[..., None]


def polygon(img, pts, color, alpha=1.0):
    H, W = img.shape[:2]
    pts = np.asarray(pts, np.float32)
    x0, x1 = int(max(pts[:, 0].min(), 0)), int(min(pts[:, 0].max() + 1, W))
    y0, y1 = int(max(pts[:, 1].min(), 0)), int(min(pts[:, 1].max() + 1, H))
    if x1 <= x0 or y1 <= y0:
        return
    yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
    inside = np.zeros(xx.shape, bool)
    for i in range(len(pts)):  # even-odd rule, works for concave shapes too
        ax, ay = pts[i]
        bx, by = pts[(i + 1) % len(pts)]
        if ay == by:
            continue
        cross = ((ay > yy) != (by > yy)) & (xx < (bx - ax) * (yy - ay) / (by - ay) + ax)
        inside ^= cross
    region = img[y0:y1, x0:x1]
    region += (np.asarray(color, np.float32) - region) * (inside * alpha)[..., None]


class Stage:
    """Perspective camera for the foreground. World units are metres; y is up, z is away."""
    def __init__(self, img, t, k):
        self.img, self.t, self.k = img, t, k
        self.H, self.W = img.shape[:2]
        zoom = 1 + .06 * k
        self.f, self.hor = self.W * 1.12 * zoom, self.H * .50

    def P(self, x, y, z):
        return (self.W / 2 + x * self.f / z, self.hor + (1.6 - y) * self.f / z)

    def R(self, r, z):
        return r * self.f / z

    def limb(self, a, b, ra, rb, color, **kw):
        capsule(self.img, self.P(*a), self.P(*b), self.R(ra, a[2]), self.R(rb, b[2]), color, **kw)

    def ball(self, p, r, color, **kw):
        self.limb(p, p, r, r, color, **kw)

    def poly(self, pts, color, alpha=1.0):
        polygon(self.img, [self.P(*p) for p in pts], color, alpha)


# ---------- human figure ----------
def pose(name, ph):
    """Angles in radians from 'hanging straight down', positive = forwards. ph = animation phase."""
    s, c = math.sin(ph), math.cos(ph)
    p = dict(lean=.02, hip=.92 + .012 * math.sin(ph * .5), head=0, arm_l=(-.12, .1), arm_r=(.12, .25),
             leg_l=(-.1, 0), leg_r=(.1, 0))
    if name in ("walk", "carry"):
        p.update(leg_l=(.5 * s, -max(0, c) * .8), leg_r=(-.5 * s, -max(0, -c) * .8), arm_l=(-.45 * s, .3),
                 arm_r=(.45 * s, .3), hip=.9 + .03 * abs(c))
        if name == "carry":
            p.update(arm_l=(1.1, .7), arm_r=(1.25, .6), lean=.16)
    elif name == "run":
        p.update(lean=.34, leg_l=(1.0 * s, -.25 - max(0, c) * 1.5), leg_r=(-1.0 * s, -.25 - max(0, -c) * 1.5),
                 arm_l=(-1.1 * s, 1.5), arm_r=(1.1 * s, 1.5), hip=.88 + .09 * abs(c))
    elif name == "flail":
        p.update(arm_l=(2.4 + .7 * s, .4), arm_r=(1.9 - .7 * c, .5), leg_l=(.6 * c, -.6), leg_r=(-.6 * s, -.9))
    elif name == "point":
        p.update(arm_r=(1.75 + .04 * s, .05), head=.1, lean=.06)
    elif name == "cover":
        p.update(arm_l=(2.0, 2.0), arm_r=(1.8, 2.2), lean=.22 + .05 * s, leg_l=(.35, -.7), leg_r=(-.1, -.6), hip=.76,
                 head=.3)
    elif name == "kneel":
        p.update(hip=.5, leg_l=(1.35, -1.5), leg_r=(-.1, -1.55), lean=.35, head=.55 + .06 * s, arm_l=(.55, .9),
                 arm_r=(.75, 1.1))
    elif name == "pray":
        p.update(hip=.5, leg_l=(1.35, -1.5), leg_r=(-.1, -1.55), lean=-.05, head=-.4, arm_l=(2.55 + .05 * s, .25),
                 arm_r=(2.3, .3))
    elif name == "celebrate":
        p.update(arm_l=(2.7 + .2 * s, .3), arm_r=(2.5 - .2 * s, .3), hip=.92 + .1 * abs(s))
    elif name == "embrace":
        p.update(arm_l=(1.35 + .1 * s, .5), arm_r=(1.6 - .1 * s, .4), lean=.18)
    elif name == "push":
        p.update(arm_l=(1.55, .05), arm_r=(1.4, .1), lean=.2, leg_l=(.4, -.2), leg_r=(-.45, -.1))
    elif name == "dig":
        p.update(lean=.75 + .25 * s, arm_l=(.9 + .5 * s, .3), arm_r=(1.1 + .5 * s, .2), leg_l=(.45, -.6),
                 leg_r=(-.3, -.2), hip=.8)
    elif name == "shiver":
        j = math.sin(ph * 6) * .05
        p.update(arm_l=(.9 + j, 2.0), arm_r=(1.1 - j, 1.9), lean=.14 + j, head=.25, leg_l=(.2, -.4), leg_r=(0, -.3), hip=.86)
    elif name == "fight":
        p.update(arm_r=(1.9 + .9 * s, .3), arm_l=(1.0, 1.1), lean=.15, leg_l=(.6, -.5), leg_r=(-.5, -.15), hip=.84)
    elif name == "think":
        p.update(arm_r=(.75, 2.0), head=.18)
    return p


OUTFITS = {
    "villager": dict(skin=(190, 132, 92), top=(214, 86, 62), legs=(62, 74, 112), hair=(28, 20, 18), hat="caping", skirt=None),
    "villager2": dict(skin=(176, 120, 84), top=(62, 140, 120), legs=(92, 66, 48), hair=(28, 20, 18), hat="ikat", skirt=(132, 82, 52)),
    "woman": dict(skin=(198, 142, 102), top=(150, 70, 140), legs=(80, 50, 40), hair=(24, 18, 18), hat="bun", skirt=(128, 56, 44)),
    "mother": dict(skin=(180, 126, 90), top=(112, 104, 96), legs=(70, 50, 40), hair=(170, 168, 164), hat="bun", skirt=(96, 74, 54)),
    "rich": dict(skin=(190, 132, 92), top=(40, 90, 190), legs=(36, 34, 60), hair=(28, 20, 18), hat="crownlet", skirt=(196, 150, 44)),
    "queen": dict(skin=(214, 164, 124), top=(20, 150, 90), legs=(20, 110, 70), hair=(16, 12, 14), hat="crown", skirt=(14, 128, 76)),
    "greek": dict(skin=(214, 160, 120), top=(232, 228, 214), legs=(214, 160, 120), hair=(84, 52, 30), hat=None, skirt=(222, 216, 200)),
    "hero": dict(skin=(206, 148, 108), top=(176, 132, 62), legs=(206, 148, 108), hair=(70, 44, 26), hat="helmet", skirt=(150, 46, 40)),
    "medusa": dict(skin=(128, 170, 118), top=(72, 44, 100), legs=(72, 44, 100), hair=(52, 104, 52), hat="snakes", skirt=(62, 38, 88)),
    "coat": dict(skin=(232, 188, 158), top=(92, 62, 50), legs=(46, 44, 52), hair=(150, 104, 58), hat="tophat", skirt=None),
    "jawa_m": dict(skin=(176, 124, 88), top=(36, 40, 70), legs=(120, 72, 44), hair=(24, 18, 18), hat="blangkon", skirt=(120, 72, 44)),
    "jawa_f": dict(skin=(190, 136, 98), top=(24, 120, 84), legs=(110, 66, 44), hair=(20, 16, 16), hat="bun", skirt=(112, 66, 44)),
    "minang_m": dict(skin=(184, 130, 92), top=(150, 24, 30), legs=(24, 24, 28), hair=(24, 18, 18), hat="saluak", skirt=(196, 150, 44)),
    "minang_f": dict(skin=(196, 140, 100), top=(140, 24, 40), legs=(90, 40, 40), hair=(20, 16, 16), hat="tengkuluk", skirt=(190, 140, 44)),
    "ntt_m": dict(skin=(150, 100, 70), top=(120, 50, 40), legs=(40, 44, 90), hair=(20, 16, 16), hat="ikat", skirt=(40, 44, 90)),
    "ntt_f": dict(skin=(160, 108, 76), top=(190, 120, 40), legs=(120, 50, 40), hair=(20, 16, 16), hat="bun", skirt=(150, 50, 44)),
    "modern": dict(skin=(190, 132, 92), top=(232, 184, 40), legs=(60, 64, 80), hair=(28, 20, 18), hat=None, skirt=None),
}


def human(st, x, z, outfit, name="stand", face=1, speed=1.0, offset=0.0, scale=1.0, lift=0.0, spin=0.0, stone=None):
    o = OUTFITS[outfit]
    p = pose(name, st.t * 7 * speed + offset)
    u = scale
    hip = (0.0, p["hip"] * u)

    def step(origin, angle, length):
        return (origin[0] + math.sin(angle) * length * u, origin[1] - math.cos(angle) * length * u)

    chest = (hip[0] + math.sin(p["lean"]) * .5 * u, hip[1] + math.cos(p["lean"]) * .5 * u)
    head = (chest[0] + math.sin(p["lean"] + p["head"]) * .27 * u, chest[1] + math.cos(p["lean"] + p["head"]) * .27 * u)
    joints = {"hip": hip, "chest": chest, "head": head}
    for side, dz in (("l", .1), ("r", -.1)):
        a1, a2 = p["arm_" + side]
        l1, l2 = p["leg_" + side]
        elbow = step(chest, a1, .31)
        knee = step(hip, l1, .45)
        joints.update({"elbow" + side: elbow, "hand" + side: step(elbow, a1 + a2, .28),
                       "knee" + side: knee, "foot" + side: step(knee, l1 + l2, .45)})
    low = min(joints["footl"][1], joints["footr"][1], joints["kneel"][1], joints["kneer"][1])
    ground = lift - min(0.0, low - .06 * u)

    def W(key, dz=0.0):
        px, py = joints[key]
        if spin:  # tumble around the hip
            rx, ry = px - hip[0], py - hip[1]
            px, py = hip[0] + rx * math.cos(spin) - ry * math.sin(spin), hip[1] + rx * math.sin(spin) + ry * math.cos(spin)
        return (x + px * face, ground + py, z + dz * u)

    row = None
    if stone is not None:  # turned to stone from the feet upwards
        row = st.P(x, (1 - stone) * 2.0 * u, z)[1]
    kw = dict(stone=row)

    def limb(a, b, ra, rb, color, da=0.0, db=None):
        st.limb(W(a, da), W(b, da if db is None else db), ra * u, rb * u, color, **kw)

    if not stone and not spin:
        fx, fy = st.P(x, .0, z)
        rx = st.R(.34 * u, z)
        ang = np.linspace(0, 2 * math.pi, 18)
        polygon(st.img, np.c_[fx + np.cos(ang) * rx, fy + np.sin(ang) * rx * .22], (0, 0, 0), .35)
    for side, dz in (("l", .1), ("r", -.1)):
        if side == "r":
            continue
        limb("hip", "knee" + side, .085, .07, o["legs"], dz)
        limb("knee" + side, "foot" + side, .07, .05, o["legs"], dz)
        limb("chest", "elbow" + side, .065, .05, o["top"], dz)
        limb("elbow" + side, "hand" + side, .048, .038, o["skin"], dz)
    limb("hip", "kneer", .09, .072, o["legs"], -.08)
    limb("kneer", "footr", .072, .052, o["legs"], -.08)
    if o["skirt"]:
        hx, hy, _ = W("hip")
        kx = (W("kneel")[0] + W("kneer")[0]) / 2
        ky = min(W("kneel")[1], W("kneer")[1]) - .14 * u
        st.poly([(hx - .13 * u, hy + .06 * u, z - .1), (hx + .13 * u, hy + .06 * u, z - .1),
                 (kx + .27 * u, ky, z - .1), (kx - .27 * u, ky, z - .1)], o["skirt"])
    limb("hip", "chest", .13, .165, o["top"], -.03)
    limb("chest", "elbowr", .068, .052, o["top"], -.16)
    limb("elbowr", "handr", .05, .04, o["skin"], -.18)
    hx, hy, hz = W("head", -.12)
    r = .165 * u
    if o["hat"] == "snakes":
        for i in range(9):
            a = math.pi * (i / 8) * 1.25 - .4
            prev = (hx - math.cos(a) * r * .7, hy + math.sin(a) * r * .7, hz)
            for j in range(1, 6):
                wob = math.sin(st.t * 7 + i * 1.7 + j) * .05 * u
                nxt = (hx - math.cos(a) * (r + j * .065 * u) + wob, hy + math.sin(a) * (r + j * .065 * u) + wob, hz)
                st.limb(prev, nxt, (.045 - j * .004) * u, (.04 - j * .004) * u, o["hair"], **kw)
                prev = nxt
            st.ball(prev, .03 * u, (230, 60, 50), outline=False)
    else:
        st.ball((hx - .03 * face, hy + .03 * u, hz + .02), r * 1.04, o["hair"], **kw)
    st.ball((hx + .015 * face, hy - .012, hz - .02), r * .9, o["skin"], **kw)
    eye = (20, 14, 18) if o["hat"] != "snakes" else (255, 222, 40)
    for e in (.03, .11):
        st.ball((hx + e * face * u, hy + .005, hz - r), .02 * u, eye, outline=False, **kw)
    if o["hat"] == "bun":
        st.ball((hx - .15 * face * u, hy + .08 * u, hz), .08 * u, o["hair"], **kw)
    elif o["hat"] == "caping":
        st.poly([(hx - .34 * u, hy + .09 * u, hz - .2), (hx, hy + .34 * u, hz - .2), (hx + .34 * u, hy + .09 * u, hz - .2)],
                (206, 172, 100))
    elif o["hat"] in ("blangkon", "saluak", "tengkuluk"):
        col = {"blangkon": (110, 70, 44), "saluak": (196, 150, 44), "tengkuluk": (190, 40, 50)}[o["hat"]]
        st.limb((hx - .12 * u, hy + .1 * u, hz - .17), (hx + .12 * u, hy + .1 * u, hz - .17), .07 * u, .07 * u, col, **kw)
        if o["hat"] == "tengkuluk":
            st.poly([(hx - .1 * u, hy + .16 * u, hz - .2), (hx, hy + .3 * u, hz - .2), (hx + .1 * u, hy + .16 * u, hz - .2)], col)
    elif o["hat"] == "ikat":
        st.limb((hx - r, hy + .09 * u, hz - .17), (hx + r, hy + .09 * u, hz - .17), .026 * u, .026 * u, (190, 40, 44), **kw)
    elif o["hat"] in ("crown", "crownlet"):
        h = .2 if o["hat"] == "crown" else .11
        st.poly([(hx - .13 * u, hy + .12 * u, hz - .2), (hx - .15 * u, hy + (.12 + h) * u, hz - .2),
                 (hx - .06 * u, hy + .19 * u, hz - .2), (hx, hy + (.16 + h) * u, hz - .2),
                 (hx + .06 * u, hy + .19 * u, hz - .2), (hx + .15 * u, hy + (.12 + h) * u, hz - .2),
                 (hx + .13 * u, hy + .12 * u, hz - .2)], (255, 198, 40))
    elif o["hat"] == "helmet":
        st.limb((hx - .08 * u, hy + .13 * u, hz - .1), (hx + .08 * u, hy + .13 * u, hz - .1), .12 * u, .12 * u,
                (188, 150, 70), **kw)
        st.limb((hx - .15 * u, hy + .3 * u, hz - .1), (hx + .12 * u, hy + .28 * u, hz - .1), .04 * u, .04 * u,
                (180, 40, 40), **kw)
    elif o["hat"] == "tophat":
        st.limb((hx - .2 * u, hy + .15 * u, hz - .2), (hx + .2 * u, hy + .15 * u, hz - .2), .025 * u, .025 * u, (30, 28, 34))
        st.limb((hx, hy + .17 * u, hz - .2), (hx, hy + .32 * u, hz - .2), .11 * u, .11 * u, (30, 28, 34))
    return {"hand": W("handr", -.18), "other": W("handl", .1), "head": (hx, hy, hz)}


# ---------- creatures and props ----------
def komodo(st, x, z, face=-1, moving=True, bite=0.0, scale=1.0):
    u, ph = scale, st.t * (8 if moving else 2)
    body, dark = (112, 108, 74), (82, 78, 54)
    at = lambda dx, y, dz=0.0: (x + dx * face * u, y * u, z + dz)
    prev = at(-.55, .42)
    for i in range(1, 9):
        nxt = at(-.55 - i * .2, max(.05, .42 - i * .05) + .05 * math.sin(ph * .7 + i * .8))
        st.limb(prev, nxt, (.19 - i * .019) * u, (.19 - (i + 1) * .019) * u, body)
        prev = nxt
    for dx, off, dz in ((-.45, 0, .2), (.4, math.pi, .2), (-.45, math.pi, -.2), (.4, 0, -.2)):
        swing = math.sin(ph + off) * (.18 if moving else 0)
        lift = max(0, math.cos(ph + off)) * (.1 if moving else 0)
        knee, foot = at(dx + .1, .28, dz), at(dx + swing, .04 + lift, dz)
        st.limb(at(dx, .42, dz), knee, .1 * u, .07 * u, dark)
        st.limb(knee, foot, .07 * u, .045 * u, dark)
        for t in (-.07, .03, .12):
            st.limb(foot, at(dx + swing + t, .0 + lift, dz), .022 * u, .006 * u, (40, 36, 26), outline=False)
    st.limb(at(-.55, .43), at(.45, .47), .2 * u, .22 * u, body)
    lunge = bite * .35
    head = at(.92 + lunge, .58 - bite * .1)
    st.limb(at(.45, .47), head, .17 * u, .11 * u, body)
    jaw = .06 + .2 * abs(math.sin(st.t * 6)) * bite
    st.limb(head, at(1.28 + lunge, .57), .11 * u, .05 * u, body)
    st.limb(head, at(1.22 + lunge, .5 - jaw), .07 * u, .03 * u, dark)
    st.ball(at(1.02 + lunge, .65, -.15), .03 * u, (250, 200, 40))
    if math.sin(st.t * 9) > .1:  # forked tongue
        mid = at(1.5 + lunge, .5 - jaw * .4)
        st.limb(at(1.26 + lunge, .54 - jaw * .4), mid, .016 * u, .014 * u, (226, 72, 96), outline=False)
        for dy in (.05, -.05):
            st.limb(mid, at(1.64 + lunge, .5 - jaw * .4 + dy), .012 * u, .004 * u, (226, 72, 96), outline=False)


def water(st, level, color=(22, 98, 128), alpha=.95, left=-4.0, right=4.0, z=5.2, crest=True):
    xs = np.linspace(left, right, 40)
    top = [(x, level + .09 * math.sin(x * 3 + st.t * 5) + .05 * math.sin(x * 7 - st.t * 8), z) for x in xs]
    st.poly(top + [(right, -3, z), (left, -3, z)], color, alpha)
    if crest:
        for a, b in zip(top[:-1], top[1:]):
            st.limb(a, b, .035, .035, (226, 242, 246), outline=False, alpha=.85)


def boat(st, x, z, rower="villager", sail=True):
    y = .25 + .08 * math.sin(st.t * 3)
    if sail:
        st.limb((x + .15, y + .2, z), (x + .15, y + 2.1, z), .035, .03, (96, 62, 40))
        st.poly([(x + .2, y + 2.05, z), (x + .2, y + .7, z), (x + 1.1, y + .75, z)], (232, 220, 196))
    human(st, x - .35, z, rower, "carry" if not sail else "think", lift=y - .25, speed=.5, scale=.9)
    st.poly([(x - 1.3, y + .42, z - .2), (x + 1.3, y + .42, z - .2), (x + .85, y - .12, z - .2),
             (x - .85, y - .12, z - .2)], (128, 78, 44))
    st.limb((x - 1.3, y + .42, z - .22), (x + 1.3, y + .42, z - .22), .05, .05, (166, 110, 62))


def rocks(st, n=14, seed=5):
    rng = np.random.default_rng(seed)
    for i in range(n):
        k = (st.t * rng.uniform(.45, .8) + rng.random()) % 1
        x, z = rng.uniform(-2.2, 2.6), rng.uniform(4.6, 8)
        y = 4.2 * (1 - k)
        x -= 1.4 * k
        st.limb((x + .35, y + .7, z), (x, y, z), .005, .06, (255, 130, 30), outline=False, alpha=.7)
        st.ball((x, y, z), rng.uniform(.05, .11), (74, 46, 40))


def flakes(st, color, n=90, fall=.5, seed=9, size=.018):
    rng = np.random.default_rng(seed)
    for i in range(n):
        x, z = rng.uniform(-3, 3), rng.uniform(4, 9)
        y = (rng.uniform(0, 4) - st.t * fall) % 4
        st.ball((x + .15 * math.sin(st.t * 2 + i), y, z), size, color, outline=False, alpha=.85)


def rings(st, x, y, z):
    for i in range(3):
        k = (st.t * .9 + i / 3) % 1
        a = np.linspace(0, 2 * math.pi, 44)
        pts = [(x + math.cos(v) * (.3 + 3 * k), y + math.sin(v) * (.3 + 3 * k), z) for v in a]
        for p, q in zip(pts[:-1], pts[1:]):
            st.limb(p, q, .03, .03, (255, 236, 200), outline=False, alpha=max(0, .8 - k))


def lightning(st):
    if math.sin(st.t * 7) > .55:
        pts = [(1.3, 4.6, 7), (.9, 3.5, 7), (1.25, 3.2, 7), (.7, 2.0, 7), (.95, 1.8, 7), (.55, .2, 7)]
        for a, b in zip(pts[:-1], pts[1:]):
            st.limb(a, b, .05, .04, (255, 250, 214), outline=False)
        st.img += (255 - st.img) * .18


def block(st, x, y, z, s=.22):
    st.poly([(x - s, y, z), (x + s, y, z), (x + s, y + s * 1.3, z), (x - s, y + s * 1.3, z)], (150, 142, 130))
    st.poly([(x - s, y + s * 1.3, z), (x - s * .6, y + s * 1.65, z), (x + s * 1.4, y + s * 1.65, z),
             (x + s, y + s * 1.3, z)], (188, 180, 166))
    st.limb((x - s, y, z - .01), (x + s, y, z - .01), .012, .012, (70, 64, 58), outline=False)


def submarine(st, x, y, z):
    st.limb((x - .45, y, z), (x + .4, y, z), .3, .34, (236, 190, 40))
    st.limb((x, y + .3, z), (x, y + .52, z), .13, .11, (236, 190, 40))
    for dx in (-.2, .15, .48):
        st.ball((x + dx, y, z - .32), .085, (150, 226, 240))
    a = st.t * 18
    st.limb((x - .82, y + .2 * math.sin(a), z), (x - .82, y - .2 * math.sin(a), z), .04, .04, (120, 120, 130))
    st.poly([(x + .7, y, z), (x + 2.2, y - .9, z), (x + 2.2, y + .1, z)], (255, 248, 200), .28)


def fishes(st, n=7):
    for i in range(n):
        x = ((i * 1.37 + st.t * (.35 + .05 * i)) % 6) - 3
        y, z = .5 + (i * .53) % 2.4, 6 + i % 3
        col = [(240, 140, 60), (90, 200, 220), (220, 220, 120)][i % 3]
        st.limb((x, y, z), (x + .26, y, z), .03, .09, col)
        wag = .08 * math.sin(st.t * 10 + i)
        st.poly([(x, y, z), (x - .16, y + .1 + wag, z), (x - .16, y - .1 + wag, z)], col)


# ---------- the stage floor ----------
FLOORS = {"volcano": (58, 40, 36), "mountain": (84, 104, 60), "sea": (196, 168, 118), "tsunami": (186, 160, 112),
          "lake": (92, 118, 66), "temple": (140, 130, 116), "village": (150, 116, 74), "forest": (54, 88, 46),
          "night": (36, 40, 62), "deep": (34, 70, 80)}


def floor(st, setting):
    base = np.asarray(FLOORS[setting], np.float32)
    xs = np.linspace(-14, 14, 60)
    edge = [(x, .06 * math.sin(x * 2.3) + .03 * math.sin(x * 6.1), 10.5) for x in xs]
    y0 = int(st.P(0, .1, 10.5)[1])
    far = [st.P(*p) for p in edge]
    orig = st.img.copy()
    polygon(st.img, far + [(st.W + 5, st.H), (-5, st.H)], base * .9)
    top, band = max(0, y0 - 70), 150  # feather the far edge into the landscape
    a = np.clip((np.arange(top, min(st.H, top + band)) - top) / band, 0, 1).astype(np.float32)[:, None, None] ** 1.5
    seg = slice(top, top + len(a))
    st.img[seg] = orig[seg] * (1 - a) + st.img[seg] * a
    rows = st.img[y0 + 12:]
    k = np.linspace(.0, 1, len(rows), dtype=np.float32)[:, None, None]
    rng = np.random.default_rng(2)
    small = rng.random((len(rows) // 3 + 2, st.W // 3 + 2)).astype(np.float32)
    small = (small + np.roll(small, 1, 0) + np.roll(small, 1, 1) + np.roll(small, (1, 1), (0, 1))) / 4  # soften
    grain = np.repeat(np.repeat(small, 3, 0), 3, 1)
    rows *= (1.02 - .38 * k) * (.95 + .1 * grain[:len(rows), :st.W, None])
    for i in range(26):
        x, z = rng.uniform(-3, 3), rng.uniform(3.6, 10)
        if setting in ("forest", "mountain", "lake"):
            for d in (-.06, 0, .06):
                st.limb((x, 0, z), (x + d, .2, z), .02, .003, (60, 120, 52), outline=False)
        else:
            st.ball((x, .02, z), .03 + .05 * rng.random(), tuple(base * .7), outline=False)


# ---------- choreography: one function per kind of event ----------
def A_flee(st, o):
    for i, (who, z) in enumerate([(o["a"], 5.4), (o["b"], 6.6), ("villager2", 8.0)]):
        x = 2.3 - ((st.t * (1.15 + .1 * i) + i * 1.6) % 4.6)
        human(st, x, z, who, "run", face=-1, offset=i * 2.1)
    rocks(st)


def A_swept(st, o):
    k = st.k
    front = -2.8 + 6.2 * min(1, k * 1.25)
    for i, (who, x, z) in enumerate([(o["b"], -.2, 6.6), (o["a"], .6, 5.6), ("villager2", 1.3, 7.4)]):
        if front < x:
            human(st, x + .5 * k, z, who, "run", face=1, offset=i * 2)
        else:
            roll = st.t * 4 + i * 2
            human(st, min(front - .35 - i * .12, 1.6), z, who, "flail", spin=math.sin(roll) * 1.5, lift=.35 + .2 * math.sin(roll))
    water(st, .35 + 1.05 * min(1, k * 1.6), left=-4, right=front, z=5.0, alpha=.82)


def A_mourn(st, o):
    human(st, -1.45, 6.6, o["a"], "kneel", speed=.3, scale=.92)
    human(st, .35, 5.6, o["b"], "kneel", face=-1, speed=.35, offset=2, scale=.92)
    human(st, 1.55, 7.6, "villager2", "think", face=-1, speed=.2)
    st.poly([(-.55, .02, 6.1), (-.05, .02, 6.1), (-.15, .2, 6.1), (-.45, .18, 6.1)], (214, 208, 196))
    flakes(st, (150, 146, 144), 80, .35)


def A_boom(st, o):
    rings(st, 0, 3.2, 14)
    human(st, -.7, 5.8, o["a"], "cover", face=1, speed=1.4)
    human(st, .65, 6.6, o["b"], "cover", face=-1, offset=2)


def A_watch(st, o):
    v = o.get("variant", 0) % 4
    if v == 0:  # two people, one points at the horizon
        human(st, -1.3, 5.8, o["a"], "point", face=1)
        human(st, .9, 7.2, o["b"], "think", face=-1, offset=2, speed=.3)
    elif v == 1:  # one lone figure far away walking toward the scene
        human(st, -2.2 + 3.4 * st.k, 8.4, o["a"], "walk", face=1, scale=.9)
    elif v == 2:  # a small group looking on
        for i, (x, z) in enumerate([(-1.7, 6.6), (-.2, 5.8), (1.4, 7.4)]):
            human(st, x, z, [o["b"], o["a"], "villager2"][i], "think" if i == 1 else "stand", face=1 if x < .3 else -1,
                  offset=i * 2, speed=.3)
    else:  # one figure, close, pointing
        human(st, 1.3, 5.2, o["a"], "point", face=-1, scale=1.05)


def A_travel(st, o):
    x = -1.7 + 3.0 * st.k
    info = human(st, x, 5.8, o["a"], "walk", face=1)
    hx, hy, hz = info["head"]
    st.limb((x - .15, 1.25, 5.9), (x - .62, 1.62, 5.9), .022, .022, (110, 74, 44))
    st.ball((x - .66, 1.55, 5.85), .17, (176, 120, 70))


def A_build(st, o):
    stack = 1 + int(st.k * 5.9)
    for i in range(stack):
        block(st, .95 + (i % 2) * .48 - .2 * (i // 4), (i // 2) * .31, 6.8)
    for i, z in enumerate((5.6, 7.6)):
        x = -2.2 + ((st.t * .55 + i * 1.3) % 2.5)
        info = human(st, x, z, [o["a"], o["b"]][i], "carry", offset=i * 3)
        block(st, x + .5, .98, z - .22, .17)


def A_dig(st, o):
    for i, (x, z) in enumerate([(-.9, 5.8), (.5, 7.0)]):
        info = human(st, x, z, [o["a"], o["b"]][i], "dig", face=1 - 2 * i, speed=.8, offset=i * 2)
        hx, hy, hz = info["hand"]
        d = 1 - 2 * i
        st.limb((hx - .1 * d, hy + .2, hz), (hx + .35 * d, max(.05, hy - .5), hz), .025, .025, (112, 76, 46))
        st.ball((hx + .4 * d, max(.06, hy - .55), hz), .09, (130, 130, 136))
    for i in range(10):
        k = (st.t * 1.4 + i * .1) % 1
        st.ball((-.3 + .7 * k + (i % 3) * .08, .9 * math.sin(k * math.pi), 6.2), .045, (96, 70, 48), outline=False)


def A_meet(st, o):
    mx = -2.0 + 1.75 * min(1, st.k * 1.5)
    human(st, .65, 5.9, "rich", "think" if st.k < .55 else "stand", face=-1, speed=.4)
    human(st, mx, 5.9, "mother" if o["region"] != "minang" else "minang_f", "run" if st.k < .66 else "embrace", face=1, speed=.8)


def A_reject(st, o):
    k = min(1, max(0, (st.k - .3) * 2.6))
    human(st, .4, 5.9, "rich", "push", face=-1, speed=.3)
    human(st, -.45 - .7 * k, 5.9, "mother" if o["region"] != "minang" else "minang_f", "flail" if 0 < k < 1 else ("kneel" if k >= 1 else "embrace"), face=1,
          spin=.5 * k if k < 1 else 0, speed=.6)


def A_pray(st, o):
    human(st, -.45, 5.8, "mother" if o["region"] != "minang" else "minang_f", "pray", face=1, speed=.5)
    lightning(st)
    flakes(st, (190, 210, 235), 140, 3.2, size=.012)


def A_stone(st, o):
    s = min(1, st.k * 1.25)
    human(st, 0, 5.4, "rich" if o["region"] != "minang" else "minang_m", "kneel", face=-1, speed=max(.02, 1 - s) * .8, stone=s, scale=1.15)
    water(st, .12, left=-4, right=4, z=4.6, alpha=.7)
    if st.k < .8:
        lightning(st)


def A_queen(st, o):
    water(st, .45, z=8.5, crest=True)
    y = .75 + .12 * math.sin(st.t * 2) + .35 * min(1, st.k * 2)
    for i in range(14):
        a = st.t * 1.5 + i * .45
        st.ball((math.cos(a) * .9, y + .7 + math.sin(a * 1.3) * .8, 6 + math.sin(a) * .5), .028, (150, 255, 196), outline=False)
    human(st, 0, 6.0, "queen", "celebrate", speed=.18, lift=y, scale=1.15)
    water(st, .3, z=4.8, alpha=.75)


def A_sink(st, o):
    water(st, .55, z=7.5)
    y = -.15 - .75 * st.k
    human(st, .15, 5.8, o["a"], "flail", lift=y, speed=.9)
    water(st, .55, z=5.0, alpha=.78)


def A_sail(st, o):
    water(st, .5, z=8.0)
    boat(st, -1.5 + 2.4 * st.k, 6.4, o["a"])
    water(st, .28, z=5.2, alpha=.85)


def A_komodo(st, o):
    komodo(st, 1.5 - 2.6 * st.k, 5.8, face=-1, scale=1.05)
    human(st, -1.45, 8.2, o["a"], "point", face=1, scale=.95)


def A_bite(st, o):
    lunge = max(0, math.sin(st.t * 4))
    komodo(st, -.75 + .15 * lunge, 5.6, face=1, moving=False, bite=lunge, scale=1.1)
    hop = .12 * lunge
    st.limb((1.05 + hop, .45, 5.8), (1.4 + hop, .55, 5.8), .17, .14, (156, 104, 62))
    for dx in (1.08, 1.35):
        st.limb((dx + hop, .42, 5.7), (dx + hop + .08 * math.sin(st.t * 11), .03, 5.7), .05, .03, (120, 80, 48))
    st.limb((1.4 + hop, .6, 5.8), (1.62 + hop, .86, 5.8), .08, .07, (156, 104, 62))


def A_dragonrun(st, o):
    komodo(st, -2.6 + ((st.t * 1.3) % 3.2), 6.0, face=1, scale=1.0)
    x = -.2 + ((st.t * 1.3) % 3.2) * .65
    human(st, x, 7.2, o["a"], "run", face=1)


def A_celebrate(st, o):
    for i, (x, z) in enumerate([(-.9, 6.2), (0, 5.5), (.95, 7.0)]):
        human(st, x, z, [o["a"], o["b"], o["a"]][i], "celebrate", offset=i * 1.7, speed=.8)


def A_cold(st, o):
    for i, (x, z, who) in enumerate([(-.75, 5.8, "coat"), (.6, 6.8, "coat")]):
        human(st, x, z, who, "shiver", face=1 - 2 * i, offset=i)
    for i in range(9):
        st.limb((-2.4 + i * .6, 0, 8.6), (-2.4 + i * .6 + .1 * math.sin(i), .55, 8.6), .03, .008, (170, 140, 84))
    flakes(st, (245, 248, 255), 160, .55, size=.026)


def A_medusa(st, o):
    st.img[:] *= .82
    human(st, 0, 4.8, "medusa", "stand", face=1, speed=.3, scale=1.2)


def A_gaze(st, o):
    s = min(1, st.k * 1.3)
    human(st, -.9, 6.0, "medusa", "point", face=1, speed=.4)
    human(st, .75, 5.8, "greek", "cover", face=-1, stone=s, speed=max(.02, 1 - s))
    for dy in (0, .05):
        st.limb((-.72, 1.66 + dy, 5.9), (.55, 1.4 + dy, 5.8), .012, .03, (255, 230, 90), outline=False, alpha=1 - s * .8)


def A_hero(st, o):
    human(st, .85, 6.4, "medusa", "flail" if st.k > .55 else "stand", face=-1, spin=-1.2 * max(0, st.k - .55) * 2)
    x = -1.5 + 1.5 * min(1, st.k * 1.8)
    info = human(st, x, 5.8, "hero", "walk" if st.k < .5 else "fight", face=1)
    hx, hy, hz = info["hand"]
    st.limb((hx, hy, hz), (hx + .55, hy + .45, hz), .035, .008, (220, 226, 236))
    sx, sy, sz = info["other"]
    st.ball((sx + .06, sy, sz - .3), .27, (178, 138, 62))
    st.ball((sx + .06, sy, sz - .33), .2, (226, 222, 206))


def A_dive(st, o):
    submarine(st, -.3 + .25 * math.sin(st.t), 3.0 - 2.1 * st.k, 6.2)
    fishes(st, 4)
    for i in range(24):
        y = (st.t * .8 + i * .17) % 3.5
        st.ball((-1.2 + .08 * math.sin(i + st.t * 3) + (i % 3) * .1, y, 6.4), .022 + .012 * (i % 2), (200, 236, 244), outline=False,
                alpha=.7)


def A_fish(st, o):
    fishes(st, 11)
    for i in range(3):  # drifting jellyfish
        x, y = -1.3 + i * 1.25, 1.1 + .6 * i % 1.5 + .2 * math.sin(st.t * 2 + i)
        for j in range(5):
            prev = (x - .16 + j * .08, y, 6.5)
            for s in range(1, 5):
                nxt = (prev[0] + .04 * math.sin(st.t * 5 + j + s), y - s * .14, 6.5)
                st.limb(prev, nxt, .012, .006, (170, 140, 255), outline=False, alpha=.8)
                prev = nxt
        st.limb((x - .09, y + .03, 6.4), (x + .09, y + .03, 6.4), .15, .15, (190, 160, 255), alpha=.85)


ACTS = {name[2:]: fn for name, fn in list(globals().items()) if name.startswith("A_")}
WET = {"queen", "sink", "sail"}  # these bring their own water instead of ground


def cast(region, variant=0):
    people = {"greek": ("greek", "greek"), "jawa": ("jawa_m", "jawa_f"), "minang": ("minang_m", "minang_f"),
              "ntt": ("ntt_m", "ntt_f")}.get(region, ("villager", "woman"))
    return {"a": people[0], "b": people[1], "region": region, "variant": variant}


def draw(img, act, setting, region, t, k, variant=0):
    """Composite the acted-out scene onto a float RGB frame."""
    st = Stage(img, t, k)
    if act not in WET:
        floor(st, setting)
    ACTS.get(act, A_watch)(st, cast(region, variant))
    return img
