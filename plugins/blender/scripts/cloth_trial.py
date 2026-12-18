"""Short Blender Cloth trials on static snapshots in a temporary scene."""
from math import isfinite

import bmesh
import bpy


def _check_shell(mesh):
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        if (not all(v.is_manifold for v in bm.verts)
                or not all(e.is_contiguous for e in bm.edges)
                or bm.calc_volume(signed=True) <= 0):
            raise ValueError("Pressure requires a closed, outward-facing shell")
    finally:
        bm.free()


def simulate(panel, pins=None, colliders=(), *, frames=24, margin=0.003,
             pressure=0.0, quality=8, mass=0.3, bending=0.5):
    """Return a new, unlinked mesh in the evaluated panel's local coordinates.

    Pass mesh objects at their current pose and an optional pin group name.
    Use one outward-facing shell for positive pressure. Blender units are
    metres, margin applies to each surface, mass is per vertex. The caller
    owns the result. Inspect for intersections and settling before use.
    """
    if not bpy.app.background:
        raise RuntimeError("Run cloth trials in a background Blender process")
    if (not all(map(isfinite, (mass, bending, margin, pressure)))
            or frames < 2 or quality < 1 or mass <= 0 or not 0 <= bending <= 10000
            or not 0 <= pressure <= 10000 or not 0.001 <= margin <= 1):
        raise ValueError("Invalid cloth trial settings")

    source = bpy.context.evaluated_depsgraph_get()
    scene = bpy.data.scenes.new("Cloth trial")
    temporary = [scene]

    def snapshot(obj):
        if obj.type != 'MESH' or obj.mode != 'OBJECT':
            raise ValueError("Expected a mesh in object mode")
        evaluated = obj.evaluated_get(source)
        mesh = bpy.data.meshes.new_from_object(
            evaluated, preserve_all_data_layers=True, depsgraph=source)
        temporary.append(mesh)
        if not mesh.polygons:
            raise ValueError("Expected a mesh with faces")
        mesh.transform(evaluated.matrix_world)
        copy = bpy.data.objects.new(obj.name, mesh)
        temporary.append(copy)
        scene.collection.objects.link(copy)
        return copy

    try:
        inverse = panel.evaluated_get(source).matrix_world.inverted()
        cloth = snapshot(panel)
        if pressure:
            _check_shell(cloth.data)
        for obj in colliders:
            collision = snapshot(obj).modifiers.new("Support", 'COLLISION')
            collision.settings.thickness_outer = margin

        mod = cloth.modifiers.new("Trial", 'CLOTH')
        settings = mod.settings
        settings.quality = quality
        settings.mass = mass
        settings.bending_stiffness = bending
        settings.use_pressure = pressure > 0
        settings.uniform_pressure_force = pressure
        if pins is not None:
            group = cloth.vertex_groups[pins]
            if not any(g.group == group.index and g.weight > 0
                       for v in cloth.data.vertices for g in v.groups):
                raise ValueError("Pin group has no positive weights")
            settings.vertex_group_mass = group.name
        mod.collision_settings.distance_min = margin
        mod.point_cache.frame_end = frames
        for frame in range(1, frames + 1):
            scene.frame_set(frame)
        graph = scene.view_layers[0].depsgraph
        evaluated = cloth.evaluated_get(graph)
        if (len(evaluated.data.vertices) != len(cloth.data.vertices)
                or not all(isfinite(x) for v in evaluated.data.vertices for x in v.co)):
            raise RuntimeError("Invalid cloth simulation result")
        result = bpy.data.meshes.new_from_object(
            evaluated, preserve_all_data_layers=True, depsgraph=graph)
        result.transform(inverse)
        result.update()
        return result
    finally:
        bpy.data.batch_remove(temporary)
