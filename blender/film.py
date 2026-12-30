"""Real 3D film renderer: Blender (bpy) + Cycles. Rigged characters (armature + FK poses),
heightfield worlds, volumetric-looking sky, moving camera. Run in-process: `import bpy` must work.

render(shots, durations, out_path, progress) -> writes an H.264 mp4 (no audio).
"""
import math, os, subprocess, sys, shutil, tempfile
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import bpy
from mathutils import Vector
from rig import make_human, mat, lin, pose, part, limb

RES = float(os.environ.get("FILM_SCALE", "0.5"))      # 1 = 1080x1920
SAMPLES = int(os.environ.get("FILM_SAMPLES", "10"))
RFPS = int(os.environ.get("FILM_FPS", "15"))           # rendered fps, frame-blended up to 30

OUTFITS = None


def outfits():
    global OUTFITS
    if OUTFITS is None:
        from app import actors
        OUTFITS = actors.OUTFITS
    return OUTFITS


def smooth(x):
    x = min(max(x, 0.), 1.)
    return x * x * (3 - 2 * x)


# ------------------------------------------------------------------ world
SKY = {  # setting: (zenith, horizon, sun_dir_height, sun_strength, sun_color, ground, fog)
    "volcano": ((.05, .03, .06), (.75, .22, .08), .10, 2.5, (1, .5, .25), (.12, .09, .08), .010),
    "mountain": ((.10, .30, .75), (.75, .85, .95), .35, 5.0, (1, .95, .85), (.22, .32, .14), .006),
    "sea": ((.12, .14, .40), (1, .55, .28), .08, 4.0, (1, .62, .35), (.72, .60, .42), .007),
    "tsunami": ((.10, .14, .20), (.45, .50, .52), .35, 1.2, (.8, .85, .9), (.30, .27, .22), .012),
    "lake": ((.15, .40, .85), (.85, .88, .88), .30, 5.0, (1, .95, .85), (.22, .30, .14), .005),
    "temple": ((.30, .40, .75), (1, .72, .45), .14, 4.5, (1, .76, .5), (.40, .36, .26), .007),
    "village": ((.20, .40, .80), (.9, .82, .7), .30, 5.0, (1, .95, .85), (.28, .30, .15), .006),
    "forest": ((.10, .28, .55), (.60, .75, .70), .30, 4.0, (1, .96, .8), (.10, .22, .08), .015),
    "night": ((.01, .02, .06), (.06, .09, .20), .30, 0.9, (.6, .7, 1), (.05, .07, .10), .008),
    "deep": ((.0, .02, .05), (.0, .08, .16), .90, 0.3, (.3, .6, 1), (.02, .05, .08), .03),
}
KNOWN = set(SKY)


def noise2(x, y, seed=0, octaves=5):
    rng = np.random.default_rng(seed)
    out = np.zeros_like(x)
    amp, f = 1., 1.
    for o in range(octaves):
        ph = rng.uniform(0, 6.28, 4)
        out += amp * (np.sin(x * f * .9 + ph[0]) * np.cos(y * f * 1.1 + ph[1]) +
                      np.sin((x + y) * f * .7 + ph[2]) * np.cos((x - y) * f * .8 + ph[3])) * .5
        amp *= .5
        f *= 2.05
    return out


def clear():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    for coll in (bpy.data.meshes, bpy.data.armatures, bpy.data.materials, bpy.data.actions):
        for b in list(coll):
            coll.remove(b)


