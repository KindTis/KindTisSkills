"""Build geometry from closed sections. No scene reset or implicit unit conversion."""
from math import cos, sin, tau, copysign

import bpy
from mathutils import Vector


def rings(name, rows, *, collection=None, closed=False, smooth=True):
    """Connect corresponding vertices. Use CCW sections looking back along the path."""
    rows = [list(row) for row in rows]
    count = len(rows)
    if count < (3 if closed else 2):
        raise ValueError("Too few sections")
    width = len(rows[0])
    if width < 3 or any(len(row) != width for row in rows):
        raise ValueError("Expected matching sections of at least three points")
    faces = []
    for i in range(count if closed else count - 1):
        a, b = i * width, (i + 1) % count * width
        for j in range(width):
            k = (j + 1) % width
            faces.append((a + j, a + k, b + k, b + j))
    if not closed:
        faces.extend([tuple(reversed(range(width))), tuple(range((count - 1) * width, count * width))])
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([v for row in rows for v in row], [], faces)
    mesh.update()
    if smooth:
        mesh.polygons.foreach_set("use_smooth", [True] * len(faces))
        if not closed:
            mesh.polygons[-1].use_smooth = mesh.polygons[-2].use_smooth = False
    obj = bpy.data.objects.new(name, mesh)
    (collection if collection is not None else bpy.context.collection).objects.link(obj)
    return obj


def sweep(name, sections, *, sides=24, exponent=1, axis=(1, 0, 0), deform=None, **options):
    """Sweep (x,y,z,radius_u,radius_v) sections. deform(index, angle, point) returns a point."""
    sections = list(sections)
    if len(sections) < 2 or sides < 3 or exponent <= 0 or options.get("closed"):
        raise ValueError("Use an open path and positive section exponent")
    centers = [Vector(row[:3]) for row in sections]
    rows = []
    u = Vector(axis)
    for i, center in enumerate(centers):
        a, b = sections[i][3:]
        tangent = centers[min(i + 1, len(centers) - 1)] - centers[max(i - 1, 0)]
        if min(a, b) <= 0 or not tangent.length or (i and center == centers[i-1]):
            raise ValueError("Expected distinct centers and positive radii")
        tangent.normalize()
        if tangent.cross(u).length < 1e-6:
            u = Vector((1, 0, 0) if abs(tangent.x) < .9 else (0, 1, 0))
        v = tangent.cross(u).normalized()
        u = v.cross(tangent)
        row = []
        for j in range(sides):
            angle = tau * j / sides
            x, y = cos(angle), sin(angle)
            point = (center + u * (a * copysign(abs(x) ** exponent, x))
                     + v * (b * copysign(abs(y) ** exponent, y)))
            row.append(deform(i, angle, point) if deform else point)
        rows.append(row)
    return rings(name, rows, **options)
