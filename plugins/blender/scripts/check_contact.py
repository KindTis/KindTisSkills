"""Sample two evaluated surfaces, in world Blender units."""
import sys
sys.dont_write_bytecode = True
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _scene import arguments, geometry, report
import argparse
import bpy
from math import isfinite
from mathutils.bvhtree import BVHTree


def surface(name, graph):
    with geometry(name, graph) as (mesh, world):
        points = [world @ v.co for v in mesh.vertices]
        triangles = [tuple(t.vertices) for t in mesh.loop_triangles]
        if not triangles:
            raise ValueError(f"No surface: {name}")
        tree = BVHTree.FromPolygons(points, triangles, all_triangles=True)
        return tree, [points[i] for i in sorted({i for tri in triangles for i in tri})]


def sample(points, tree, tolerance):
    minimum, near = float("inf"), 0
    for p in points:
        q, _, _, distance = tree.find_nearest(p)
        if q is None:
            raise ValueError("No nearest point, check for degenerate geometry")
        near += distance <= tolerance
        if distance < minimum:
            minimum, pair = distance, [list(p), list(q)]
    return dict(samples=len(points), within_tolerance=near, min_vertex_to_surface=minimum, closest_pair=pair)


def contact(objects, tolerance):
    if not isfinite(tolerance) or tolerance < 0 or len(set(objects)) != 2:
        raise ValueError("Choose distinct objects and a finite nonnegative tolerance")
    graph = bpy.context.evaluated_depsgraph_get()
    (a, pa), (b, pb) = [surface(n, graph) for n in objects]
    hits = a.overlap(b)
    return dict(objects=objects, tolerance=tolerance,
                overlapping_triangle_pairs=len(hits), example_triangle_indices=hits[:5],
                a_to_b=sample(pa, b, tolerance), b_to_a=sample(pb, a, tolerance))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--objects", nargs=2, required=True)
    parser.add_argument("--tolerance", type=float, required=True, help="Nonnegative Blender units")
    args = arguments(parser)
    report(args.out, **contact(args.objects, args.tolerance))