def make_world(setting):
    zen, hor, sunh, sunk, suncol, ground, fog = SKY[setting]
    w = bpy.data.worlds.get("W") or bpy.data.worlds.new("W")
    bpy.context.scene.world = w
    w.use_nodes = True
    nt = w.node_tree
    nt.nodes.clear()
    tc, sep, ramp, bg, out = (nt.nodes.new(t) for t in (
        "ShaderNodeTexCoord", "ShaderNodeSeparateXYZ", "ShaderNodeValToRGB", "ShaderNodeBackground", "ShaderNodeOutputWorld"))
    nt.links.new(tc.outputs["Generated"], sep.inputs[0])
    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs[1].default_value, mr.inputs[2].default_value = .5, 1.0
    nt.links.new(sep.outputs["Z"], mr.inputs[0])
    ramp.color_ramp.elements[0].color = (*hor, 1)
    ramp.color_ramp.elements[1].color = (*zen, 1)
    ramp.color_ramp.elements[1].position = .75
    nt.links.new(mr.outputs[0], ramp.inputs[0])
    nt.links.new(ramp.outputs[0], bg.inputs[0])
    bg.inputs[1].default_value = 1.0 if setting != "night" else .5
    nt.links.new(bg.outputs[0], out.inputs[0])
    # sun
    bpy.ops.object.light_add(type="SUN")
    s = bpy.context.active_object
    s.data.energy, s.data.color, s.data.angle = sunk * .55, suncol, math.radians(2.5)
    s.rotation_euler = (math.radians(90 - 90 * sunh - 10), 0, math.radians(-35))
    # fill
    bpy.ops.object.light_add(type="AREA", location=(-4, -5, 4))
    f = bpy.context.active_object
    f.data.energy, f.data.size, f.data.color = 260 if setting != "night" else 700, 6, tuple(.5 + .5 * c for c in hor)
    f.rotation_euler = (math.radians(60), 0, math.radians(-40))
    # Local volumetric atmosphere; a broad soft spotlight makes the light shafts readable.
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 48, 12))
    v = bpy.context.active_object
    v.name = "AtmosphereVolume"
    v.scale = (180, 190, 70)
    m = bpy.data.materials.new("AtmosphereVolumeMaterial"); m.use_nodes = True
    nt2 = m.node_tree; nt2.nodes.clear()
    vs, o2 = nt2.nodes.new("ShaderNodeVolumeScatter"), nt2.nodes.new("ShaderNodeOutputMaterial")
    vs.inputs["Density"].default_value = min(max(fog * .18, .0007), .0035)
    vs.inputs["Color"].default_value = (*tuple(.55 + .45 * c for c in hor), 1)
    nt2.links.new(vs.outputs["Volume"], o2.inputs["Volume"])
    v.data.materials.append(m)
    v.visible_shadow = False
    bpy.ops.object.light_add(type="SPOT", location=(-18, 4, 27))
    beam = bpy.context.active_object
    beam.name = "VolumetricKeyBeam"
    beam.data.energy = 1800 if setting != "night" else 950
    beam.data.color = tuple(.65 + .35 * c for c in suncol)
    beam.data.spot_size = math.radians(72)
    beam.data.spot_blend = .72
    beam.data.shadow_soft_size = 2.5
    beam.rotation_euler = (Vector((0, 52, 1)) - beam.location).to_track_quat("-Z", "Y").to_euler()


def heightmesh(name, fx, fcol, size=200., n=150, center=(0, 40), mat_=None):
    xs = np.linspace(-size / 2, size / 2, n) + center[0]
    ys = np.linspace(-size / 2, size / 2, n) + center[1]
    X, Y = np.meshgrid(xs, ys)
    Z = fx(X, Y)
    verts = np.stack([X, Y, Z], -1).reshape(-1, 3)
    faces = [(j * n + i, j * n + i + 1, (j + 1) * n + i + 1, (j + 1) * n + i) for j in range(n - 1) for i in range(n - 1)]
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts.tolist(), [], faces)
    me.update()
    for p in me.polygons:
        p.use_smooth = True
    cols = fcol(X, Y, Z).reshape(-1, 4 if fcol(X[:1, :1], Y[:1, :1], Z[:1, :1]).shape[-1] == 4 else 3)
    attr = me.color_attributes.new("Col", "FLOAT_COLOR", "POINT")
    flat = np.ones((len(verts), 4), np.float32)
    flat[:, :cols.shape[1]] = cols
    attr.data.foreach_set("color", flat.ravel())
    ob = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(ob)
    ob.data.materials.append(mat_)
    return ob


def terrain_mat(emit_from_alpha=False, rough=.95):
    m = bpy.data.materials.new("terrain"); m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    ca = nt.nodes.new("ShaderNodeAttribute"); ca.attribute_name = "Col"
    nt.links.new(ca.outputs["Color"], b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = rough
    if emit_from_alpha:
        nt.links.new(ca.outputs["Color"], b.inputs["Emission Color"])
        nt.links.new(ca.outputs["Alpha"], b.inputs["Emission Strength"])
    return m


def water(level, color, rough=.08, size=400, k=0):
    bpy.ops.mesh.primitive_plane_add(size=size, location=(0, 60, level))
    o = bpy.context.active_object
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.subdivide(number_cuts=90)
    bpy.ops.object.mode_set(mode="OBJECT")
    m = bpy.data.materials.new("water"); m.use_nodes = True
    nt = m.node_tree; b = nt.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*color, 1)
    # Cycles path tracing supplies true ray-traced planar surface reflections.
    b.inputs["Roughness"].default_value = min(rough, .035)
    b.inputs["Metallic"].default_value = .48
    for socket, value in (("Coat Weight", .38), ("Clearcoat", .38), ("Coat Roughness", .08), ("Clearcoat Roughness", .08)):
        if socket in b.inputs:
            b.inputs[socket].default_value = value
    noi = nt.nodes.new("ShaderNodeTexNoise"); noi.inputs["Scale"].default_value = 2.2; noi.inputs["Detail"].default_value = 8
    bump = nt.nodes.new("ShaderNodeBump"); bump.inputs["Strength"].default_value = .16; bump.inputs["Distance"].default_value = .035
    nt.links.new(noi.outputs["Fac"], bump.inputs["Height"]); nt.links.new(bump.outputs[0], b.inputs["Normal"])
    o.data.materials.append(m)
    return o


