"""Run selected checks once on a saved scene. A summary marks a complete bundle."""
import sys
sys.dont_write_bytecode = True
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import argparse
from collections import Counter
from copy import copy
from shutil import copyfile
import json
from math import ceil, sqrt

import bpy
import numpy as np

from _scene import arguments, report
from check_contact import contact, group_contacts, self_contacts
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
    if (args.view or args.profile) and not args.mesh_only_previous:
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


def collection_counts(data):
    counts = Counter()
    for item in data["objects"]:
        for name in item["collections"]:
            counts[name] += item["triangles"]
    return counts


def sheet(path, rows, columns, edge, reference_boxes):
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
                box = reference_boxes.get(row) if col == 0 else None
                left, top, right, bottom = box or (0, 0, w, h)
                if not (0 <= left < right <= w and 0 <= top < bottom <= h):
                    raise ValueError(f"Reference region outside {w}x{h}: {box}")
                ratio = min(1, edge / max(right - left, bottom - top))
                if ratio < 1:
                    image.scale(max(1, round(w * ratio)), max(1, round(h * ratio)))
                    w, h = image.size
                cw = max(1, round((right - left) * ratio))
                ch = max(1, round((bottom - top) * ratio))
                x0 = min(w - cw, round(left * ratio))
                y0 = max(0, h - round(top * ratio) - ch)
                x = pad + col * stride + (edge - cw) // 2
                y = pad + (len(rows) - 1 - row) * stride + (edge - ch) // 2
                pixels = np.empty(w * h * 4, dtype=np.float32)
                image.pixels.foreach_get(pixels)
                canvas[y:y+ch, x:x+cw] = pixels.reshape(h, w, 4)[y0:y0+ch, x0:x0+cw]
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
    if args.external:
        folders = []
    else:
        render_views.render(opt, frames)
        folders = [opt.out]
    if args.previous and not args.external and not args.mesh_only_previous:
        folders.insert(0, args.previous / "views")
        compare(*folders, args.out / "compare.html", list(frames))
    rows = []
    for name in frames:
        row = list(frames[name]) if args.external else [folder / (name + ".png") for folder in folders]
        if refs:
            row.insert(0, refs.get(name))
        rows.append(row)
    columns = len(rows[0])
    boxes = {i: args.boxes[name] for i, name in enumerate(frames) if name in args.boxes}
    if args.blind:
        folder = args.out / "blind"
        folder.mkdir()
        clean = []
        for i, row in enumerate(rows, 1):
            clean.append([row[0], row[-1]] if refs else [row[-1]])
            copyfile(row[-1], folder / f"view-{i:02d}{row[-1].suffix}")
            if refs and row[0]:
                copyfile(row[0], folder / f"ref-{i:02d}{row[0].suffix}")
        if columns > 1:
            sheet(folder / "sheet.png", clean, len(clean[0]), args.tile, boxes)
    single = columns == 1
    if columns == 1:
        columns = ceil(sqrt(len(rows)))
        rows = [sum(rows[i:i+columns], []) for i in range(0, len(rows), columns)]
    sheet(args.out / "sheet.png", rows, columns, args.tile, boxes)
    if args.blind and single:
        copyfile(args.out / "sheet.png", folder / "sheet.png")
    return dict(views=list(frames), references={n: str(p) for n, p in refs.items()},
                reference_boxes=args.boxes, columns=columns, order=(["reference"] if refs else []) +
                (["previous"] if len(folders) == 2 or args.external_before else []) + ["current"],
                external_unverified={k: list(map(str, v)) for k, v in frames.items()} if args.external else None)


