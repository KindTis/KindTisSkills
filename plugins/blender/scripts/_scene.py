"""Shared helpers for read-only background inspections."""
from functools import cache
import hashlib
import json
from pathlib import Path
import sys
from contextlib import contextmanager

import bpy


def arguments(parser):
    parser.add_argument("--out", type=Path, required=True, help="New output path")
    if not bpy.app.background or not bpy.data.filepath or "--" not in sys.argv:
        parser.error("Use blender -b --factory-startup --disable-autoexec FILE --python-exit-code 1 -P SCRIPT -- ...")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    if args.out.exists():
        parser.error(f"Output already exists: {args.out}")
    return args


@cache
def source_hash(source):
    with source.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def report(path, **fields):
    scene = bpy.context.scene
    data = dict(source=Path(bpy.data.filepath).name, sha256=source_hash(Path(bpy.data.filepath)),
                scene=scene.name, frame=scene.frame_current, blender=bpy.app.version_string,
                units=scene.unit_settings.system, scale_length=scene.unit_settings.scale_length, **fields)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
    print("Report:", path)


@contextmanager
def geometry(name, graph):
    obj = bpy.context.view_layer.objects.get(name)
    if obj is None or obj.type not in {"MESH", "CURVE", "SURFACE", "FONT"}:
        raise ValueError(f"Expected a mesh or convertible object in the current view layer: {name}")
    evaluated = obj.evaluated_get(graph)
    mesh = evaluated.to_mesh()
    try:
        yield mesh, evaluated.matrix_world
    finally:
        evaluated.to_mesh_clear()