def smoke_plume(pos, scale=1.0):
    m = mat("smoke", (.42, .40, .39), 1.0, emit=.25, emit_rgb=(.5, .45, .42))
    rng = np.random.default_rng(4)
    for i in range(70):
        h = i / 70
        r = (4.0 + 15 * h) * scale
        x = pos[0] + rng.normal(0, 2 + 6 * h) * scale
        z = pos[2] + 5 + h * 70 * scale
        y = pos[1] + rng.normal(0, 2) * scale
        bpy.ops.mesh.primitive_uv_sphere_add(radius=r, location=(x, y, z), segments=16, ring_count=10)
        o = bpy.context.active_object
        o.scale = (1, 1, .8)
        bpy.ops.object.shade_smooth()
        o.data.materials.append(m)


def trees(n, area, hmap, seed=1, kind="pine"):
    """Scatter linked-mesh tree instances: one procedural prototype, many cheap placements."""
    rng = np.random.default_rng(seed)
    mt = mat("trunk", lin((90, 60, 38)), .9)
    mc = mat("leaf", lin((38, 100, 44)), .8)
    bpy.ops.mesh.primitive_cylinder_add(radius=.12, depth=1.6, location=(0, 0, .8), vertices=10)
    prototype = bpy.context.active_object
    prototype.name = "TreePrototype"
    prototype.data.materials.append(mt)
    parts = [prototype]
    if kind == "pine":
        for j in range(3):
            bpy.ops.mesh.primitive_cone_add(radius1=1.0 * (1 - j * .25), depth=1.5,
                                           location=(0, 0, 1.6 + j * .9), vertices=10)
            leaf = bpy.context.active_object
            bpy.ops.object.shade_smooth()
            leaf.data.materials.append(mc)
            parts.append(leaf)
    else:
        bpy.ops.mesh.primitive_uv_sphere_add(radius=1.1, location=(0, 0, 2.2), segments=16, ring_count=10)
        leaf = bpy.context.active_object
        bpy.ops.object.shade_smooth()
        leaf.data.materials.append(mc)
        parts.append(leaf)
    bpy.ops.object.select_all(action="DESELECT")
    for ob in parts:
        ob.select_set(True)
    bpy.context.view_layer.objects.active = prototype
    bpy.ops.object.join()
    prototype.hide_render = True
    prototype.hide_set(True)
    for i in range(n):
        x, y = rng.uniform(area[0], area[1]), rng.uniform(area[2], area[3])
        z = float(hmap(np.array([[x]]), np.array([[y]]))[0, 0])
        scale = float(rng.uniform(.8, 1.7))
        inst = prototype.copy()
        inst.data = prototype.data
        inst.name = f"TreeInstance_{i:03d}"
        bpy.context.collection.objects.link(inst)
        inst.hide_render = False
        inst.hide_set(False)
        inst.location = (x, y, z + .8 * scale)
        inst.scale = (scale, scale, scale)
        inst.rotation_euler[2] = float(rng.uniform(-math.pi, math.pi))


def house(x, y, z, s=1.0, rot=0, wall=(180, 150, 110), roof=(150, 70, 50)):
    mw, mr = mat("wall", lin(wall), .9), mat("roof", lin(roof), .8)
    bpy.ops.mesh.primitive_cube_add(size=1, location=(x, y, z + .8 * s))
    o = bpy.context.active_object; o.scale = (2.4 * s, 2.0 * s, 1.6 * s); o.rotation_euler[2] = rot
    o.data.materials.append(mw)
    bpy.ops.mesh.primitive_cone_add(radius1=1.9 * s, radius2=.05, depth=1.1 * s, location=(x, y, z + 2.1 * s), vertices=4)
    r = bpy.context.active_object; r.rotation_euler[2] = rot + math.pi / 4; r.scale = (1.0, .85, 1)
    r.data.materials.append(mr)


