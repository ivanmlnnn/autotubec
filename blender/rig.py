import bpy, math, bmesh
from mathutils import Vector, Euler

def lin(rgb):
    """0-255 sRGB (or 0-1 sRGB) -> linear 0-1"""
    r = [c / 255 if max(rgb) > 1 else c for c in rgb]
    return tuple(c ** 2.2 for c in r)


def mat(name, rgb, rough=.6, emit=0.0, emit_rgb=None):
    m = bpy.data.materials.new(name); m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*rgb, 1); b.inputs["Roughness"].default_value = rough
    if emit:
        b.inputs["Emission Color"].default_value = (*(emit_rgb or rgb), 1); b.inputs["Emission Strength"].default_value = emit
    return m

def part(kind, loc, scale, m, name, sub=2):
    if kind == "sphere": bpy.ops.mesh.primitive_uv_sphere_add(radius=1, location=loc, segments=24, ring_count=16)
    else: bpy.ops.mesh.primitive_cylinder_add(radius=1, depth=1, location=loc, vertices=24)
    o = bpy.context.active_object; o.scale = scale; o.name = name
    bpy.ops.object.transform_apply(scale=True)
    bpy.ops.object.shade_smooth()
    o.data.materials.append(m)
    return o

def limb(a, b, r0, r1, m, name):
    """tapered capsule between points a,b"""
    a, b = Vector(a), Vector(b); d = b - a; L = d.length
    bpy.ops.mesh.primitive_cone_add(radius1=r0, radius2=r1, depth=L, location=(a + b) / 2, vertices=24)
    o = bpy.context.active_object; o.name = name
    o.rotation_euler = d.to_track_quat("Z", "Y").to_euler()
    bpy.ops.object.transform_apply(rotation=True); bpy.ops.object.shade_smooth()
    o.data.materials.append(m); return o

BONES = {  # name: (parent, head, tail)
 "hips": (None, (0,0,.95), (0,0,1.1)),
 "spine": ("hips", (0,0,1.1), (0,0,1.35)),
 "chest": ("spine", (0,0,1.35), (0,0,1.55)),
 "neck": ("chest", (0,0,1.55), (0,0,1.65)),
 "head": ("neck", (0,0,1.65), (0,0,1.9)),
 "upper_L": ("chest", (.2,0,1.5), (.22,0,1.22)), "fore_L": ("upper_L", (.22,0,1.22), (.24,0,.97)), "hand_L": ("fore_L", (.24,0,.97), (.25,0,.87)),
 "upper_R": ("chest", (-.2,0,1.5), (-.22,0,1.22)), "fore_R": ("upper_R", (-.22,0,1.22), (-.24,0,.97)), "hand_R": ("fore_R", (-.24,0,.97), (-.25,0,.87)),
 "thigh_L": ("hips", (.11,0,.95), (.11,0,.52)), "shin_L": ("thigh_L", (.11,0,.52), (.11,0,.1)), "foot_L": ("shin_L", (.11,0,.1), (.11,-.14,.04)),
 "thigh_R": ("hips", (-.11,0,.95), (-.11,0,.52)), "shin_R": ("thigh_R", (-.11,0,.52), (-.11,0,.1)), "foot_R": ("shin_R", (-.11,0,.1), (-.11,-.14,.04)),
}

