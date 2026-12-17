"""Run selected checks once on a saved scene. A summary marks a complete bundle."""
import sys
sys.dont_write_bytecode = True
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import argparse
from copy import copy
import json
from math import ceil, sqrt

import bpy
import numpy as np

from _scene import arguments, report
from check_contact import contact
from compare_views import compare
from inspect_mesh import inspect_objects
import render_views


def validate_previous(args, scope):
    previous = args.previous
    summary = json.loads((previous / "summary.json").read_text(encoding="utf-8"))
    scene = bpy.context.scene
    context = dict(scene=scene.name, frame=scene.frame_current, layer=bpy.context.view_layer.name,
                   units=scene.unit_settings.system, scale_length=scene.unit_settings.scale_length)
    for key, value in context.items():
        if summary.get(key) != value:
            raise ValueError(f"Different previous {key}")
    old = None
    if scope:
        old = json.loads((previous / "mesh.json").read_text(encoding="utf-8"))
        if old["sha256"] != summary["sha256"] or old["scope"] != scope:
            raise ValueError("Previous mesh source or selection mismatch")
    if args.view:
        views = json.loads((previous / "views" / "views.json").read_text(encoding="utf-8"))
        if views["sha256"] != summary["sha256"]:
            raise ValueError("Previous render source mismatch")
    return old


def changes(old, current, pairs):
    before = {item["name"]: item for item in old["objects"]}
    after = {item["name"]: item for item in current["objects"]}
    fields = ("shape", "transform", "collections", "hide_render")
    modified = {}
    for name in sorted(before.keys() & after.keys()):
        diff = [k for k in fields if before[name][k] != after[name][k]]
        if diff:
            modified[name] = diff
    touched = set(modified) | (before.keys() ^ after.keys())
    groups = {c for n in touched for obj in (before, after) if n in obj for c in obj[n]["collections"]}
    return dict(previous_sha256=old["sha256"], added=sorted(after.keys() - before.keys()),
                removed=sorted(before.keys() - after.keys()), modified=modified,
                affected_collections=sorted(groups),
                related_pairs=[p for p in pairs if touched.intersection(p)])


def sheet(path, rows, columns, edge):
    # Blender image buffers start at the bottom left. Preserve each input's aspect ratio.
    pad = 6
    stride = edge + pad
    height, width = len(rows) * stride + pad, columns * stride + pad
    if height * width > 16_000_000:
        raise ValueError("Reduce --tile or select fewer views")
    canvas = np.full((height, width, 4), .012, dtype=np.float32)
    canvas[:, :, 3] = 1
    for row, paths in enumerate(rows):
        for col, source in enumerate(paths):
            if source is None:
                continue
            image = bpy.data.images.load(str(source.resolve()), check_existing=False)
            try:
                w, h = image.size
                if min(w, h) <= 0:
                    raise ValueError(f"Cannot read image: {source}")
                if max(w, h) > edge:
                    ratio = edge / max(w, h)
                    w, h = max(1, round(w * ratio)), max(1, round(h * ratio))
                    image.scale(w, h)
                x = pad + col * stride + (edge - w) // 2
                y = pad + (len(rows) - 1 - row) * stride + (edge - h) // 2
                pixels = np.empty(w * h * 4, dtype=np.float32)
                image.pixels.foreach_get(pixels)
                canvas[y:y+h, x:x+w] = pixels.reshape(h, w, 4)
            finally:
                bpy.data.images.remove(image)
    output = bpy.data.images.new("Review Grid", width, height, alpha=True)
    try:
        output.pixels.foreach_set(canvas.ravel())
        output.file_format = "PNG"
        output.filepath_raw = str(path.resolve())
        output.save()
    finally:
        bpy.data.images.remove(output)


def render_bundle(args, frames, refs):
    opt = copy(args)
    opt.out = args.out / "views"
    render_views.render(opt, frames)
    folders = [opt.out]
    if args.previous:
        folders.insert(0, args.previous / "views")
        compare(*folders, args.out / "compare.html", list(frames))
    rows = []
    for name in frames:
        row = [folder / (name + ".png") for folder in folders]
        if refs:
            row.insert(0, refs.get(name))
        rows.append(row)
    columns = len(rows[0])
    if columns == 1:
        columns = ceil(sqrt(len(rows)))
        rows = [sum(rows[i:i+columns], []) for i in range(0, len(rows), columns)]
    sheet(args.out / "sheet.png", rows, columns, args.tile)
    return dict(views=list(frames), references={n: str(p) for n, p in refs.items()},
                columns=columns, order=(["reference"] if refs else []) +
                (["previous"] if args.previous else []) + ["current"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mesh", action="store_true", help="Inspect all convertible objects")
    parser.add_argument("--objects", nargs="+", help="Inspect selected objects only")
    parser.add_argument("--contact", nargs=3, action="append", default=[], metavar=("A", "B", "TOLERANCE"))
    parser.add_argument("--previous", type=Path, help="Comparable prior bundle directory")
    parser.add_argument("--reference", action="append", nargs=2, default=[], metavar=("VIEW", "IMAGE"))
    parser.add_argument("--tile", type=int, default=384, help="Sheet cell edge in pixels")
    render_views.add_options(parser, required=False)
    args = arguments(parser)
    inspect = args.mesh or args.objects
    if args.mesh and args.objects:
        parser.error("Choose --mesh or --objects")
    if not (inspect or args.view or args.contact):
        parser.error("Select --mesh, --objects, --contact or --view")
    if args.previous and not (args.previous / "summary.json").is_file():
        parser.error("Expected a complete previous bundle")
    if args.previous and not (inspect or args.view):
        parser.error("--previous requires inspection or views")
    if not 32 <= args.tile <= 2048:
        parser.error("Choose --tile between 32 and 2048")
    frames = render_views.prepare(args) if args.view else {}
    refs = {}
    for key, source in args.reference:
        key = key.lower()
        if key in refs or key not in frames or not Path(source).is_file():
            parser.error("Expected one existing reference per selected view")
        refs[key] = Path(source)

    scope = sorted(args.objects) if args.objects else ("all" if args.mesh else None)
    previous = validate_previous(args, scope) if args.previous else None
    args.out.mkdir(parents=True)
    summary = dict(layer=bpy.context.view_layer.name)
    if inspect:
        data = inspect_objects(args.objects)
        data["scope"] = scope
        report(args.out / "mesh.json", **data)
        summary["mesh"] = dict(objects=len(data["objects"]), triangles=data["triangles"],
                               **{k: sum(item[k] for item in data["objects"])
                                  for k in ("loose_edges", "boundary_edges", "multi_face_edges")})
        if args.previous:
            diff = changes(previous, data, [p[:2] for p in args.contact])
            report(args.out / "changes.json", **diff)
            summary["changes"] = {k: len(diff[k]) for k in ("added", "removed", "modified")}
    if args.contact:
        checks = [contact([a, b], float(tol)) for a, b, tol in args.contact]
        report(args.out / "contacts.json", checks=checks)
        summary["contacts"] = [dict(objects=c["objects"], pairs=c["overlapping_triangle_pairs"],
                                    min_sample=min(c[d]["min_vertex_to_surface"] for d in ("a_to_b", "b_to_a")))
                               for c in checks]
    if frames:
        summary["grid"] = render_bundle(args, frames, refs)
    report(args.out / "summary.json", **summary)
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
