"""Inspect evaluated objects in world space without changing the source."""
import sys
sys.dont_write_bytecode = True
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _scene import arguments, geometry, report
import argparse
from array import array
import hashlib
import bpy
from mathutils import Vector


def shape_digest(mesh):
    digest = hashlib.sha256()
    for items, field, kind, width in ((mesh.vertices, "co", "f", 3),
                                     (mesh.edges, "vertices", "i", 2),
                                     (mesh.loops, "vertex_index", "i", 1),
                                     (mesh.polygons, "loop_start", "i", 1)):
        data = array(kind, [0]) * (width * len(items))
        if data:
            items.foreach_get(field, data)
        digest.update(len(items).to_bytes(8, "little"))
        digest.update(data)
    return digest.hexdigest()


def inspect(name, graph):
    obj = bpy.context.view_layer.objects[name]
    with geometry(name, graph) as (mesh, world):
        lo, hi = Vector((float("inf"),) * 3), Vector((-float("inf"),) * 3)
        for vertex in mesh.vertices:
            point = world @ vertex.co
            for i in range(3):
                lo[i] = min(lo[i], point[i])
                hi[i] = max(hi[i], point[i])
        uses = [0] * len(mesh.edges)
        for loop in mesh.loops:
            uses[loop.edge_index] += 1
        return dict(name=name, shape=shape_digest(mesh), transform=[list(row) for row in world],
                    collections=sorted(c.name for c in obj.users_collection), hide_render=obj.hide_render,
                    vertices=len(mesh.vertices), triangles=len(mesh.loop_triangles),
                    bounds=[list(lo), list(hi)] if mesh.vertices else None,
                    boundary_edges=uses.count(1), loose_edges=uses.count(0),
                    multi_face_edges=sum(n > 2 for n in uses), mirrored=world.determinant() < 0)


def inspect_objects(objects=None):
    names = objects or [o.name for o in bpy.context.view_layer.objects
                        if o.type in {"MESH", "CURVE", "SURFACE", "FONT"}]
    if not names or len(set(names)) != len(names):
        raise ValueError("Provide one or more distinct objects")
    graph = bpy.context.evaluated_depsgraph_get()
    items = [inspect(n, graph) for n in names]
    boxes = [o["bounds"] for o in items if o["bounds"]]
    bounds = [[fn(b[side][i] for b in boxes) for i in range(3)]
              for side, fn in enumerate((min, max))] if boxes else None
    return dict(bounds=bounds, triangles=sum(o["triangles"] for o in items), objects=items)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--objects", nargs="+", help="Exact names, default all convertible objects in the view layer")
    args = arguments(parser)
    report(args.out, **inspect_objects(args.objects))
