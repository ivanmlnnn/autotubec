# Run: blender -b --factory-startup -P stickman.py -- job.json frames_dir
import json, math, sys
from pathlib import Path
import bpy
from mathutils import Vector

job_path, out_dir = sys.argv[sys.argv.index("--") + 1:][:2]
job = json.loads(Path(job_path).read_text())
sys.path.insert(0, job["app_root"])
from app.render3d import joints, SKY, GROUND  # same poses as the built-in renderer (needs Pillow in Blender's Python)


def lin(c):
    return tuple((v / 255) ** 2.2 for v in c) + (1,)


def material(name, color):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = lin(color)
    return m


bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.engine = "CYCLES"  # works headless without a GPU
scene.cycles.samples = job.get("samples", 16)
scene.render.resolution_x, scene.render.resolution_y = 1080, 1920
scene.world = bpy.data.worlds.new("w")
scene.world.use_nodes = True


def v(p):  # y-up -> Blender z-up
    return Vector((p[0], -p[2], p[1]))


ch = job["characters"][0]
skin = material("hero", ch["color"])
BONES = [("hip", "neck"), ("neck", "elbow_l"), ("elbow_l", "hand_l"), ("neck", "elbow_r"), ("elbow_r", "hand_r"),
         ("hip", "knee_l"), ("knee_l", "foot_l"), ("hip", "knee_r"), ("knee_r", "foot_r")]
limbs = []
for _ in BONES:
    bpy.ops.mesh.primitive_cylinder_add(radius=.055, depth=1)
    o = bpy.context.object
    o.data.materials.append(skin)
    o.rotation_mode = "QUATERNION"
    limbs.append(o)
bpy.ops.mesh.primitive_uv_sphere_add(radius=.21)
head = bpy.context.object
head.data.materials.append(skin)
bpy.ops.object.shade_smooth()
if ch["accessory"] == "mahkota":
    bpy.ops.mesh.primitive_cone_add(radius1=.14, radius2=.2, depth=.14)
    hat = material("gold", (255, 196, 40))
elif ch["accessory"] == "caping":
    bpy.ops.mesh.primitive_cone_add(radius1=.34, depth=.18)
    hat = material("straw", (196, 160, 90))
else:
    bpy.ops.mesh.primitive_torus_add(major_radius=.2, minor_radius=.025)
    hat = material("red", (200, 30, 40))
acc = bpy.context.object
acc.data.materials.append(hat)

bpy.ops.mesh.primitive_plane_add(size=40)
ground = material("ground", GROUND["forest"])
bpy.context.object.data.materials.append(ground)
for i in range(12):
    bpy.ops.mesh.primitive_cone_add(radius1=.45, depth=1.6, location=((-1) ** i * (1.5 + i % 3), 1.5 + i * .5, .8))
    bpy.context.object.data.materials.append(material(f"p{i}", (35, 90, 60)))
bpy.ops.object.light_add(type="SUN", rotation=(math.radians(45), 0, math.radians(35)))
bpy.context.object.data.energy = 3
bpy.ops.object.camera_add()
cam = bpy.context.object
cam.data.lens = 50
scene.camera = cam

FPS = job["fps"]
frame, elapsed = 0, 0.0
for shot, dur in zip(job["shots"], job["durations"]):
    elapsed += dur
    total = max(1, round(elapsed * FPS) - frame)
    scene.world.node_tree.nodes["Background"].inputs["Color"].default_value = lin(SKY[shot["setting"]][1])
    ground.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = lin(GROUND[shot["setting"]])
    for i in range(total):
        k = i / total
        J = joints(shot["action"], i / FPS)
        for o, (a, b) in zip(limbs, BONES):
            d = v(J[b]) - v(J[a])
            o.location = v(J[a]) + d / 2
            o.scale = (1, 1, d.length)
            o.rotation_quaternion = d.to_track_quat("Z", "Y")
        head.location = v(J["head"])
        acc.location = v(J["head"]) + Vector((0, 0, .22 if ch["accessory"] != "ikat_kepala" else .08))
        yaw = {"orbit_left": -.35 + .5 * k, "orbit_right": .35 - .5 * k}.get(shot["camera"], 0)
        dist = 6 - (1.3 * k if shot["camera"] == "push" else 0)
        cam.location = (dist * math.sin(yaw), -dist * math.cos(yaw), 1.5)
        cam.rotation_euler = (Vector((0, 0, 1.05)) - cam.location).to_track_quat("-Z", "Y").to_euler()
        frame += 1
        scene.render.filepath = f"{out_dir}/{frame:06d}.png"
        bpy.ops.render.render(write_still=True)