def build(setting):
    """returns dict(ground=height function, extras)"""
    make_world(setting)
    zen, hor, sunh, sunk, suncol, ground, fog = SKY[setting]
    g = np.array(ground, np.float32)
    info = {"water": None}

    def base_noise(X, Y, a=1.0):
        return noise2(X * .06, Y * .06, 3) * a

    if setting == "volcano":
        def hf(X, Y):
            r = np.hypot(X, Y - 72)
            cone = np.clip(31 - r * .82, 0, None)
            crater = np.where(r < 5, -(5 - r) * 1.6, 0)
            return cone + crater + base_noise(X, Y, 1.4) * np.clip(Y / 25, 0, 1)
        def col(X, Y, Z):
            r = np.hypot(X, Y - 72)
            c = np.zeros(X.shape + (4,), np.float32)
            rock = np.array([.10, .07, .06]) * (1 + .5 * noise2(X * .5, Y * .5, 8)[..., None])
            c[..., :3] = np.where((r < 22)[..., None], rock, g * (.8 + .4 * noise2(X * .3, Y * .3, 9)[..., None]))
            streak = (np.abs(np.sin(np.arctan2(X, Y - 72) * 5 + noise2(X * .1, Y * .1, 2) * 2)) > .96) & (r < 24) & (r > 3)
            c[..., :3] = np.where(streak[..., None], (1., .38, .05), c[..., :3])
            c[..., 3] = np.where(streak | (r < 6), 4.0, 0.0)
            return c
        heightmesh("t", hf, col, mat_=terrain_mat(True))
        smoke_plume((0, 72, 31))
    elif setting in ("sea", "tsunami", "lake", "deep"):
        shore = {"sea": 14, "tsunami": 11, "lake": 12, "deep": 0}[setting]

        def hf(X, Y):
            if setting == "deep":
                return -6 + noise2(X * .08, Y * .08, 5) * 1.5
            slope = np.clip((Y - (shore - 4)) / 9, 0, 1)
            land = -2.0 * slope * slope
            far = np.clip((Y - 90) * .30, 0, 60) * (1 + .3 * noise2(X * .05, Y * .05, 6)) if setting == "lake" else 0
            return land + noise2(X * .1, Y * .1, 7) * .06 * (1 - slope) + far
        def col(X, Y, Z):
            c = np.zeros(X.shape + (3,), np.float32)
            sand = np.array([.72, .60, .42]) * (.9 + .2 * noise2(X * 2, Y * 2, 3)[..., None]) if setting != "lake" else g
            c[:] = sand
            if setting == "lake":
                c[:] = np.where((Z > 8)[..., None], np.array([.42, .44, .46]), np.array([.20, .32, .14]))
            if setting == "deep":
                c[:] = np.array([.05, .07, .09])
            return c
        heightmesh("t", hf, col, size=300, center=(0, 60), mat_=terrain_mat())
        if setting == "deep":
            water(2.5, (.0, .12, .2), rough=.3)
        else:
            water(-.7, (.02, .22, .34) if setting != "sea" else (.04, .16, .28))
        if setting == "tsunami":
            info["wave"] = True
    elif setting in ("mountain", "temple", "village", "forest", "night"):
        def hf(X, Y):
            mount = np.clip(26 - np.hypot(X + 14, Y - 70) * .45, 0, None) + np.clip(18 - np.hypot(X - 26, Y - 60) * .4, 0, None)
            hills = np.clip(Y - 28, 0, None) * .08 * (1 + noise2(X * .08, Y * .08, 4))
            flat = np.clip(1 - np.hypot(X, Y) / 9, 0, 1)
            return (mount * (1 + .25 * noise2(X * .15, Y * .15, 12)) + hills) * (1 - flat * .95) + base_noise(X, Y, .4) * (1 - flat)
        def col(X, Y, Z):
            c = np.zeros(X.shape + (3,), np.float32)
            snow = np.array([.9, .92, .96]); rock = np.array([.30, .27, .24])
            gr = g * (.8 + .4 * noise2(X * .4, Y * .4, 9)[..., None])
            c[:] = gr
            c[:] = np.where((Z > 12)[..., None], rock, c)
            c[:] = np.where((Z > 21)[..., None], snow, c) if setting == "mountain" else c
            if setting == "temple":
                c[:] = np.where((np.hypot(X, Y) < 12)[..., None], np.array([.45, .40, .30]), c)
            return c
        heightmesh("t", hf, col, mat_=terrain_mat())
        if setting in ("forest", "mountain", "night"):
            trees(70 if setting != "forest" else 150, (-25, 25, 4, 45), lambda X, Y: hf(X, Y) if True else 0, 2,
                  "pine" if setting != "forest" else "round")
        if setting == "village":
            rng = np.random.default_rng(5)
            cols = [(180, 150, 110), (200, 180, 140), (150, 120, 90), (190, 100, 80)]
            for i in range(22):
                x, y = rng.uniform(-22, 22), rng.uniform(7, 45)
                if abs(x) < 3 and y < 9:
                    continue
                house(x, y, float(hf(np.array([[x]]), np.array([[y]]))[0, 0]), rng.uniform(.8, 1.3), rng.uniform(-.5, .5),
                      cols[i % 4], [(150, 70, 50), (110, 80, 60), (90, 60, 50)][i % 3])
        if setting == "temple":
            ms = mat("stone", lin((170, 150, 120)), .9)
            for i in range(7):
                w = 12 - i * 1.4
                bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 22, .5 + i * 1.0 + .5))
                o = bpy.context.active_object; o.scale = (w, w, 1.0); o.data.materials.append(ms)
            for i in range(4):
                bpy.ops.mesh.primitive_cone_add(radius1=1.3 - i * .25, depth=2.5, location=(0, 22, 8.5 + i * 1.8), vertices=12)
                bpy.context.active_object.data.materials.append(ms)
        if setting == "night":
            bpy.ops.mesh.primitive_uv_sphere_add(radius=3, location=(-12, 120, 55))
            mm = mat("moon", (.95, .95, .9), .6, emit=6.0)
            bpy.context.active_object.data.materials.append(mm)
    info["hf"] = hf if "hf" in dir() else None
    return info