def make_human(name, skin, cloth, cloth2, hair, female=False, loc=(0,0,0), scale=1.0, skirt=False, headwrap=None):
    bpy.ops.object.armature_add(location=loc); arm = bpy.context.active_object; arm.name = name + "_rig"
    ad = arm.data; ad.name = name + "_arm"
    bpy.ops.object.mode_set(mode="EDIT")
    for b in list(ad.edit_bones): ad.edit_bones.remove(b)
    for n, (p, h, t) in BONES.items():
        eb = ad.edit_bones.new(n); eb.head = h; eb.tail = t
        if p: eb.parent = ad.edit_bones[p]
    bpy.ops.object.mode_set(mode="OBJECT")
    ms, mc, mc2, mh = mat(name+"s", skin, .55), mat(name+"c", cloth, .8), mat(name+"c2", cloth2, .8), mat(name+"h", hair, .5)
    meshes = []
    def add(o, bone): meshes.append((o, bone)); return o
    sw = .17 if female else .21
    add(part("sphere", (0,0,1.05), (.19 if female else .2,.12,.13), mc2, "pelvis"), "hips")
    add(part("sphere", (0,0,1.33), (sw,.115,.22), mc, "torso"), "chest")
    add(part("sphere", (0,0,1.17), (.17,.105,.15), mc, "belly"), "spine")
    add(limb((0,0,1.55),(0,0,1.68),.055,.05,ms,"neck"), "neck")
    add(part("sphere", (0,0,1.78), (.115,.125,.14), ms, "head"), "head")
    add(part("sphere", (0,.02,1.84), (.125,.13,.12), mh, "hair"), "head")
    if headwrap: add(part("sphere", (0,0,1.86), (.13,.135,.07), mat(name+"w", headwrap, .7), "wrap"), "head")
    for s in "LR":
        sx = 1 if s == "L" else -1
        add(part("sphere", (sx*.22,0,1.5), (.075,.075,.075), mc, "shoulder"+s), "upper_"+s)
        add(limb((sx*.22,0,1.5),(sx*.235,0,1.22),.062,.052,mc,"upper"+s), "upper_"+s)
        add(part("sphere", (sx*.235,0,1.22), (.05,.05,.05), ms, "elbow"+s), "fore_"+s)
        add(limb((sx*.235,0,1.22),(sx*.245,0,.97),.05,.042,ms,"fore"+s), "fore_"+s)
        add(part("sphere", (sx*.25,0,.9), (.045,.035,.06), ms, "hand"+s), "hand_"+s)
        add(limb((sx*.11,0,.95),(sx*.11,0,.52),.085,.065,mc2,"thigh"+s), "thigh_"+s)
        add(part("sphere", (sx*.11,0,.52), (.062,.062,.062), mc2, "knee"+s), "shin_"+s)
        add(limb((sx*.11,0,.52),(sx*.11,0,.1),.062,.05,mc2,"shin"+s), "shin_"+s)
        add(part("sphere", (sx*.11,-.05,.05), (.055,.12,.05), mat(name+"f", (.08,.06,.05), .7), "foot"+s), "foot_"+s)
    if skirt:
        bpy.ops.mesh.primitive_cone_add(radius1=.3, radius2=.17, depth=.55, location=(0,0,.82), vertices=32)
        sk = bpy.context.active_object; sk.name = "skirt"; bpy.ops.object.shade_smooth(); sk.data.materials.append(mc2)
        add(sk, "hips")
    # eyes
    for sx in (-1, 1):
        e = part("sphere", (sx*.045,-.105,1.8), (.024,.016,.03), mat(name+"e", (.02,.02,.02), .2), "eye")
        add(e, "head")
    for o, bone in meshes:
        vg = o.vertex_groups.new(name=bone); vg.add(list(range(len(o.data.vertices))), 1.0, "REPLACE")
        o.parent = arm
        md = o.modifiers.new("arm", "ARMATURE"); md.object = arm
    arm.scale = (scale,)*3
    return arm

def Matrix_translation(v):
    from mathutils import Matrix
    return Matrix.Translation(v)

def pose(arm, **rot):
    """rot: bone=(x,y,z) degrees"""
    for n, e in rot.items():
        pb = arm.pose.bones[n]; pb.rotation_mode = "XYZ"
        pb.rotation_euler = Euler([math.radians(a) for a in e])

def key(arm, frame):
    for pb in arm.pose.bones:
        pb.keyframe_insert("rotation_euler", frame=frame)
    arm.keyframe_insert("location", frame=frame); arm.keyframe_insert("rotation_euler", frame=frame)
