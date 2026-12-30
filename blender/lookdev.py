"""Cinematic look-development helpers for the Cycles film renderer.

Keeps the renderer CPU/headless friendly and uses Blender-native procedural nodes.
"""
import math
import bpy


def _principled(material):
    if not material or not material.use_nodes:
        return None
    return next((n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)


def add_pbr_surface(material, scale=5.0, strength=0.16):
    """Add subtle procedural roughness + micro-bump without replacing authored shaders."""
    bsdf = _principled(material)
    if bsdf is None:
        return
    nt = material.node_tree
    if nt.nodes.get("IVTECH PBR Noise"):
        return
    tex = nt.nodes.new("ShaderNodeTexNoise")
    tex.name = "IVTECH PBR Noise"
    tex.inputs["Scale"].default_value = scale
    tex.inputs["Detail"].default_value = 5.0
    tex.inputs["Roughness"].default_value = 0.68
    bump = nt.nodes.new("ShaderNodeBump")
    bump.name = "IVTECH PBR Micro Bump"
    bump.inputs["Strength"].default_value = strength
    bump.inputs["Distance"].default_value = 0.045
    nt.links.new(tex.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    rough = nt.nodes.new("ShaderNodeMapRange")
    rough.name = "IVTECH PBR Roughness"
    rough.inputs["From Min"].default_value = 0.0
    rough.inputs["From Max"].default_value = 1.0
    rough.inputs["To Min"].default_value = 0.34
    rough.inputs["To Max"].default_value = 0.92
    nt.links.new(tex.outputs["Fac"], rough.inputs["Value"])
    nt.links.new(rough.outputs["Result"], bsdf.inputs["Roughness"])


def _instanced_scatter(setting):
    """Create deterministic collection instances for small environmental details."""
    if setting not in {"forest", "mountain", "village", "temple", "volcano"}:
        return
    collection = bpy.data.collections.new("IVTECH Procedural Scatter")
    bpy.context.scene.collection.children.link(collection)
    source = bpy.data.collections.new("IVTECH Scatter Sources")
    bpy.context.scene.collection.children.link(source)

    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=1, radius=0.32, location=(0, 0, -1000))
    rock = bpy.context.object
    rock.name = "Scatter Source Rock"
    for c in list(rock.users_collection):
        c.objects.unlink(rock)
    source.objects.link(rock)
    rock_mat = bpy.data.materials.new("IVTECH Procedural Stone")
    rock_mat.diffuse_color = (0.18, 0.20, 0.19, 1)
    rock_mat.use_nodes = True
    rock_mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.12, 0.15, 0.14, 1)
    rock_mat.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.82
    rock.data.materials.append(rock_mat)

    import random
    rng = random.Random(412 + sum(ord(c) for c in setting))
    for i in range(44):
        inst = bpy.data.objects.new(f"Scatter Instance {i:03d}", None)
        collection.objects.link(inst)
        inst.instance_type = "COLLECTION"
        inst.instance_collection = source
        x = rng.uniform(-34, 34)
        y = rng.uniform(8, 76)
        inst.location = (x, y, rng.uniform(-0.15, 0.12))
        s = rng.uniform(0.22, 1.15)
        inst.scale = (s, s * rng.uniform(0.7, 1.25), s)
        inst.rotation_euler[2] = rng.uniform(0, math.tau)


def _volumetric_beams(setting):
    """A restrained world-space haze volume; directional key light reveals its beam."""
    fog = {"volcano": 0.012, "mountain": 0.004, "sea": 0.006, "tsunami": 0.009,
           "lake": 0.004, "temple": 0.006, "village": 0.004, "forest": 0.009,
           "night": 0.006, "deep": 0.014}.get(setting, 0.005)
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 38, 13))
    volume = bpy.context.object
    volume.name = "IVTECH Volumetric Atmosphere"
    volume.scale = (115, 150, 48)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    mat = bpy.data.materials.new("IVTECH Volumetric Scattering")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    scatter = nt.nodes.new("ShaderNodeVolumePrincipled")
    scatter.inputs["Density"].default_value = fog
    scatter.inputs["Anisotropy"].default_value = 0.42
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(scatter.outputs["Volume"], out.inputs["Volume"])
    volume.data.materials.append(mat)
    volume.visible_shadow = False


def _reflection_tuning():
    """Tune water-like surfaces for Cycles planar-style mirror reflections."""
    for material in bpy.data.materials:
        bsdf = _principled(material)
        if bsdf is None or material.name.lower() not in {"water"}:
            continue
        bsdf.inputs["Metallic"].default_value = 0.42
        bsdf.inputs["Roughness"].default_value = 0.075
        if "Coat Weight" in bsdf.inputs:
            bsdf.inputs["Coat Weight"].default_value = 0.32
        if "Coat Roughness" in bsdf.inputs:
            bsdf.inputs["Coat Roughness"].default_value = 0.08


def _compositor(scene):
    scene.use_nodes = True
    nt = scene.node_tree
    nt.nodes.clear()
    layers = nt.nodes.new("CompositorNodeRLayers")
    glare = nt.nodes.new("CompositorNodeGlare")
    glare.glare_type = "FOG_GLOW"
    glare.quality = "MEDIUM"
    glare.threshold = 1.25
    glare.size = 7
    glare.mix = -0.88
    grade = nt.nodes.new("CompositorNodeColorBalance")
    grade.correction_method = "LIFT_GAMMA_GAIN"
    grade.lift = (0.99, 0.985, 0.98)
    grade.gamma = (1.015, 1.0, 0.985)
    grade.gain = (1.035, 1.015, 0.99)
    nt.links.new(layers.outputs["Image"], glare.inputs["Image"])
    nt.links.new(glare.outputs["Image"], grade.inputs["Image"])
    composite = nt.nodes.new("CompositorNodeComposite")
    nt.links.new(grade.outputs["Image"], composite.inputs["Image"])


def configure_scene(scene):
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.max_bounces = max(scene.cycles.max_bounces, 6)
    scene.cycles.glossy_bounces = max(scene.cycles.glossy_bounces, 4)
    scene.view_settings.view_transform = "AgX"
    try:
        scene.view_settings.look = "AgX - Medium High Contrast"
    except Exception:
        pass
    scene.view_settings.exposure = -0.15
    _compositor(scene)
    _reflection_tuning()
    for material in list(bpy.data.materials):
        add_pbr_surface(material, 4.5 if "water" not in material.name.lower() else 2.0,
                        0.10 if "water" in material.name.lower() else 0.14)


def decorate_scene(setting):
    _instanced_scatter(setting)
    _volumetric_beams(setting)
