"""Built-in CPU renderer: original 3D stickman (3D joints + perspective camera). Used when Blender is absent."""
import math, random, subprocess
from PIL import Image, ImageDraw

W, H, FPS = 540, 960, 15
SKY = {"forest": ((12, 48, 52), (60, 120, 90)), "mountain": ((30, 40, 90), (220, 140, 110)),
       "sea": ((10, 40, 90), (90, 170, 200)), "village": ((60, 30, 80), (240, 150, 90)),
       "volcano": ((30, 8, 12), (170, 50, 30)), "night": ((4, 6, 20), (30, 34, 80))}
GROUND = {"forest": (28, 70, 40), "mountain": (80, 70, 75), "sea": (16, 70, 110),
          "village": (110, 75, 45), "volcano": (50, 28, 25), "night": (22, 24, 44)}


def joints(action, t):
    """Joint positions in metres for one pose at time t."""
    s, c = math.sin(t * 6), math.cos(t * 6)
    bob, lean = 0.02 * math.sin(t * 3), 0.0
    hands = [(-.45, .85, 0), (.45, .85, 0)]
    feet = [(-.22, 0, 0), (.22, 0, 0)]
    if action in ("walk", "run"):
        k = .35 if action == "walk" else .6
        lean = 0 if action == "walk" else .15
        feet = [(-.18, max(0, c) * k * .5, s * k), (.18, max(0, -c) * k * .5, -s * k)]
        hands = [(-.36, .95, -s * k), (.36, .95, s * k)]
    elif action == "wave":
        hands[1] = (.55 + .12 * s, 1.75, 0)
    elif action == "point":
        hands[1] = (.75, 1.35 + .02 * s, .25)
    elif action == "jump":
        bob = abs(math.sin(t * 4)) * .45
        hands = [(-.55, 1.6, 0), (.55, 1.6, 0)]
        feet = [(-.25, bob * 1.2, 0), (.25, bob * 1.2, 0)]
    elif action == "think":
        hands[1] = (.12, 1.55, .25)
    elif action == "fight":
        hands = [(-.3, 1.3, .2 + max(0, -s) * .5), (.3, 1.3, .2 + max(0, s) * .5)]
        feet = [(-.35, 0, -.15), (.35, 0, .2)]
    elif action == "fall":
        lean = .2 + .25 * abs(math.sin(t * 2))
        hands = [(-.7, 1.5 + .1 * s, 0), (.7, 1.3 - .1 * s, 0)]
    elif action == "celebrate":
        hands = [(-.45, 1.85 + .1 * s, 0), (.45, 1.85 - .1 * s, 0)]
        bob = abs(s) * .12
    hip = (0, .85 + bob, 0)
    neck = (lean, 1.45 + bob, lean)
    head = (lean * 1.2, 1.7 + bob, lean * 1.2)
    hands = [(x + lean, y + bob, z) for x, y, z in hands]

    def mid(a, b, off):
        return tuple((a[i] + b[i]) / 2 + off[i] for i in range(3))

    return {"hip": hip, "neck": neck, "head": head, "hand_l": hands[0], "hand_r": hands[1],
            "foot_l": feet[0], "foot_r": feet[1],
            "elbow_l": mid(neck, hands[0], (-.1, -.08, -.05)), "elbow_r": mid(neck, hands[1], (.1, -.08, -.05)),
            "knee_l": mid(hip, feet[0], (-.02, 0, .12)), "knee_r": mid(hip, feet[1], (.02, 0, .12))}


class Camera:
    def __init__(self, yaw, dist):
        self.yaw, self.dist = yaw, dist

    def project(self, p):
        x, y, z = p
        cy, sy = math.cos(self.yaw), math.sin(self.yaw)
        x, z = x * cy - z * sy, x * sy + z * cy
        depth = max(.3, self.dist - z)
        f = 900 / depth
        return (W / 2 + x * f, H * .52 - (y - 1.05) * f, f, depth)


def background(setting):
    top, bottom = SKY[setting]
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    for y in range(H):
        d.line([(0, y), (W, y)], fill=tuple(int(a + (b - a) * y / H) for a, b in zip(top, bottom)))
    return img


