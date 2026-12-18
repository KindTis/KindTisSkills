"""Localized relief on an editable mesh, in object space before modifiers."""
import numpy as np


def _unit(vector):
    vector = np.asarray(vector, dtype=float)
    length = np.linalg.norm(vector)
    if vector.shape != (3,) or not np.isfinite(length) or length == 0:
        raise ValueError("Expected a nonzero 3D direction")
    return vector / length


def crease(obj, center, along, outward, *, length, width, depth, reach,
           bank=.55, bend=0, group=None):
    """Carve a tapered groove with a bank on the outward × along side.

    length is tip-to-tip. width controls groove radius. reach bounds the
    thickness affected on each side of the tangent plane. Return vertex count.
    """
    if obj.type != 'MESH' or obj.mode != 'OBJECT':
        raise ValueError("Expected a mesh in object mode")
    mesh = obj.data
    if mesh.users != 1 or mesh.shape_keys or obj.library or mesh.library:
        raise ValueError("Use a single-user local mesh without shape keys")
    if not np.isfinite([length, width, depth, reach, bank, bend]).all() or min(length, width, reach) <= 0:
        raise ValueError("Expected finite parameters and positive dimensions")
    center = np.asarray(center, dtype=float)
    if center.shape != (3,) or not np.isfinite(center).all():
        raise ValueError("Expected a finite center")
    normal = _unit(outward)
    across = _unit(np.cross(normal, _unit(along)))
    tangent = np.cross(across, normal)
    xyz = np.empty((len(mesh.vertices), 3), dtype=np.float32)
    normals = np.empty_like(xyz)
    mesh.vertices.foreach_get("co", xyz.ravel())
    mesh.vertices.foreach_get("normal", normals.ravel())
    delta = xyz - center
    t = (delta @ tangent) * (2 / length)
    z = (delta @ normal) / reach
    facing = normals @ normal
    ids = np.flatnonzero((abs(t) < 1) & (abs(z) < 1) & (facing > 0))
    u = (delta[ids] @ across - bend * t[ids] ** 2) / width
    weight = ((1 - t[ids] ** 2) * (1 - z[ids] ** 2)) ** 2
    weight *= np.minimum(1, 2 * facing[ids]) * np.clip(5 - abs(u), 0, 1)
    if group is not None:
        index = obj.vertex_groups[group].index
        weight *= [next((g.weight for g in mesh.vertices[int(i)].groups if g.group == index), 0)
                   for i in ids]
    offset = depth * weight * (bank * np.exp(-((u - 1.45) / 1.15) ** 2) - np.exp(-u ** 2))
    if not np.any(offset):
        return 0
    xyz[ids] += normals[ids] * offset[:, None]
    mesh.vertices.foreach_set("co", xyz.ravel())
    mesh.update()
    return int(np.count_nonzero(offset))