# ------------------------------------------------------------------ rigs and acts
def person(name, outfit, scale=1.0):
    o = outfits()[outfit]
    female = outfit.endswith("_f") or outfit in ("woman", "mother", "queen", "medusa")
    skirt = o.get("skirt") is not None
    hair = lin(o["hair"])
    hat = o.get("hat")
    a = make_human(name, lin(o["skin"]), lin(o["top"]), lin(o["legs"]) if not skirt else lin(o["skirt"]), hair,
                   female=female, skirt=skirt and female, scale=scale,
                   headwrap=lin((200, 150, 60) if hat in ("blangkon", "saluak", "ikat", "tengkuluk") else (230, 200, 80)) if hat in ("blangkon", "saluak", "ikat", "tengkuluk", "crown", "crownlet", "helmet") else None)
    if hat == "caping":
        bpy.ops.mesh.primitive_cone_add(radius1=.34, radius2=.02, depth=.2, location=(0, 0, 1.97))
        c = bpy.context.active_object; c.data.materials.append(mat("caping", lin((200, 170, 90)), .8))
        c.parent = a
        md = c.modifiers.new("arm", "ARMATURE"); md.object = a
        vg = c.vertex_groups.new(name="head"); vg.add(list(range(len(c.data.vertices))), 1, "REPLACE")
    return a


def P(arm, **kw):
    pose(arm, **kw)


def cyc(t, f=1.0, ph=0.0):
    return math.sin(2 * math.pi * (t * f + ph))


def walk(a, t, speed=1.0, run=False, ph=0.0):
    amp = 55 if run else 30
    s = cyc(t, 1.4 * speed if not run else 2.2 * speed, ph)
    c = cyc(t, 1.4 * speed if not run else 2.2 * speed, ph + .25)
    P(a, thigh_L=(amp * s, 0, 0), thigh_R=(-amp * s, 0, 0),
      shin_L=(max(0, -c) * (70 if run else 40), 0, 0), shin_R=(max(0, c) * (70 if run else 40), 0, 0),
      upper_L=(-amp * .8 * s, 0, -6), upper_R=(amp * .8 * s, 0, 6),
      fore_L=(-(40 if run else 15) - 10 * s, 0, 0), fore_R=(-(40 if run else 15) + 10 * s, 0, 0),
      chest=(8 if run else 2, 0, 0), spine=(4 * s, 0, 0), head=(-4, 0, 0))
    a.location.z = (.04 if run else .02) * abs(s)


def stand(a, t, ph=0.0, look=0):
    b = cyc(t, .35, ph)
    P(a, chest=(1.5 * b, 0, 0), head=(0, 0, look), upper_L=(0, 0, -4 + b), upper_R=(0, 0, 4 - b),
      fore_L=(-8, 0, 0), fore_R=(-8, 0, 0))
    a.location.z = 0


def kneel(a, t, ph=0.0, grief=True):
    b = cyc(t, .4, ph)
    P(a, thigh_L=(-95, 0, 0), shin_L=(110, 0, 0), thigh_R=(-35, 0, 0), shin_R=(100, 0, 0),
      spine=(18 + 3 * b, 0, 0), chest=(18, 0, 0), head=(30 + 4 * b, 0, 0),
      upper_L=(-45, 0, 10), fore_L=(-95, 0, 0), upper_R=(-45, 0, -10), fore_R=(-95, 0, 0))
    a.location.z = -.38


def point(a, t, ph=0.0):
    P(a, upper_R=(-85, 0, -20 + 3 * cyc(t, .5, ph)), fore_R=(-6, 0, 0), upper_L=(0, 0, -5), fore_L=(-25, 0, 0),
      chest=(0, 0, 8), head=(-6, 0, 16))
    a.location.z = 0


def flail(a, t, ph=0.0):
    s = cyc(t, 1.7, ph)
    P(a, upper_L=(-150 + 25 * s, 0, -30), upper_R=(-130 - 25 * s, 0, 30), fore_L=(-30, 0, 0), fore_R=(-30, 0, 0),
      thigh_L=(40 * s, 0, 0), thigh_R=(-40 * s, 0, 0), shin_L=(50, 0, 0), shin_R=(50, 0, 0), chest=(10, 0, 10 * s), head=(-18, 0, 0))