def scenery(d, cam, setting, seed, t=0.0):
    rng = random.Random(seed)
    ground = GROUND[setting]
    corners = [cam.project(p) for p in [(-9, 0, -9), (9, 0, -9), (9, 0, 3.6), (-9, 0, 3.6)]]
    d.polygon([(c[0], c[1]) for c in corners], fill=ground)
    props = sorted([(rng.choice([-1, 1]) * rng.uniform(1.2, 4), rng.uniform(-7, -1)) for _ in range(9)], key=lambda p: p[1])
    for px, pz in props:
        bx, by, f, _ = cam.project((px, 0, pz))
        if setting == "village":
            d.rectangle([bx - f * .5, by - f * .8, bx + f * .5, by], fill=(150, 100, 60))
            d.polygon([(bx - f * .65, by - f * .8), (bx, by - f * 1.35), (bx + f * .65, by - f * .8)], fill=(110, 45, 35))
        elif setting in ("forest", "night"):
            d.line([(bx, by), (bx, by - f * .8)], fill=(70, 45, 30), width=max(2, int(f * .1)))
            for i in range(3):
                r, ty = f * (.45 - i * .09), by - f * (.8 + i * .35)
                d.polygon([(bx - r, ty), (bx, ty - f * .55), (bx + r, ty)], fill=(20, 90 + i * 18, 55))
        elif setting in ("mountain", "volcano"):
            d.polygon([(bx - f * .9, by), (bx, by - f * 1.5), (bx + f * .9, by)], fill=tuple(min(255, c + 18) for c in ground))
            if setting == "volcano":
                d.polygon([(bx - f * .2, by - f * 1.17), (bx, by - f * 1.5), (bx + f * .2, by - f * 1.17)], fill=(255, 110, 30))
        else:
            d.arc([bx - f * .6, by - f * .15 + 3 * math.sin(t * 2 + px), bx + f * .6, by + f * .15], 180, 360,
                  fill=(190, 230, 240), width=3)


