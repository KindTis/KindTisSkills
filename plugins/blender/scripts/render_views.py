"""Render selected orthographic clay views under a scale-relative studio rig."""
import sys
sys.dont_write_bytecode = True
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _scene import arguments, report
import argparse
import hashlib
from math import isfinite
import re
import json
from copy import copy

import bpy
from mathutils import Matrix, Vector


def add_options(parser, required=True):
    parser.add_argument("--target", type=float, nargs=3, required=required, help="World-space center")
    parser.add_argument("--scale", type=float, required=required, help="Longest frame edge in Blender units")
    parser.add_argument("--view", action="append", nargs=4, required=required, metavar=("ID", "X", "Y", "Z"),
                        help="Repeat for each view. Direction from target to camera.")
    parser.add_argument("--up", nargs=3, type=float, default=[0, 0, 1])
    parser.add_argument("--size", nargs=2, type=int, default=[768, 768])
    parser.add_argument("--samples", type=int, default=6)
    parser.add_argument("--crop", type=int, nargs=4, metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"))


def prepare(args):
    if args.target is None or args.scale is None or not args.view:
        raise ValueError("Rendering requires --target, --scale and --view")
    width, height = args.size
    if not (4 <= width <= 65536 and 4 <= height <= 65536 and 1 <= args.samples <= 16777216):
        raise ValueError("Invalid size or samples")
    if not all(map(isfinite, [*args.target, *args.up, args.scale])) or args.scale <= 0:
        raise ValueError("Expected finite coordinates and positive scale")
    x0, y0, x1, y1 = args.crop or (0, 0, width, height)
    if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
        raise ValueError("Invalid pixel bounds")
    frames = {}
    for name, *xyz in args.view:
        if not re.fullmatch("[a-zA-Z0-9_-]+", name) or name.lower() in frames:
            raise ValueError("Choose distinct alphanumeric view names (also allows _ and -)")
        direction = Vector(tuple(map(float, xyz))).normalized()
        right = Vector(args.up).cross(direction)
        if not all(map(isfinite, direction)) or not right.length > 1e-6:
            raise ValueError("Use nonzero, nonparallel direction and up vectors")
        right.normalize()
        frames[name.lower()] = Matrix((right, direction.cross(right), direction)).transposed()

    return frames


def profiles(args):
    views = json.loads(args.profile.read_text(encoding="utf-8"))["views"]
    frames = {}
    for view in views:
        if set(view) - {"id", "target", "scale", "size", "up", "crop", "direction", "lighting"}:
            raise ValueError(f"Unknown view option: {view}")
        opt = copy(args)
        for key in ("target", "scale", "size", "up", "crop"):
            if key in view:
                setattr(opt, key, view[key])
        opt.lighting = view.get("lighting", "studio")
        if opt.lighting not in ("studio", "rim") or len(opt.target) != 3 or len(opt.up) != 3 or len(view["direction"]) != 3:
            raise ValueError("Invalid lighting or vector size")
        if not all(type(i) is int for i in [*opt.size, *(opt.crop or [])]):
            raise ValueError("Pixel dimensions must be integers")
        opt.view = [[view["id"], *view["direction"]]]
        (name, basis), = prepare(opt).items()
        if name in frames:
            raise ValueError(f"Duplicate view: {name}")
        frames[name] = (basis, opt)
    if not frames:
        raise ValueError("Empty profile")
    if args.only:
        return {key.lower(): frames[key.lower()] for key in args.only}
    return frames


def render(args, frames):
    args.out.mkdir(parents=True)
    scene = bpy.context.scene
    for obj in scene.objects:
        if obj.type == "LIGHT":
            obj.hide_render = True
    r = scene.render
    r.engine = "CYCLES"
    r.use_compositing = r.use_sequencer = r.film_transparent = r.use_stamp = r.use_multiview = False
    r.use_persistent_data = True
    r.use_motion_blur = False
    r.resolution_percentage = 100
    r.pixel_aspect_x = r.pixel_aspect_y = 1
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGB"
    r.image_settings.color_depth = "8"
    r.use_file_extension = True
    scene.cycles.device = "CPU"
    scene.cycles.samples = args.samples
    scene.cycles.max_bounces = 2
    scene.cycles.use_denoising = True
    scene.cycles.use_adaptive_sampling = False
    scene.cycles.seed = 0
    scene.cycles.use_animated_seed = False
    scene.display_settings.display_device = "sRGB"
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.view_settings.exposure = 0
    scene.view_settings.gamma = 1
    scene.view_settings.use_curve_mapping = False
    scene.world = bpy.data.worlds.new("Review")
    scene.world.color = (.22,) * 3
    clay = bpy.data.materials.new("Review")
    shader = clay.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (.24, .24, .24, 1)
    shader.inputs["Roughness"].default_value = .65
    layer = bpy.context.view_layer
    layer.material_override = clay
    layer.use = True
    layer.samples = 0


    def add(data):
        obj = bpy.data.objects.new("Review", data)
        scene.collection.objects.link(obj)
        return obj


    scene.camera = camera = add(bpy.data.cameras.new("Review"))
    camera.data.type = "ORTHO"
    lights = []
    for xyz, size, watts in [((-.8, .9, 1), .9, 32), ((1, .25, .7), 1, 8), ((.5, 1, -.8), .7, 50)]:
        lamp = add(bpy.data.lights.new("Review", "AREA"))
        lights.append((lamp, Vector(xyz), size, watts))

    images = {}
    for name, frame in frames.items():
        basis, opt = frame if isinstance(frame, tuple) else (frame, args)
        lighting = getattr(opt, "lighting", "studio")
        width, height = opt.size
        x0, y0, x1, y1 = opt.crop or (0, 0, width, height)
        r.resolution_x, r.resolution_y = width, height
        r.use_border = r.use_crop_to_border = bool(opt.crop)
        r.border_min_x, r.border_max_x = x0 / width, x1 / width
        r.border_min_y, r.border_max_y = 1 - y1 / height, 1 - y0 / height
        target = Vector(opt.target)
        camera.data.ortho_scale = opt.scale
        camera.data.clip_start = max(.000001, opt.scale * .001)
        camera.data.clip_end = opt.scale * 100
        camera.location = target + basis.col[2] * (4 * opt.scale)
        camera.rotation_euler = basis.to_euler()
        for lamp, xyz, size, watts in lights:
            factor = (2 if xyz.z < 0 else .35) if lighting == "rim" else 1
            lamp.data.size = size * opt.scale
            lamp.data.energy = watts * opt.scale ** 2 * factor
            offset = basis @ xyz
            lamp.location = target + offset * opt.scale
            lamp.rotation_euler = (-offset).to_track_quat("-Z", "Y").to_euler()
        path = args.out.resolve() / (name + ".png")
        r.filepath = str(path)
        bpy.ops.render.render(write_still=True, layer=layer.name)
        images[name] = dict(settings=dict(target=opt.target, scale=opt.scale, size=opt.size,
                                           crop=opt.crop, lighting=lighting), basis=[list(row) for row in basis], sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    # Git checkouts and plugin installations can use different line endings.
    rig_source = Path(__file__).read_bytes().replace(b"\r\n", b"\n")
    report(args.out / "views.json", rig=hashlib.sha256(rig_source).hexdigest(),
           target=args.target, scale=args.scale, size=args.size, crop=args.crop, samples=args.samples,
           layer=layer.name, images=images)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    add_options(parser)
    args = arguments(parser)
    render(args, prepare(args))