def cheer(a, t, ph=0.0):
    s = abs(cyc(t, 1.2, ph))
    P(a, upper_L=(-170, 0, -20), upper_R=(-170, 0, 20), fore_L=(-10, 0, 0), fore_R=(-10, 0, 0), thigh_L=(-8 * s, 0, 0),
      thigh_R=(-8 * s, 0, 0), head=(-10, 0, 0))
    a.location.z = .22 * s


def cower(a, t, ph=0.0):
    P(a, spine=(35, 0, 0), chest=(25, 0, 0), head=(20, 0, 0), upper_L=(-110, 0, 25), upper_R=(-110, 0, -25),
      fore_L=(-120, 0, 0), fore_R=(-120, 0, 0), thigh_L=(-40, 0, 0), thigh_R=(-40, 0, 0), shin_L=(60, 0, 0), shin_R=(60, 0, 0))
    a.location.z = -.2 + .01 * cyc(t, 5, ph)


def pray(a, t, ph=0.0):
    P(a, upper_L=(-55, 0, -8), upper_R=(-55, 0, 8), fore_L=(-95, 0, 25), fore_R=(-95, 0, -25), head=(18, 0, 0), chest=(8, 0, 0))
    a.location.z = 0


def hit(a, t, ph=0.0):  # hammer / dig swing
    s = cyc(t, 1.1, ph)
    P(a, upper_R=(-100 + 80 * s, 0, 0), fore_R=(-60 + 40 * s, 0, 0), upper_L=(-90 + 70 * s, 0, 10), fore_L=(-50, 0, 0),
      spine=(20 + 15 * s, 0, 0), chest=(10 + 10 * s, 0, 0), thigh_L=(-15, 0, 0), thigh_R=(10, 0, 0))
    a.location.z = 0


def swim(a, t, ph=0.0):
    s = cyc(t, .9, ph)
    P(a, upper_L=(-170 + 60 * s, 0, -10), upper_R=(-170 - 60 * s, 0, 10), thigh_L=(14 * s, 0, 0), thigh_R=(-14 * s, 0, 0),
      chest=(0, 0, 0))
    a.rotation_euler[0] = math.radians(-82)


def shield(a, t, ph=0.0):  # hero
    P(a, upper_R=(-140, 0, -10), fore_R=(-10, 0, 0), upper_L=(-40, 0, -30), fore_L=(-70, 0, 0), thigh_L=(-25, 0, 0),
      thigh_R=(20, 0, 0), spine=(5, 0, 0), head=(-6, 0, 10))
    a.location.z = 0


def body_place(a, x, y, face=0.0, z=0.0):
    a.location = (x, y, a.location.z + z)
    a.rotation_euler[2] = math.radians(face)


# acts: fn(shot_ctx) places/poses characters for time t(sec) and k (0..1)
def boom(S, t, k):
    cx = S["rigs"]
    for i, a in enumerate(cx):
        cower(a, t, i * .3) if k > .35 else stand(a, t)
        body_place(a, -.9 + 1.8 * i, 0, 180 + 12 * i)
    flash(S, k)


def flash(S, k):
    lamp = S.get("flash")
    if lamp:
        lamp.data.energy = 5000 * max(0, 1 - abs(k - .35) * 6)


ACTMAP = {}


