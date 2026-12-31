"""Blender 4.5 Ultra-HD Leeds City Scene Builder & 4K Cycles Metal GPU Renderer.

Run via Blender CLI:
  /Applications/Blender.app/Contents/MacOS/Blender --background --python blender_leeds_ultra.py -- [--samples 96] [--res 3840x2160] [--views all]

Produces:
  - blender/leeds_ultra_hd.blend   (Complete self-contained PBR scene with botanical instanced trees,
                                    real 1m LiDAR topography & heights, 8K aerial ground/roof maps,
                                    Nishita physical Yorkshire sky, and 7 curated cameras)
  - renders/<camera>.png           (Ultra-HD 4K Cycles Metal GPU renders)
  - previews/Blender-*.jpg         (Compressed preview renders for README & quick inspection)
"""

from __future__ import annotations

import json
import math
import os
import random
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    opts = {
        "samples": 96,
        "width": 3840,
        "height": 2160,
        "views": "all",
        "skip_render": False,
    }
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--samples" and i + 1 < len(argv):
            opts["samples"] = int(argv[i + 1])
            i += 2
        elif a == "--res" and i + 1 < len(argv):
            w, h = argv[i + 1].lower().split("x")
            opts["width"], opts["height"] = int(w), int(h)
            i += 2
        elif a == "--views" and i + 1 < len(argv):
            opts["views"] = argv[i + 1]
            i += 2
        elif a == "--skip-render":
            opts["skip_render"] = True
            i += 1
        else:
            i += 1
    return opts


def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def configure_cycles_metal(scene, width: int, height: int, samples: int):
    scene.render.engine = "CYCLES"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "METAL"
    prefs.get_devices()
    gpu_found = False
    for dev in prefs.devices:
        if dev.type == "METAL":
            dev.use = True
            gpu_found = True
        else:
            dev.use = False
    scene.cycles.device = "GPU" if gpu_found else "CPU"
    print(f"[Blender] Cycles device: {scene.cycles.device} (Metal GPU found: {gpu_found})")

    scene.cycles.samples = samples
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.015
    scene.cycles.use_denoising = True
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.cycles.denoising_input_passes = "RGB_ALBEDO_NORMAL"
    scene.cycles.max_bounces = 8
    scene.cycles.diffuse_bounces = 3
    scene.cycles.glossy_bounces = 4
    scene.cycles.transmission_bounces = 4
    scene.cycles.transparent_max_bounces = 6
    scene.cycles.sample_clamp_direct = 10.0
    scene.cycles.sample_clamp_indirect = 4.0

    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.compression = 15

    # Photorealistic AgX filmic color management (crisp daylight exposure, zero highlight blowout)
    scene.view_settings.view_transform = "AgX"
    try:
        scene.view_settings.look = "AgX - Medium High Contrast"
    except Exception:
        scene.view_settings.look = "None"
    scene.view_settings.exposure = -3.15
    scene.view_settings.gamma = 1.0


def setup_yorkshire_world(scene):
    """Physical Nishita sky matching Leeds (53.801°N) clear afternoon daylight."""
    world = bpy.data.worlds.new("LeedsYorkshireSky")
    scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    sky = nt.nodes.new("ShaderNodeTexSky")
    sky.sky_type = "NISHITA"
    sky.sun_disc = True
    sky.sun_size = math.radians(0.65)
    sky.sun_intensity = 1.0
    sky.sun_elevation = math.radians(33.0)
    sky.sun_rotation = math.radians(152.0)  # Crisp sunny SSW-SW Yorkshire daylight lighting Town Hall, Parkinson & Steps
    sky.altitude = 65.0  # Leeds ~65m ASL
    sky.air_density = 1.15
    sky.dust_density = 0.75
    sky.ozone_density = 1.65

    bg.inputs["Strength"].default_value = 1.0
    nt.links.new(sky.outputs["Color"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])


def load_image(path: Path, colorspace: str = "sRGB"):
    if not path.exists():
        return None
    img = bpy.data.images.load(str(path.resolve()), check_existing=True)
    img.colorspace_settings.name = colorspace
    return img


def add_mix_rgba(nt, blend_type: str, factor: float, a_socket, b_socket):
    """Create a Blender 4.x ShaderNodeMix with explicit RGBA sockets (indices 6, 7 -> output 2)."""
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.blend_type = blend_type
    mix.inputs[0].default_value = factor
    nt.links.new(a_socket, mix.inputs[6])
    nt.links.new(b_socket, mix.inputs[7])
    return mix.outputs[2]


