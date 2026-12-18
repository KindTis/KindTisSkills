"""Sample two evaluated surfaces, in world Blender units."""
import sys
sys.dont_write_bytecode = True
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _scene import arguments, geometry, report
import argparse
import bpy
from math import isfinite
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def surface(name, graph):
    with geometry(name, graph) as (mesh, world):
        points = [world @ v.co for v in mesh.vertices]
        triangles = [tuple(t.vertices) for t in mesh.loop_triangles]
        if world.determinant() < 0:
            triangles = [tri[::-1] for tri in triangles]
        if not triangles:
            raise ValueError(f"No surface: {name}")
        tree = BVHTree.FromPolygons(points, triangles, all_triangles=True)
        return tree, [points[i] for i in sorted({i for tri in triangles for i in tri})]


def self_contacts(name):
    """Nonadjacent polygon pairs in one evaluated object, excluding shared vertices."""
    with geometry(name, bpy.context.evaluated_depsgraph_get()) as (mesh, _):
        triangles = [tuple(t.vertices) for t in mesh.loop_triangles]
        if not triangles:
            raise ValueError(f"No surface: {name}")
        tree = BVHTree.FromPolygons([v.co for v in mesh.vertices], triangles, all_triangles=True)
        pairs = set()
        for a, b in tree.overlap(tree):
            i, j = mesh.loop_triangles[a].polygon_index, mesh.loop_triangles[b].polygon_index
            if i != j and set(mesh.polygons[i].vertices).isdisjoint(mesh.polygons[j].vertices):
                pairs.add((min(i, j), max(i, j)))
        return dict(pairs=len(pairs), example_polygon_indices=sorted(pairs)[:10])


def group_contacts(groups, touched=None, prior=None):
    """Report surface intersections within the selected union, once per pair."""
    layer = bpy.context.view_layer.objects
    names = set()
    for name in groups:
        root = bpy.context.scene.collection
        coll = root if name == root.name else bpy.data.collections.get(name)
        if not coll:
            raise ValueError(f"Unknown collection: {name}")
        members = {o.name for o in coll.all_objects if o.name in layer and
                   o.type in {"MESH", "CURVE", "SURFACE", "FONT"}}
        if not members:
            raise ValueError(f"No geometry in view layer: {name}")
        names.update(members)
    graph = bpy.context.evaluated_depsgraph_get()
    # Exact world bounds from the same evaluated surfaces used for overlap.
    cached = prior.get("surface_bounds", {}) if prior and touched is not None else {}
    reused = names.intersection(cached).difference(touched or ())
    old_hits = {tuple(p) for p in prior["intersections"]} if reused else set()
    trees, bounds = {}, {}
    def tree(name):
        if name not in trees:
            trees[name] = surface(name, graph)[0]
        return trees[name]

    for name in sorted(names):
        if name in reused:
            bounds[name] = cached[name]
            continue
        trees[name], points = surface(name, graph)
        axes = list(zip(*points))
        bounds[name] = [list(map(min, axes)), list(map(max, axes))]
    active, hits = [], []
    neighbors = {name: set() for name in names}
    for lo, hi, name in sorted((lo, hi, name) for name, (lo, hi) in bounds.items()):
        active = [item for item in active if item[1][0] >= lo[0]]
        for low, high, other in active:
            if any(high[i] < lo[i] or hi[i] < low[i] for i in (1, 2)):
                continue
            if name in reused and other in reused:
                hit = (other, name) in old_hits
            else:
                hit = tree(name).overlap(tree(other))
            if hit:
                hits.append([other, name])
                neighbors[other].add(name)
                neighbors[name].add(other)
        active.append((lo, hi, name))
    components = []
    remaining = names.copy()
    while remaining:
        stack = [remaining.pop()]
        component = []
        while stack:
            item = stack.pop()
            component.append(item)
            found = neighbors[item] & remaining
            remaining.difference_update(found)
            stack.extend(found)
        components.append(sorted(component))
    components.sort(key=lambda group: (-len(group), group[0]))
    return dict(groups=groups, count=len(names), intersections=hits, components=components,
                surface_bounds=bounds, reused_objects=len(reused),
                without_intersection=sorted(k for k, v in neighbors.items() if not v),
                changed_pairs=[p for p in hits if touched and touched.intersection(p)])


def inside_votes(point, tree, distance):
    """Ray parity hint for closed surfaces. Leave disagreement unresolved."""
    votes = 0
    for direction in RAYS:
        origin = point
        for count in range(64):
            hit, _, _, _ = tree.ray_cast(origin, direction)
            if hit is None:
                votes += count % 2
                break
            # Move past this triangle at float32 world-coordinate precision.
            origin = hit + direction * (max(hit.length, distance) * 1e-6)
        else:
            return None
    return votes


RAYS = tuple(Vector(v).normalized() for v in ((1, .064, .145), (-.29, 1, .28), (.192, -.645, 1)))


def sample(points, tree, tolerance, probe_inside=False):
    minimum, near = float("inf"), 0
    min_offset, behind = float("inf"), 0
    probe = dict(inside=0, outside=0, uncertain=0, max_inside_distance=None)
    for p in points:
        q, normal, _, distance = tree.find_nearest(p)
        if q is None:
            raise ValueError("No nearest point, check for degenerate geometry")
        offset = (p - q).dot(normal)
        behind += offset < -tolerance
        if probe_inside and offset < -tolerance:
            votes = inside_votes(p, tree, distance)
            if votes == len(RAYS):
                probe["inside"] += 1
                probe["max_inside_distance"] = max(probe["max_inside_distance"] or 0, distance)
            elif votes == 0:
                probe["outside"] += 1
            else:
                probe["uncertain"] += 1
        if offset < min_offset:
            min_offset, offset_distance, offset_pair = offset, distance, [list(p), list(q)]
        near += distance <= tolerance
        if distance < minimum:
            minimum, pair = distance, [list(p), list(q)]
    result = dict(samples=len(points), within_tolerance=near, min_vertex_to_surface=minimum, closest_pair=pair,
                  min_normal_offset=min_offset, min_offset_distance=offset_distance,
                  min_offset_pair=offset_pair, behind_tolerance=behind)
    if probe_inside:
        result["behind_probe"] = probe
    return result


def contact(objects, tolerance, probe_inside=False):
    if not isfinite(tolerance) or tolerance < 0 or len(set(objects)) != 2:
        raise ValueError("Choose distinct objects and a finite nonnegative tolerance")
    graph = bpy.context.evaluated_depsgraph_get()
    (a, pa), (b, pb) = [surface(n, graph) for n in objects]
    hits = a.overlap(b)
    return dict(objects=objects, tolerance=tolerance,
                overlapping_triangle_pairs=len(hits), example_triangle_indices=hits[:5],
                a_to_b=sample(pa, b, tolerance, probe_inside), b_to_a=sample(pb, a, tolerance, probe_inside))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--objects", nargs=2, required=True)
    parser.add_argument("--probe-inside", action="store_true")
    parser.add_argument("--tolerance", type=float, required=True, help="Nonnegative Blender units")
    args = arguments(parser)
    report(args.out, **contact(args.objects, args.tolerance, args.probe_inside))