def run_act(S, act, t, k):
    A = S["rigs"]
    a, b = A[0], A[1]
    for r in A:
        r.rotation_euler = (0, 0, 0); r.location = (0, 0, 0)
    if act == "cheer":
        act = "celebrate"
    if act in ("flee", "swept"):
        for i, r in enumerate(A):
            walk(r, t, 1.0 + .1 * i, run=True, ph=i * .3)
            x = 2.8 - (t * 3.2 + i * 1.3) % 6.0 - 0.0
            body_place(r, x, 1.2 * i, -90)
        if act == "swept":
            for i, r in enumerate(A):
                if k > .5:
                    flail(r, t, i * .3)
                    body_place(r, -1.0 + 2 * k - 1 * i * .3, 1.0 * i, -90)
                    r.location.z = .5 + .3 * math.sin(t * 5 + i)
    elif act in ("mourn",):
        kneel(a, t); kneel(b, t, .4)
        body_place(a, -.8, 0, 35); body_place(b, .7, .4, -35)
        if len(A) > 2:
            stand(A[2], t); body_place(A[2], 1.8, 1.8, -140)
    elif act in ("pray",):
        for i, r in enumerate(A):
            pray(r, t, i * .3); body_place(r, -.8 + 1.6 * i, 0, 180)
    elif act in ("watch", "travel", "sail"):
        v = S.get("variant", 0) % 3
        if act == "travel" or v == 1:
            walk(a, t, .9); body_place(a, 0, -4 + 8 * k, 0) if False else body_place(a, -1.5 + 3 * k, 0, 0)
            a.rotation_euler[2] = math.radians(-90 + 180 * 0)
            body_place(a, -3 + 6 * k, 0, -90)
            walk(b, t, .9, ph=.4); body_place(b, -3.9 + 6 * k, .9, -90)
        elif v == 0:
            point(a, t); stand(b, t, .3, look=0)
            body_place(a, -.8, 0, 160); body_place(b, .8, .3, 200)
        else:
            stand(a, t, .1, look=0); point(b, t, .3)
            body_place(a, .6, 0, 190); body_place(b, -.8, .4, 160)
    elif act in ("boom",):
        boom(S, t, k)
    elif act in ("build", "dig"):
        hit(a, t); hit(b, t, .5)
        body_place(a, -.8, 0, 120); body_place(b, .9, .4, 240)
    elif act in ("celebrate",):
        for i, r in enumerate(A):
            cheer(r, t, i * .35); body_place(r, -.9 + 1.8 * i, 0, 180)
    elif act in ("dive", "fish"):
        swim(a, t); body_place(a, 0, 1 + 5 * k, 0); a.location.z = -.4
        swim(b, t, .5); body_place(b, 1.2, 3 + 4 * k, 0); b.location.z = -.4
    elif act in ("cold", "stone", "gaze", "medusa", "hero", "queen", "meet", "reject", "bite", "komodo", "dragonrun", "sink"):
        if act in ("hero",):
            shield(a, t); stand(b, t, .2); body_place(a, -.7, 0, 160); body_place(b, 1.0, 1.0, 200)
        elif act in ("meet", "reject", "queen"):
            stand(a, t); point(b, t) if act == "reject" else stand(b, t, .3)
            body_place(a, -.8, 0, 90); body_place(b, .8, 0, -90)
        elif act in ("cold",):
            for i, r in enumerate(A):
                cower(r, t, i * .3); body_place(r, -.8 + 1.6 * i, 0, 180)
        elif act in ("stone", "gaze", "medusa"):
            stand(a, 0); stand(b, t, .2); body_place(a, -.9, 0, 120); body_place(b, .9, 0, 240)
        else:
            walk(a, t, 1.0, run=True); body_place(a, 3 - 6 * k, 0, -90)
            cower(b, t); body_place(b, 0, 2.0, 200)
    else:
        stand(a, t); stand(b, t, .3); body_place(a, -.8, 0, 190); body_place(b, .8, .3, 170)


# ------------------------------------------------------------------ camera
FRAME = {"volcano": (3.2, 1.4), "mountain": (2.2, 1.2), "temple": (2.6, 1.3), "tsunami": (1.8, 1.1), "sea": (1.5, 1.0)}


def camera_for(setting, move, k, t, variant):
    e = smooth(k)
    fz, fr = FRAME.get(setting, (1.4, 1.0))
    tx, ty, tz = 0, 0, fz
    if move == "orbit_left":
        yaw = math.radians(-35 + 70 * e)
    elif move == "orbit_right":
        yaw = math.radians(35 - 70 * e)
    else:
        yaw = math.radians((-12 if variant % 2 else 14) + 8 * math.sin(k * 3))
    if move in ("push", "push_in", "dolly_in", "zoom_in"):
        r = 5.4 - 1.8 * e
    elif move in ("pull_back", "dolly_out", "zoom_out"):
        r = 3.4 + 2.0 * e
    else:
        r = 4.4 + .6 * (1 - e)
    h = 1.2 + .5 * (1 - e) + .1 * math.sin(t * .6)
    # camera sits in FRONT of the actors (toward -Y) looking at the scene (+Y)
    x, y = tx + r * math.sin(yaw), ty - r * math.cos(yaw)
    return (x * fr, y * fr, h + (fz - 1.2) * .5), (tx, ty + (6 if fz > 2 else 0), tz + .2 * (1 - e))


def look_at(cam, target):
    d = Vector(target) - cam.location
    cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()