def upgrade_material(mat: bpy.types.Material):
    """Upgrade imported glTF material to full photorealistic Cycles Principled BSDF."""
    name = mat.name.split(".")[0]
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    # Special case 1: High-res Earth ground (full z18 aerial + micro-grain bump + AO)
    if name == "Earth":
        img = load_image(ROOT / "cache/aerial/earth_hd_ao.jpg", "sRGB") or load_image(
            ROOT / "cache/aerial/leeds_esri_z18.jpg", "sRGB"
        )
        tex = nt.nodes.new("ShaderNodeTexImage")
        if img:
            tex.image = img
        tex.interpolation = "Cubic"
        # Subtle micro-asphalt/terrain normal grain
        tc = nt.nodes.new("ShaderNodeTexCoord")
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 420.0
        noise.inputs["Detail"].default_value = 8.0
        noise.inputs["Roughness"].default_value = 0.65
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.14
        bump.inputs["Distance"].default_value = 0.08
        nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])
        nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

        # Deepen aerial ground contrast slightly for realistic tarmac, lawns & paving under AgX
        gam = nt.nodes.new("ShaderNodeGamma")
        gam.inputs["Gamma"].default_value = 1.18
        nt.links.new(tex.outputs["Color"], gam.inputs["Color"])

        # Slight roughness variation by luminance (darker tarmac slightly glossier)
        ramp = nt.nodes.new("ShaderNodeMapRange")
        ramp.inputs["From Min"].default_value = 0.08
        ramp.inputs["From Max"].default_value = 0.65
        ramp.inputs["To Min"].default_value = 0.68
        ramp.inputs["To Max"].default_value = 0.93
        nt.links.new(gam.outputs["Color"], ramp.inputs["Value"])
        nt.links.new(gam.outputs["Color"], bsdf.inputs["Base Color"])
        nt.links.new(ramp.outputs["Result"], bsdf.inputs["Roughness"])
        bsdf.inputs["Specular IOR Level"].default_value = 0.30
        return

    # Special case 2: AerialRoof (full native 6711x7891 real Leeds aerial roofs + AO + roof grain)
    if name == "AerialRoof":
        img = load_image(ROOT / "cache/aerial/aerial_roof_full.jpg", "sRGB") or load_image(
            ROOT / "cache/aerial/leeds_esri_z18.jpg", "sRGB"
        )
        tex = nt.nodes.new("ShaderNodeTexImage")
        if img:
            tex.image = img
        tex.interpolation = "Cubic"

        gam = nt.nodes.new("ShaderNodeGamma")
        gam.inputs["Gamma"].default_value = 1.16
        nt.links.new(tex.outputs["Color"], gam.inputs["Color"])

        ao = nt.nodes.new("ShaderNodeAmbientOcclusion")
        ao.samples = 8
        ao.inputs["Distance"].default_value = 3.5
        col_out = add_mix_rgba(nt, "MULTIPLY", 0.42, gam.outputs["Color"], ao.outputs["Color"])
        nt.links.new(col_out, bsdf.inputs["Base Color"])

        tc = nt.nodes.new("ShaderNodeTexCoord")
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 360.0
        noise.inputs["Detail"].default_value = 8.0
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.22
        bump.inputs["Distance"].default_value = 0.09
        nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])
        nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
        bsdf.inputs["Roughness"].default_value = 0.72
        bsdf.inputs["Specular IOR Level"].default_value = 0.42
        return

    # Special case 3: River Aire & Leeds-Liverpool Canal photorealistic water
    if name == "Canal":
        bsdf.inputs["Base Color"].default_value = (0.008, 0.024, 0.032, 1.0)
        bsdf.inputs["Roughness"].default_value = 0.075
        bsdf.inputs["Metallic"].default_value = 0.02
        bsdf.inputs["IOR"].default_value = 1.333
        if "Coat Weight" in bsdf.inputs:
            bsdf.inputs["Coat Weight"].default_value = 0.90
            bsdf.inputs["Coat Roughness"].default_value = 0.03

        tc = nt.nodes.new("ShaderNodeTexCoord")
        n1 = nt.nodes.new("ShaderNodeTexNoise")
        n1.inputs["Scale"].default_value = 2.4
        n1.inputs["Detail"].default_value = 12.0
        n1.inputs["Roughness"].default_value = 0.62
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.24
        bump.inputs["Distance"].default_value = 0.06
        nt.links.new(tc.outputs["Object"], n1.inputs["Vector"])
        nt.links.new(n1.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
        return

    # Special case 4: Ninety-Nine Steps hedges (Foliage with vertex colors + subsurface scattering)
    if name == "Foliage":
        tex_img = load_image(ROOT / "textures/Foliage.png", "sRGB")
        nrm_img = load_image(ROOT / "textures/Foliage_normal.png", "Non-Color")
        vcol = nt.nodes.new("ShaderNodeVertexColor")
        if tex_img:
            tex = nt.nodes.new("ShaderNodeTexImage")
            tex.image = tex_img
            col_out = add_mix_rgba(nt, "MULTIPLY", 0.92, vcol.outputs["Color"], tex.outputs["Color"])
            nt.links.new(col_out, bsdf.inputs["Base Color"])
        else:
            nt.links.new(vcol.outputs["Color"], bsdf.inputs["Base Color"])
        if nrm_img:
            ntex = nt.nodes.new("ShaderNodeTexImage")
            ntex.image = nrm_img
            nmap = nt.nodes.new("ShaderNodeNormalMap")
            nmap.inputs["Strength"].default_value = 1.1
            nt.links.new(ntex.outputs["Color"], nmap.inputs["Color"])
            nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])
        bsdf.inputs["Roughness"].default_value = 0.62
        if "Subsurface Weight" in bsdf.inputs:
            bsdf.inputs["Subsurface Weight"].default_value = 0.22
            bsdf.inputs["Subsurface Scale"].default_value = 0.08
        return

    # Full PBR textured architectural materials (Albedo + Normal + ORM + Cycles AO)
    alb_path = ROOT / "textures" / f"{name}.png"
    nrm_path = ROOT / "textures" / f"{name}_normal.png"
    orm_path = ROOT / "textures" / f"{name}_orm.png"

    if alb_path.exists():
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = load_image(alb_path, "sRGB")
        tex.interpolation = "Cubic"

        # Multiply crisp Cycles ambient occlusion into crevices/window ledges/cornices
        ao = nt.nodes.new("ShaderNodeAmbientOcclusion")
        ao.samples = 8
        ao.inputs["Distance"].default_value = 2.8
        col_ao = add_mix_rgba(nt, "MULTIPLY", 0.42, tex.outputs["Color"], ao.outputs["Color"])

        if orm_path.exists():
            orm = nt.nodes.new("ShaderNodeTexImage")
            orm.image = load_image(orm_path, "Non-Color")
            sep = nt.nodes.new("ShaderNodeSeparateColor")
            nt.links.new(orm.outputs["Color"], sep.inputs["Color"])

            # Combine texture AO (R) with Cycles AO
            col_ao2 = add_mix_rgba(nt, "MULTIPLY", 0.55, col_ao, sep.outputs["Red"])
            nt.links.new(col_ao2, bsdf.inputs["Base Color"])

            nt.links.new(sep.outputs["Green"], bsdf.inputs["Roughness"])
            nt.links.new(sep.outputs["Blue"], bsdf.inputs["Metallic"])
        else:
            nt.links.new(col_ao, bsdf.inputs["Base Color"])
            bsdf.inputs["Roughness"].default_value = 0.78

        if nrm_path.exists():
            ntex = nt.nodes.new("ShaderNodeTexImage")
            ntex.image = load_image(nrm_path, "Non-Color")
            nmap = nt.nodes.new("ShaderNodeNormalMap")
            nmap.inputs["Strength"].default_value = 1.2
            nt.links.new(ntex.outputs["Color"], nmap.inputs["Color"])
            nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])

        # Architectural glass clearcoat gleam on modern curtain walls & station glass
        if name in ("Curtain", "Steel", "TrainShed", "Arena") and "Coat Weight" in bsdf.inputs:
            bsdf.inputs["Coat Weight"].default_value = 0.55 if name != "Arena" else 0.35
            bsdf.inputs["Coat Roughness"].default_value = 0.05
        return

    # Solid architectural materials (Copper Patina, Gold, Sky Glass, Ashlar Trim, Handrail, etc.)
    solid_presets = {
        "Patina": ((0.16, 0.34, 0.27, 1.0), 0.36, 0.62, 0.25),
        "Gold": ((0.76, 0.54, 0.16, 1.0), 0.22, 0.94, 0.3),
        "Sky": ((0.12, 0.22, 0.32, 1.0), 0.06, 0.35, 0.85),
        "Metal": ((0.48, 0.51, 0.50, 1.0), 0.30, 0.85, 0.15),
        "TrackSteel": ((0.55, 0.54, 0.52, 1.0), 0.28, 0.88, 0.1),
        "CanopyEdge": ((0.52, 0.58, 0.61, 1.0), 0.32, 0.65, 0.2),
        "Handrail": ((0.06, 0.07, 0.07, 1.0), 0.35, 0.75, 0.15),
        "RailSleeve": ((0.45, 0.48, 0.46, 1.0), 0.30, 0.82, 0.1),
        "Charcoal": ((0.06, 0.07, 0.075, 1.0), 0.45, 0.45, 0.0),
        "Flashing": ((0.48, 0.45, 0.40, 1.0), 0.68, 0.18, 0.0),
        "Dial": ((0.88, 0.84, 0.72, 1.0), 0.35, 0.0, 0.2),
        "Clock": ((0.03, 0.035, 0.038, 1.0), 0.32, 0.4, 0.1),
        "LampWhite": ((1.0, 0.94, 0.78, 1.0), 0.2, 0.0, 0.0),
        "Bus": ((0.04, 0.26, 0.22, 1.0), 0.24, 0.25, 0.7),
        "GlassBand": ((0.04, 0.08, 0.11, 1.0), 0.06, 0.2, 0.8),
        "Cream": ((0.82, 0.78, 0.70, 1.0), 0.30, 0.1, 0.5),
        "Platform": ((0.54, 0.51, 0.46, 1.0), 0.82, 0.0, 0.0),
        "Kerb": ((0.42, 0.39, 0.34, 1.0), 0.84, 0.0, 0.0),
        "Ridge": ((0.18, 0.17, 0.16, 1.0), 0.78, 0.05, 0.0),
        "TreadEdge": ((0.64, 0.60, 0.54, 1.0), 0.82, 0.0, 0.0),
        "Ledger": ((0.36, 0.31, 0.26, 1.0), 0.84, 0.0, 0.0),
        "Tile": ((0.35, 0.16, 0.12, 1.0), 0.76, 0.0, 0.0),
        "Cooling": ((0.28, 0.28, 0.26, 1.0), 0.55, 0.45, 0.0),
        "Silver": ((0.52, 0.55, 0.56, 1.0), 0.28, 0.82, 0.2),
        "Board": ((0.24, 0.16, 0.10, 1.0), 0.85, 0.0, 0.0),
        "PathLight": ((0.05, 0.06, 0.07, 1.0), 0.40, 0.70, 0.0),
        "Bark": ((0.14, 0.10, 0.07, 1.0), 0.90, 0.0, 0.0),
    }
    col, rough, metal, coat = solid_presets.get(name, ((0.5, 0.5, 0.5, 1.0), 0.75, 0.05, 0.0))

    ao = nt.nodes.new("ShaderNodeAmbientOcclusion")
    ao.samples = 8
    ao.inputs["Distance"].default_value = 2.5
    rgb = nt.nodes.new("ShaderNodeRGB")
    rgb.outputs["Color"].default_value = col
    col_out = add_mix_rgba(nt, "MULTIPLY", 0.45, rgb.outputs["Color"], ao.outputs["Color"])
    nt.links.new(col_out, bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metal
    if coat > 0 and "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = coat
        bsdf.inputs["Coat Roughness"].default_value = 0.05

    if name == "LampWhite" and "Emission Strength" in bsdf.inputs:
        bsdf.inputs["Emission Color"].default_value = (1.0, 0.92, 0.72, 1.0)
        bsdf.inputs["Emission Strength"].default_value = 2.5


def create_botanical_tree_prototypes():
    """Create 4 realistic UK urban tree species prototypes (branching trunk + dense leafy canopy).

    Using Blender mesh data-block instancing allows 4,100+ botanical trees with millions of
    effective faces while consuming <15 MB RAM and rendering blazingly fast on Metal GPU.
    """
    # Shared realistic bark material
    bark_mat = bpy.data.materials.new("TreeBark_Botanical")
    bark_mat.use_nodes = True
    nt = bark_mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (0.11, 0.08, 0.055, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.92
    tc = nt.nodes.new("ShaderNodeTexCoord")
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 22.0
    noise.inputs["Detail"].default_value = 8.0
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.35
    nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    # Shared botanical foliage material with per-instance Object Info random Yorkshire green tints
    leaf_mat = bpy.data.materials.new("TreeLeaf_Botanical")
    leaf_mat.use_nodes = True
    nt = leaf_mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")

    obj_info = nt.nodes.new("ShaderNodeObjectInfo")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.0
    ramp.color_ramp.elements[0].color = (0.018, 0.054, 0.015, 1.0)  # Deep English oak forest green
    e1 = ramp.color_ramp.elements.new(0.35)
    e1.color = (0.032, 0.078, 0.022, 1.0)  # Lush Yorkshire plane tree green
    e2 = ramp.color_ramp.elements.new(0.72)
    e2.color = (0.048, 0.095, 0.026, 1.0)  # Sunlit park sycamore green
    ramp.color_ramp.elements[1].position = 1.0
    ramp.color_ramp.elements[1].color = (0.064, 0.088, 0.024, 1.0)  # Warm natural olive foliage

    nt.links.new(obj_info.outputs["Random"], ramp.inputs["Fac"])

    # Fine organic leaf variation + strong interior AO for authentic airy feathery tree canopies!
    geom_tc = nt.nodes.new("ShaderNodeTexCoord")
    n_leaf = nt.nodes.new("ShaderNodeTexNoise")
    n_leaf.inputs["Scale"].default_value = 14.0
    n_leaf.inputs["Detail"].default_value = 8.0
    nt.links.new(geom_tc.outputs["Object"], n_leaf.inputs["Vector"])
    col_var = add_mix_rgba(nt, "OVERLAY", 0.45, ramp.outputs["Color"], n_leaf.outputs["Color"])

    ao = nt.nodes.new("ShaderNodeAmbientOcclusion")
    ao.samples = 6
    ao.inputs["Distance"].default_value = 2.2
    col_ao = add_mix_rgba(nt, "MULTIPLY", 0.65, col_var, ao.outputs["Color"])
    nt.links.new(col_ao, bsdf.inputs["Base Color"])

    bump_l = nt.nodes.new("ShaderNodeBump")
    bump_l.inputs["Strength"].default_value = 0.55
    bump_l.inputs["Distance"].default_value = 0.08
    nt.links.new(n_leaf.outputs["Fac"], bump_l.inputs["Height"])
    nt.links.new(bump_l.outputs["Normal"], bsdf.inputs["Normal"])

    bsdf.inputs["Roughness"].default_value = 0.72
    if "Subsurface Weight" in bsdf.inputs:
        bsdf.inputs["Subsurface Weight"].default_value = 0.16
        bsdf.inputs["Subsurface Scale"].default_value = 0.06

    prototypes = []
    species_specs = [
        # (name, crown_boughs, micro_tufts_per_bough, crown_aspect_z, spread, seed)
        ("ProtoTree_Oak", 16, 18, 0.84, 1.04, 101),
        ("ProtoTree_Plane", 18, 18, 1.02, 0.96, 202),
        ("ProtoTree_Birch", 15, 16, 1.24, 0.70, 303),
        ("ProtoTree_Maple", 16, 18, 0.92, 0.90, 404),
    ]

    for sp_name, n_boughs, n_tufts, z_aspect, spread, seed in species_specs:
        r = random.Random(seed)
        mesh = bpy.data.meshes.new(sp_name)
        bm = bmesh.new()

        # 1. Tapered main trunk + primary forked limbs
        bmesh.ops.create_cone(
            bm,
            cap_ends=True,
            cap_tris=False,
            segments=7,
            radius1=0.052,
            radius2=0.020,
            depth=0.58,
            matrix=Matrix.Translation((0, 0, 0.27)),
        )
        branch_tips = []
        for b_i in range(6):
            ang = b_i * (2 * math.pi / 6) + r.uniform(-0.35, 0.35)
            tilt = r.uniform(0.40, 0.74)
            blen = r.uniform(0.26, 0.42)
            z_start = r.uniform(0.30, 0.48)
            dir_v = Vector(
                (math.sin(tilt) * math.cos(ang), math.sin(tilt) * math.sin(ang), math.cos(tilt))
            )
            mid = Vector((0, 0, z_start)) + dir_v * (blen * 0.5)
            rot_q = Vector((0, 0, 1)).rotation_difference(dir_v).to_matrix().to_4x4()
            bmesh.ops.create_cone(
                bm,
                cap_ends=True,
                segments=5,
                radius1=0.022,
                radius2=0.007,
                depth=blen,
                matrix=Matrix.Translation(mid) @ rot_q,
            )
            branch_tips.append(Vector((0, 0, z_start)) + dir_v * blen)

        trunk_face_count = len(bm.faces)

        # 2. Feathery botanical crown: 250-320 small angular multi-faceted leaf tufts
        # arranged around natural branch boughs (crisp airy silhouette, ZERO bubble look!)
        bough_centers = list(branch_tips)
        while len(bough_centers) < n_boughs:
            u, v = r.random(), r.random()
            theta = 2 * math.pi * u
            phi = math.acos(2 * v - 1)
            rad_s = (0.14 + 0.30 * (r.random() ** 0.6)) * spread
            bough_centers.append(
                Vector(
                    (
                        rad_s * math.sin(phi) * math.cos(theta),
                        rad_s * math.sin(phi) * math.sin(theta),
                        0.64 + rad_s * 0.68 * z_aspect * math.cos(phi),
                    )
                )
            )

        for bc in bough_centers:
            for _ in range(n_tufts):
                # Small scattered twig-leaf cluster around each bough
                off = Vector(
                    (
                        r.gauss(0, 0.085 * spread),
                        r.gauss(0, 0.085 * spread),
                        r.gauss(0, 0.065 * z_aspect),
                    )
                )
                pos = bc + off
                # Keep crown cleanly above lower trunk
                if pos.z < 0.34:
                    pos.z = 0.34 + abs(off.z)
                rad_l = r.uniform(0.036, 0.072) * spread
                sx_l = rad_l * r.uniform(0.85, 1.45)
                sy_l = rad_l * r.uniform(0.85, 1.45)
                sz_l = rad_l * r.uniform(0.42, 0.78)  # Flattened leafy spray orientation!
                rot_m = Euler(
                    (r.uniform(-0.7, 0.7), r.uniform(-0.7, 0.7), r.uniform(0, 6.28))
                ).to_matrix().to_4x4()
                scale_m = Matrix.Diagonal((sx_l, sy_l, sz_l, 1.0))
                ret = bmesh.ops.create_icosphere(
                    bm,
                    subdivisions=0,  # Crisp multi-faceted leaf tufts (12-vert) -> authentic leafy canopy!
                    radius=1.0,
                    matrix=Matrix.Translation(pos) @ rot_m @ scale_m,
                )
                for vert in ret["verts"]:
                    delta = vert.co - pos
                    vert.co = pos + delta * r.uniform(0.72, 1.28)

        for idx_f, f in enumerate(bm.faces):
            f.material_index = 0 if idx_f < trunk_face_count else 1
            f.smooth = False  # Crisp sunlit/shaded leaf micro-facets!

        bm.to_mesh(mesh)
        bm.free()
        mesh.materials.append(bark_mat)
        mesh.materials.append(leaf_mat)
        prototypes.append(mesh)

    return prototypes


def prune_coarse_glb_trees_keep_steps_hedges():
    """Remove coarse WebGL tree/hedge blobs so Blender replaces them with botanical 3D foliage."""
    for obj in list(bpy.data.objects):
        if obj.type != "MESH":
            continue
        mat_names = [m.name.split(".")[0] for m in obj.data.materials if m]
        if any(n in ("Foliage", "Bark") for n in mat_names):
            bpy.data.objects.remove(obj, do_unlink=True)


def add_steps_botanical_hedges(scene, leaf_mat):
    """Build crisp dense botanical privet/ivy hedges flanking Westfield Road Ninety-Nine Steps."""
    map_meta = json.loads((ROOT / "cache/map.json").read_text(encoding="utf8"))
    route = map_meta["steps"]["w444572649"]
    rx0, ry0 = route["start"]
    ru, rv = route["axis"]
    side_x, side_y = -rv, ru
    prof = route["profile"]
    ds = [p[0] for p in prof]
    zs = [p[1] for p in prof]

    def z_at(s_val):
        if s_val <= ds[0]:
            return zs[0]
        if s_val >= ds[-1]:
            return zs[-1]
        for a, b, za, zb in zip(ds, ds[1:], zs, zs[1:]):
            if a <= s_val <= b:
                t = (s_val - a) / max(1e-5, b - a)
                return za + (zb - za) * t
        return zs[-1]

    # High-detail botanical English privet/ivy shrub prototype: woody twigs + 650 real 5cm pointed leaf blades!
    r = random.Random(9901)
    proto = bpy.data.meshes.new("ProtoShrub_Hedge")
    bm = bmesh.new()
    # Core interior foliage mass (small dark core so no gaps show through)
    bmesh.ops.create_icosphere(
        bm,
        subdivisions=2,
        radius=0.34,
        matrix=Matrix.Translation((0, 0, 0.42)) @ Matrix.Diagonal((1.0, 1.0, 1.15, 1.0)),
    )
    # 650 individual crisp pointed leaf blades (4-7 cm) fanning organically over the shrub
    for _ in range(650):
        theta = r.uniform(0, 2 * math.pi)
        phi = math.acos(r.uniform(-0.35, 1.0))
        dist_r = r.uniform(0.24, 0.50)
        pos = Vector(
            (
                dist_r * math.sin(phi) * math.cos(theta),
                dist_r * math.sin(phi) * math.sin(theta),
                0.42 + dist_r * 1.10 * math.cos(phi),
            )
        )
        lw = r.uniform(0.024, 0.042)
        ll = r.uniform(0.055, 0.095)
        rot_m = Euler(
            (r.uniform(-1.1, 1.1), r.uniform(-1.1, 1.1), theta + r.uniform(-0.7, 0.7))
        ).to_matrix().to_4x4()
        mat_l = Matrix.Translation(pos) @ rot_m
        # 4-vertex diamond leaf blade with slight mid-rib crease
        v0 = bm.verts.new(mat_l @ Vector((0.0, 0.0, 0.0)))
        v1 = bm.verts.new(mat_l @ Vector((lw, ll * 0.45, 0.008)))
        v2 = bm.verts.new(mat_l @ Vector((0.0, ll, -0.006)))
        v3 = bm.verts.new(mat_l @ Vector((-lw, ll * 0.45, 0.008)))
        bm.faces.new((v0, v1, v2, v3))

    for f in bm.faces:
        f.smooth = False
    bm.to_mesh(proto)
    bm.free()
    proto.materials.append(leaf_mat)

    col = bpy.data.collections.new("Steps_Botanical_Hedges")
    scene.collection.children.link(col)
    half = 1.56
    s_lo, s_hi = ds[0] + 0.45, ds[-1] - 0.5
    idx = 0
    s_cur = s_lo
    while s_cur < s_hi:
        z = z_at(s_cur)
        for sign in (-1, 1):
            if sign == 1 and 20.0 < s_cur < 23.0:
                continue
            # Keep strictly outside concrete step treads (wall outer edge = half + 0.30)
            for row_off, z_lift in ((0.88, 0.0), (1.45, 0.12)):
                d = sign * (half + row_off + r.uniform(-0.08, 0.14))
                x = rx0 + s_cur * ru + d * side_x
                y = ry0 + s_cur * rv + d * side_y
                obj = bpy.data.objects.new(f"Hedge_{idx:04d}", proto)
                obj.location = (x, y, z - 0.10 + z_lift)
                obj.scale = (r.uniform(0.92, 1.25), r.uniform(0.92, 1.25), r.uniform(1.05, 1.65))
                obj.rotation_euler = (0.0, 0.0, r.uniform(0, 6.28))
                col.objects.link(obj)
                idx += 1
        s_cur += 0.52
    print(f"[Blender] Placed {idx} botanical leaf-blade hedge shrubs along Ninety-Nine Steps.")


def add_botanical_trees(scene):
    trees_path = ROOT / "cache/trees.json"
    if not trees_path.exists():
        print("[Blender] No cache/trees.json found, skipping botanical tree instancing.")
        return
    trees_data = json.loads(trees_path.read_text(encoding="utf8"))
    prototypes = create_botanical_tree_prototypes()
    tree_col = bpy.data.collections.new("Leeds_Botanical_Trees")
    scene.collection.children.link(tree_col)

    r = random.Random(2026)
    for i, (x, y, z, h, rad, sp) in enumerate(trees_data):
        proto = prototypes[sp % len(prototypes)]
        obj = bpy.data.objects.new(f"Tree_{i:04d}", proto)
        obj.location = (x, y, z - 0.35)
        xy_scale = max(2.2, rad * 2.15)
        z_scale = max(3.5, h * 1.04)
        obj.scale = (xy_scale, xy_scale, z_scale)
        obj.rotation_euler = (0.0, 0.0, r.uniform(0.0, 2 * math.pi))
        tree_col.objects.link(obj)
    print(f"[Blender] Instanced {len(trees_data)} botanical 3D trees across 4 UK species.")
    return prototypes[0].materials[1]


def add_horizon_surroundings(scene):
    """Add far-horizon terrain apron around the 6.6 km² model so horizon views never show void."""
    map_json = ROOT / "cache/map.json"
    if not map_json.exists():
        return
    meta = json.loads(map_json.read_text(encoding="utf8"))
    beyond = meta.get("beyond")
    if not beyond:
        return
    import base64

    jpg_path = ROOT / "cache/aerial/horizon_surround.jpg"
    jpg_path.write_bytes(base64.b64decode(beyond["jpg"]))

    grid = beyond["field"]
    ny = len(grid) - 1
    nx = len(grid[0]) - 1
    sx_size, sy_size = meta["size"]  # half-extents X, Y

    mesh = bpy.data.meshes.new("HorizonTerrain")
    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new("UVMap")

    verts = []
    for j in range(ny + 1):
        row = []
        v_coord = 1.0 - j / ny
        y_pos = (0.5 - j / ny) * (sy_size * 10.0)
        for i in range(nx + 1):
            u_coord = i / nx
            x_pos = (i / nx - 0.5) * (sx_size * 10.0)
            edge = max(abs(x_pos / sx_size), abs(y_pos / sy_size))
            z_pos = -120.0 if edge < 0.995 else float(grid[j][i]) - 2.5
            row.append(bm.verts.new((x_pos, y_pos, z_pos)))
        verts.append(row)

    for j in range(ny):
        for i in range(nx):
            f = bm.faces.new((verts[j][i], verts[j + 1][i], verts[j + 1][i + 1], verts[j][i + 1]))
            f.smooth = True
            uvs = [
                (i / nx, 1.0 - j / ny),
                (i / nx, 1.0 - (j + 1) / ny),
                ((i + 1) / nx, 1.0 - (j + 1) / ny),
                ((i + 1) / nx, 1.0 - j / ny),
            ]
            for loop, uv in zip(f.loops, uvs):
                loop[uv_layer].uv = uv

    bm.to_mesh(mesh)
    bm.free()

    mat = bpy.data.materials.new("HorizonSurround")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = load_image(jpg_path, "sRGB")
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.95
    bsdf.inputs["Specular IOR Level"].default_value = 0.1
    mesh.materials.append(mat)

    obj = bpy.data.objects.new("HorizonTerrain", mesh)
    scene.collection.objects.link(obj)


def look_at(cam_obj, target_xyz):
    direction = Vector(target_xyz) - cam_obj.location
    rot_quat = direction.to_track_quat("-Z", "Y")
    cam_obj.rotation_euler = rot_quat.to_euler()


def setup_cameras(scene):
    """Create 7 curated architectural & Google-Maps-3D-equivalent viewpoints across Leeds."""
    cam_col = bpy.data.collections.new("Cameras")
    scene.collection.children.link(cam_col)

    # Read exact Ninety-Nine Steps first-person camera from cache/map.json
    map_meta = json.loads((ROOT / "cache/map.json").read_text(encoding="utf8"))
    route = map_meta["steps"]["w444572649"]
    rx0, ry0 = route["start"]
    ru, rv = route["axis"]
    s0 = route["profile"][0][0] - 1.2
    z0 = route["profile"][0][1]
    side = 0.68
    step_cam_pos = (rx0 + s0 * ru - side * rv, ry0 + s0 * rv + side * ru, z0 + 1.65)
    step_cam_tgt = (rx0 + (s0 + 22.0) * ru, ry0 + (s0 + 22.0) * rv, z0 + 4.4)

    # Note: glTF (gx, gy, gz) -> Blender (East=gx, North=-gz, Elev=gy)
    camera_specs = [
        # 1. Sweeping Google-Maps-3D style aerial panorama of City Centre, Town Hall, Civic Hall & Skyline
        ("01_Leeds_Aerial_Panorama", (580, -820, 420), (140, -120, 22), 36.0),
        # 2. University of Leeds: Parkinson Building Clock Tower, Portico & Brotherton Dome
        ("02_University_Parkinson", (85, 515, 225), (-140, 685, 45), 42.0),
        # 3. Leeds City Centre: Town Hall 68.6m Clock Tower, Civic Hall Twin Towers & Park Square
        ("03_City_Centre_TownHall", (365, -365, 195), (145, -95, 24), 40.0),
        # 4. Leeds Railway Station Vaulted Shed, River Aire, Trinity Dome & Bridgewater Place
        ("04_Railway_Station_Waterfront", (-75, -1030, 235), (205, -695, 16), 36.0),
        # 5. The Triangle & Burley Road + Ninety-Nine Steps Hill
        ("05_The_Triangle_Burley", (-965, 35, 205), (-830, 125, 18), 38.0),
        # 6. First-person architectural walk up Ninety-Nine Steps
        ("06_NinetyNine_Steps_Walk", step_cam_pos, step_cam_tgt, 28.0),
        # 7. High-altitude Top-Down 3D Satellite View (Google Maps 3D comparison)
        ("07_TopDown_GoogleMaps_View", (80, -340, 1680), (80, 10, 10), 42.0),
    ]

    cameras = {}
    for name, pos, tgt, lens in camera_specs:
        cdata = bpy.data.cameras.new(name)
        cdata.lens = lens
        cdata.clip_start = 0.2
        cdata.clip_end = 25000.0
        cobj = bpy.data.objects.new(name, cdata)
        cobj.location = Vector(pos)
        look_at(cobj, tgt)
        cam_col.objects.link(cobj)
        cameras[name] = cobj
    scene.camera = cameras["01_Leeds_Aerial_Panorama"]
    return cameras


def main():
    opts = parse_args()
    clear_scene()
    scene = bpy.context.scene

    glb_path = ROOT / "leeds_realistic_3d.glb"
    if not glb_path.exists():
        raise FileNotFoundError(f"Missing {glb_path}. Run build_leeds_3d.py --hd first.")

    print(f"[Blender] Importing {glb_path} ...")
    bpy.ops.import_scene.gltf(filepath=str(glb_path))

    # Upgrade every material to full Cycles PBR + native 8K aerial + AO + water shader
    print(f"[Blender] Upgrading {len(bpy.data.materials)} materials to Cycles PBR ...")
    for mat in bpy.data.materials:
        upgrade_material(mat)

    # Smooth normals on curved architectural surfaces, domes, terrain & water
    for obj in bpy.data.objects:
        if obj.type == "MESH":
            mat_names = [m.name.split(".")[0] for m in obj.data.materials if m]
            if any(n in ("Earth", "Canal", "Patina", "Sky", "TrainShed", "AerialRoof") for n in mat_names):
                for p in obj.data.polygons:
                    p.use_smooth = True

    # Replace coarse city tree blobs & step hedges with crisp botanical instanced 3D foliage
    prune_coarse_glb_trees_keep_steps_hedges()
    leaf_mat = add_botanical_trees(scene)
    if leaf_mat is not None:
        add_steps_botanical_hedges(scene, leaf_mat)
    add_horizon_surroundings(scene)

    setup_yorkshire_world(scene)
    configure_cycles_metal(scene, opts["width"], opts["height"], opts["samples"])
    cameras = setup_cameras(scene)

    # Save first so make_paths_relative() works cleanly with zero warnings
    out_blend = ROOT / "blender" / "leeds_ultra_hd.blend"
    out_blend.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out_blend), compress=True)
    try:
        bpy.ops.file.make_paths_relative()
        bpy.ops.wm.save_as_mainfile(filepath=str(out_blend), compress=True)
    except Exception:
        pass
    print(f"[Blender] Saved master project: {out_blend} ({out_blend.stat().st_size / 1e6:.1f} MB)")

    if opts["skip_render"]:
        return

    renders_dir = ROOT / "renders"
    renders_dir.mkdir(parents=True, exist_ok=True)
    selected = list(cameras.keys()) if opts["views"] == "all" else [v.strip() for v in opts["views"].split(",")]

    for cam_name in selected:
        if cam_name not in cameras:
            print(f"[Blender] Unknown camera: {cam_name}")
            continue
        scene.camera = cameras[cam_name]
        out_png = renders_dir / f"{cam_name}.png"
        scene.render.filepath = str(out_png)
        print(f"[Blender] Rendering {cam_name} at {opts['width']}x{opts['height']} ({opts['samples']} samples) ...")
        bpy.ops.render.render(write_still=True)
        print(f"[Blender] Saved render: {out_png}")


if __name__ == "__main__":
    main()