def effects(d, setting, seed, t):
    """Moving atmosphere: eruption smoke and embers, waves, twinkling stars, drifting leaves."""
    rng = random.Random(seed * 31)
    if setting == "volcano":
        cx, top = W * .5, H * .30
        d.polygon([(cx - 250, H * .52), (cx - 45, top), (cx + 45, top), (cx + 250, H * .52)], fill=(48, 22, 24))
        for i in range(14):
            k = (t * .35 + i / 14) % 1
            r, x, y = 16 + 55 * k, cx + math.sin(i * 2.1 + t) * 40 * k, top - 230 * k
            g = int(55 + 50 * k)
            d.ellipse([x - r, y - r, x + r, y + r], fill=(g, g - 12, g - 10))
        for i in range(40):
            k = (t * rng.uniform(.5, 1.2) + rng.random()) % 1
            x, y = cx + rng.uniform(-170, 170) * k, top - 210 * k + 260 * k * k
            d.ellipse([x - 3, y - 3, x + 3, y + 3], fill=(255, rng.randrange(90, 200), 30))
        d.line([(cx - 4, top), (cx - 40, H * .42), (cx - 30, H * .52)], fill=(255, 110, 30), width=7)
    elif setting == "sea":
        d.ellipse([W * .66, H * .12, W * .66 + 90, H * .12 + 90], fill=(255, 225, 160))
        for row in range(6):
            y0, amp = H * .46 + row * 24, 4 + row * 2.5
            pts = [(x, y0 + amp * math.sin(x / (28 + row * 6) + t * (2 + row * .3) + row)) for x in range(0, W + 12, 12)]
            d.line(pts, fill=(110 + row * 18, 190 + row * 8, 220), width=2 + row // 2)
    elif setting == "night":
        d.ellipse([W * .14, H * .10, W * .14 + 80, H * .10 + 80], fill=(236, 236, 214))
        for i in range(90):
            x, y = rng.randrange(W), rng.randrange(H // 2)
            r = 1 + (math.sin(t * 3 + i) > .6)
            d.ellipse([x - r, y - r, x + r, y + r], fill=(230, 230, 255))
    elif setting in ("forest", "village"):
        for i in range(18):
            k = (t * .12 + rng.random()) % 1
            x, y = (rng.random() * W + math.sin(t * 2 + i) * 25) % W, H * .1 + k * H * .55
            d.ellipse([x - 4, y - 2, x + 4, y + 2], fill=(210, 180, 90))


def stickman(d, cam, J, color, accessory):
    def P(n):
        return cam.project(J[n])

    fx, fy, ff, _ = cam.project((0, 0, 0))
    d.ellipse([fx - ff * .4, fy - ff * .07, fx + ff * .4, fy + ff * .07], fill=(8, 8, 14))
    bones = [("hip", "neck"), ("neck", "elbow_l"), ("elbow_l", "hand_l"), ("neck", "elbow_r"), ("elbow_r", "hand_r"),
             ("hip", "knee_l"), ("knee_l", "foot_l"), ("hip", "knee_r"), ("knee_r", "foot_r")]
    light = tuple(min(255, c + 60) for c in color)
    for a, b in sorted(bones, key=lambda ab: -(P(ab[0])[3] + P(ab[1])[3])):
        pa, pb = P(a), P(b)
        wpx = max(3, int((pa[2] + pb[2]) / 2 * .085))
        for wide, col, off in ((wpx + 5, (12, 10, 18), 0), (wpx, color, 0), (max(1, wpx // 3), light, -(wpx // 4))):
            d.line([(pa[0] + off, pa[1]), (pb[0] + off, pb[1])], fill=col, width=wide)
            for px, py in ((pa[0] + off, pa[1]), (pb[0] + off, pb[1])):
                d.ellipse([px - wide / 2, py - wide / 2, px + wide / 2, py + wide / 2], fill=col)
    x, y, f, _ = P("head")
    r = f * .21
    d.ellipse([x - r - 3, y - r - 3, x + r + 3, y + r + 3], fill=(12, 10, 18))
    for i in range(6):  # sphere shading
        k = 1 - i / 6
        col = tuple(int(c * (.65 + .35 * i / 5)) for c in color)
        cx, cy = x - r * .3 * (1 - k), y - r * .3 * (1 - k)
        d.ellipse([cx - r * k, cy - r * k, cx + r * k, cy + r * k], fill=col)
    for e in (-.33, .33):
        d.ellipse([x + r * e - r * .1, y - r * .1, x + r * e + r * .1, y + r * .15], fill=(20, 16, 26))
    if accessory == "mahkota":
        d.polygon([(x - r * .7, y - r * .8), (x - r * .7, y - r * 1.6), (x - r * .3, y - r * 1.15), (x, y - r * 1.75),
                   (x + r * .3, y - r * 1.15), (x + r * .7, y - r * 1.6), (x + r * .7, y - r * .8)], fill=(255, 196, 40))
    elif accessory == "caping":
        d.polygon([(x - r * 1.6, y - r * .55), (x, y - r * 1.6), (x + r * 1.6, y - r * .55)], fill=(196, 160, 90))
    else:
        d.rectangle([x - r, y - r * .65, x + r, y - r * .38], fill=(200, 30, 40))


def render(shots, durations, characters, out_path, progress=None):
    ch = characters[0]
    proc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                             "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
                             "-crf", "20", "-pix_fmt", "yuv420p", str(out_path)], stdin=subprocess.PIPE)
    try:
        elapsed, written = 0.0, 0
        for shot, dur in zip(shots, durations):
            bg = background(shot["setting"])
            elapsed += dur
            total = max(1, round(elapsed * FPS) - written)  # cumulative rounding keeps audio in sync
            for i in range(total):
                k, t = i / total, i / FPS
                yaw = {"orbit_left": -.35 + .5 * k, "orbit_right": .35 - .5 * k}.get(shot["camera"], 0)
                dist = 4.6 - (1.1 * k if shot["camera"] == "push" else 0)
                if shot["index"] == 0:  # hook: start close, snap back within the first second
                    dist = 4.4 - 1.8 * max(0, 1 - t * 1.6) ** 2
                cam = Camera(yaw, dist)
                img = bg.copy()
                d = ImageDraw.Draw(img)
                effects(d, shot["setting"], shot["index"] + 7, t)
                scenery(d, cam, shot["setting"], shot["index"] + 7, t)
                stickman(d, cam, joints(shot["action"], t), tuple(ch["color"]), ch["accessory"])
                proc.stdin.write(img.tobytes())
            written += total
            if progress:
                progress(shot["index"] + 1, len(shots))
        proc.stdin.close()
        if proc.wait() != 0:
            raise RuntimeError("ffmpeg gagal menyusun animasi")
    finally:
        if proc.poll() is None:
            proc.kill()