def setup_scene(w, h):
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = SAMPLES
    sc.cycles.use_denoising = True
    sc.cycles.use_adaptive_sampling = True
    sc.cycles.max_bounces = 5
    sc.cycles.diffuse_bounces = 2
    sc.cycles.glossy_bounces = 3
    sc.cycles.transmission_bounces = 3
    sc.render.resolution_x, sc.render.resolution_y = w, h
    sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.compression = 1
    # Filmic highlight roll-off with a modern AgX cinematic grade.
    try:
        sc.view_settings.view_transform = "AgX"
        sc.view_settings.look = "AgX - Medium High Contrast"
    except Exception:
        sc.view_settings.view_transform = "Filmic"
    sc.view_settings.exposure = -.25
    sc.view_settings.gamma = 1.0
    sc.render.use_persistent_data = False
    # Emissive surfaces (lava, moon, embers) bloom through a compositor fog-glow pass.
    sc.use_nodes = True
    nt = sc.node_tree
    nt.nodes.clear()
    layers = nt.nodes.new("CompositorNodeRLayers")
    glow = nt.nodes.new("CompositorNodeGlare")
    glow.glare_type = "FOG_GLOW"
    if hasattr(glow, "quality"):
        glow.quality = "MEDIUM"
    if "Threshold" in glow.inputs:
        glow.inputs["Threshold"].default_value = 1.1
    composite = nt.nodes.new("CompositorNodeComposite")
    nt.links.new(layers.outputs["Image"], glow.inputs["Image"])
    nt.links.new(glow.outputs["Image"], composite.inputs["Image"])
    cam = bpy.data.objects.get("Cam")
    return sc


def apply_pbr_textures():
    """Add subtle procedural micro-surface detail without replacing authored palette colors."""
    for material in bpy.data.materials:
        if not material.use_nodes or material.name == "water":
            continue
        nt = material.node_tree
        bsdf = next((node for node in nt.nodes if node.type == "BSDF_PRINCIPLED"), None)
        if not bsdf or bsdf.inputs["Normal"].is_linked:
            continue
        texcoord = nt.nodes.new("ShaderNodeTexCoord")
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 24.0
        noise.inputs["Detail"].default_value = 3.0
        noise.inputs["Roughness"].default_value = .72
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = .12
        bump.inputs["Distance"].default_value = .018
        nt.links.new(texcoord.outputs["Generated"], noise.inputs["Vector"])
        nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])


def render(shots, durations, out_path, progress=None):
    W, H = int(1080 * RES) // 2 * 2, int(1920 * RES) // 2 * 2
    tmp = Path(tempfile.mkdtemp(prefix="film_"))
    sc = bpy.context.scene
    frame_no = 0
    total = sum(durations)
    n_shots = len(shots)
    for si, (shot, dur) in enumerate(zip(shots, durations)):
        clear()
        setting = shot.get("setting") if shot.get("setting") in KNOWN else "mountain"
        info = build(setting)
        setup_scene(W, H)
        bpy.ops.object.camera_add()
        cam = bpy.context.active_object
        cam.data.lens = 32
        cam.data.dof.use_dof = True
        cam.data.dof.aperture_fstop = 4.0
        sc.camera = cam
        o = outfits()
        region = shot.get("region") or "nusantara"
        from app import actors
        c = actors.cast(region, si)
        names = [c["a"], c["b"], "villager2"]
        rigs = [person(f"P{i}", n) for i, n in enumerate(names)]
        S = {"rigs": rigs, "variant": si, "setting": setting}
        apply_pbr_textures()
        extra = None
        if setting in ("tsunami",) or shot.get("act") == "swept":
            bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 60, 8))
            extra = bpy.context.active_object
            extra.scale = (240, 18, 24)
            extra.data.materials.append(mat("wave", (.05, .22, .30), .1))
            bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 60, 31))
            foam = bpy.context.active_object; foam.scale = (240, 20, 3); foam.data.materials.append(mat("foam", (.95, .97, 1), .9, emit=.6))
            extra.parent = None; S["foam"] = foam
        nfr = max(1, int(round(dur * RFPS)))
        move = shot.get("camera") or "orbit_left"
        for f in range(nfr):
            t = f / RFPS
            k = f / max(1, nfr - 1)
            run_act(S, shot.get("act") or "watch", t, k)
            if extra is not None:
                extra.location.y = 60 - 62 * smooth(k * 1.1)
                extra.location.z = 6 + 5 * math.sin(t * 2)
                S["foam"].location = (0, extra.location.y - 1, extra.location.z + 12.5)
            pos, tgt = camera_for(setting, move, k, t, si)
            cam.location = pos
            look_at(cam, tgt)
            cam.data.dof.focus_distance = (Vector(pos) - Vector(tgt)).length
            sc.render.filepath = str(tmp / f"{frame_no:06d}.png")
            bpy.ops.render.render(write_still=True)
            frame_no += 1
        if progress:
            progress(si + 1, n_shots)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(RFPS), "-i", str(tmp / "%06d.png"),
                    "-vf", f"scale=1080:1920:flags=lanczos,fps=30,"
                           "unsharp=5:5:.6,eq=saturation=1.08:contrast=1.04",
                    "-c:v", "libx264", "-crf", "17", "-preset", "veryfast", "-pix_fmt", "yuv420p", str(out_path)], check=True)
    shutil.rmtree(tmp, ignore_errors=True)
    return out_path