def external_frames(args):
    import re
    def paths(items):
        result = {}
        for key, path in items:
            key = key.lower()
            if not re.fullmatch("[a-z0-9_-]+", key) or key in result or not Path(path).is_file():
                raise ValueError(f"Invalid external view: {key} {path}")
            result[key] = Path(path).resolve()
        return result
    current, prior = paths(args.external), paths(args.external_before)
    if prior and prior.keys() != current.keys():
        raise ValueError("External view IDs must match")
    return {k: [prior[k], p] if prior else [p] for k, p in current.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mesh", action="store_true", help="Inspect all convertible objects")
    parser.add_argument("--objects", nargs="+", help="Inspect selected objects only")
    parser.add_argument("--contact", nargs=3, action="append", default=[], metavar=("A", "B", "TOLERANCE"))
    parser.add_argument("--probe-inside", action="store_true", help="Probe behind-tolerance samples on closed surfaces")
    parser.add_argument("--previous", type=Path, help="Comparable prior bundle directory")
    parser.add_argument("--mesh-only-previous", action="store_true",
                        help="Compare meshes only when expanding beyond prior views")
    parser.add_argument("--reference", action="append", nargs=2, default=[], metavar=("VIEW", "IMAGE"))
    parser.add_argument("--reference-box", action="append", nargs=5, default=[],
                        metavar=("VIEW", "LEFT", "TOP", "RIGHT", "BOTTOM"))
    parser.add_argument("--tile", type=int, default=384, help="Sheet cell edge in pixels")
    parser.add_argument("--blind", action="store_true", help="Separate reference and current views for independent review")
    parser.add_argument("--groups", nargs="+", help="Scan intersections in selected collections")
    parser.add_argument("--self-check", nargs="*", help="Check named objects, or the mesh inspection scope if omitted")
    parser.add_argument("--profile", type=Path)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--only", nargs="+")
    selection.add_argument("--all-views", action="store_true")
    parser.add_argument("--external", action="append", nargs=2, default=[], metavar=("ID", "IMAGE"))
    parser.add_argument("--external-before", action="append", nargs=2, default=[], metavar=("ID", "IMAGE"))
    render_views.add_options(parser, required=False)
    args = arguments(parser)
    if args.probe_inside and not args.contact:
        parser.error("--probe-inside requires --contact")
    inspect = args.mesh or args.objects
    if args.self_check == [] and not inspect:
        parser.error("Use --mesh, --objects or provide names to --self-check")
    if args.mesh and args.objects:
        parser.error("Choose --mesh or --objects")
    if sum(map(bool, [args.view, args.profile, args.external])) > 1:
        parser.error("Choose one of --view, --profile, --external")
    if (args.only or args.all_views) and not args.profile:
        parser.error("--only and --all-views require --profile")
    if args.external_before and not args.external:
        parser.error("--external-before requires --external")
    if args.mesh_only_previous and not (args.previous and inspect and (args.profile or args.view)):
        parser.error("--mesh-only-previous requires --previous, mesh inspection and rendering")
    if not (inspect or args.view or args.profile or args.external or args.contact or args.groups or args.self_check):
        parser.error("Select at least one inspection or view")
    if args.previous and not (args.previous / "summary.json").is_file():
        parser.error("Expected a complete previous bundle")
    if args.previous and not (inspect or args.view or args.profile):
        parser.error("--previous requires inspection or views")
    if not 32 <= args.tile <= 2048:
        parser.error("Choose --tile between 32 and 2048")
    frames = render_views.prepare(args) if args.view else {}
    if args.profile:
        frames = render_views.profiles(args)
        if not args.only and not args.all_views:
            preview = json.loads(args.profile.read_text(encoding="utf-8")).get("preview", list(frames))
            if not isinstance(preview, list) or not preview:
                parser.error("Expected a nonempty preview list")
            frames = {name.lower(): frames[name.lower()] for name in preview}
    if args.external:
        frames = external_frames(args)
    if args.blind and not frames:
        parser.error("--blind requires views")
    refs = {}
    for key, source in args.reference:
        key = key.lower()
        if key in refs or key not in frames or not Path(source).is_file():
            parser.error("Expected one existing reference per selected view")
        refs[key] = Path(source)
    args.boxes = {}
    for key, *coords in args.reference_box:
        key = key.lower()
        if key not in refs or key in args.boxes:
            parser.error("Expected a single region for an existing reference")
        args.boxes[key] = list(map(int, coords))

    scope = sorted(args.objects) if args.objects else ("all" if args.mesh else None)
    previous = validate_previous(args, scope) if args.previous else None
    args.out.mkdir(parents=True)
    summary = dict(layer=bpy.context.view_layer.name)
    touched = None
    if inspect:
        data = inspect_objects(args.objects)
        data["scope"] = scope
        report(args.out / "mesh.json", **data)
        counts = collection_counts(data)
        prior_counts = collection_counts(previous) if previous else Counter()
        report(args.out / "collections.json", triangles=counts,
               delta={k: counts[k] - prior_counts[k] for k in sorted(counts.keys() | prior_counts.keys())
                      if counts[k] != prior_counts[k]} if previous else None)
        summary["mesh"] = dict(objects=len(data["objects"]), triangles=data["triangles"],
                               **{k: sum(item[k] for item in data["objects"])
                                  for k in ("loose_edges", "boundary_edges", "multi_face_edges")})
        if args.previous:
            diff = changes(previous, data, [p[:2] for p in args.contact])
            touched = set(diff["added"]) | set(diff["modified"]) | set(diff["removed"])
            summary["affected_collections"] = diff["affected_collections"]
            report(args.out / "changes.json", **diff)
            summary["changes"] = {k: len(diff[k]) for k in ("added", "removed", "modified")}
    if args.self_check is not None:
        names = args.self_check or [item["name"] for item in data["objects"] if item["triangles"]]
        checks = {name: self_contacts(name) for name in dict.fromkeys(names)}
        if args.self_check:
            summary["self_contacts"] = checks
        else:
            report(args.out / "self_contacts.json", checks=checks)
            summary["self_scan"] = dict(checked=len(checks), skipped=len(data["objects"]) - len(checks),
                                        affected={name: c["pairs"] for name, c in checks.items() if c["pairs"]})
    if args.groups:
        prior = None
        if touched is not None and (args.previous / "groups.json").is_file():
            candidate = json.loads((args.previous / "groups.json").read_text(encoding="utf-8"))
            if set(candidate["groups"]) == set(args.groups) and candidate["sha256"] == diff["previous_sha256"]:
                prior = candidate
        reuse = prior and scope == "all" and prior["blender"] == bpy.app.version_string
        scan = group_contacts(args.groups, touched, prior if reuse else None)
        if prior:
            before = {tuple(sorted(pair)) for pair in prior["intersections"]}
            after = {tuple(sorted(pair)) for pair in scan["intersections"]}
            scan["lost"] = sorted(before - after)
            scan["gained"] = sorted(after - before)
        report(args.out / "groups.json", **scan)
        summary["groups"] = {key: len(scan[key]) for key in
                             ("intersections", "components", "without_intersection", "changed_pairs",
                              "lost", "gained") if key in scan}
    if args.contact:
        checks = [contact([a, b], float(tol), args.probe_inside) for a, b, tol in args.contact]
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
