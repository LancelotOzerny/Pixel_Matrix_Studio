"""Non-destructive scene transforms and exact voxel-grid merging."""
from math import isclose, isfinite

from .editor import normalize_with_shift
from .model import VoxelMap, cell_quarter_bounds, surface_faces

UNIT_SCALE = (1, 1, 1)
MIN_SCALE = 0.0001
MAX_SCALE = 10000


def validate_scale(value):
    if (not isinstance(value, (tuple, list)) or len(value) != 3
            or any(type(n) not in (int, float) or not MIN_SCALE <= n <= MAX_SCALE for n in value)):
        raise ValueError(f'Размер вокселя по каждой оси: {MIN_SCALE}–{MAX_SCALE}')
    return tuple(value)


def object_scale(obj):
    return obj.get('scale', UNIT_SCALE)


def physical_size(obj):
    return tuple(n * s for n, s in zip(obj['size'], object_scale(obj)))


def world_point(cell, offset, scale=UNIT_SCALE):
    # Stable positions at logical-grid boundaries after repeated decimal edits.
    return tuple(round(o + p * s, 10) for p, o, s in zip(cell, offset, scale))


def object_faces(obj):
    """Mesh faces in scene/world coordinates without changing logical cells."""
    scale = object_scale(obj)
    for normal, points, color in surface_faces(obj['voxels']):
        yield normal, tuple(world_point(p, obj['offset'], scale) for p in points), color


def rotate_object(obj, low, high, axis, direction):
    """Quarter turn around the common selection bounds; permute local cells."""
    mappings = (((0, 1), (2, -1), (1, 1)),
                ((2, 1), (1, 1), (0, -1)),
                ((1, -1), (0, 1), (2, 1)))
    mapping = mappings[axis]
    if direction < 0:
        mapping = tuple(next((j, sign) for j, (src, sign) in enumerate(mapping) if src == i)
                        for i in range(3))
    old_scale = object_scale(obj)
    scale = tuple(old_scale[src] for src, _ in mapping)
    extent = physical_size(obj)
    offset = tuple(round(low[i] + (obj['offset'][src] - low[src] if sign > 0 else
                                    high[src] - obj['offset'][src] - extent[src]), 10)
                   for i, (src, sign) in enumerate(mapping))
    result = VoxelMap()
    for cell, color in obj['voxels'].items():
        dest = tuple(cell[src] if sign > 0 else obj['size'][src] - cell[src] - 1
                     for src, sign in mapping)
        result[dest] = color
        shape = obj['voxels'].slabs.get(cell)
        if shape is None and cell in obj['voxels'].heights:
            shape = (2, obj['voxels'].heights[cell], False)
        if shape:
            src_axis, quarters, positive = shape
            dest_axis, sign = next((i, sign) for i, (src, sign) in enumerate(mapping) if src == src_axis)
            result.set_shape(dest, dest_axis, quarters, positive != (sign < 0))
    size, voxels, shift = normalize_with_shift(result)
    return dict(obj, size=size, voxels=voxels, offset=world_point(shift, offset, scale),
                scale=scale, undo=[], redo=[])


def scale_object(obj, origin, factors):
    """Change physical cell size and position; leave the voxel array untouched."""
    scale = validate_scale(tuple(round(old * factor, 10)
                                 for old, factor in zip(object_scale(obj), factors)))
    offset = world_point(tuple(obj['offset'][i] - origin[i] for i in range(3)), origin, factors)
    if not all(isfinite(n) for n in offset):
        raise ValueError('Некорректная позиция объекта')
    return dict(obj, scale=scale, offset=offset)


def combine_objects(objects):
    """Combine objects already on a single integer local grid, last wins."""
    result = VoxelMap()
    conflicts = 0
    for obj in objects:
        for cell, color in obj['voxels'].items():
            dest = tuple(cell[i] + obj['offset'][i] for i in range(3))
            if dest in result:
                old_bounds = cell_quarter_bounds(result, dest)
                new_bounds = cell_quarter_bounds(obj['voxels'], cell)
                new_bounds = tuple(tuple(p[i] + 4 * obj['offset'][i] for i in range(3))
                                   for p in new_bounds)
                if result[dest] != color or old_bounds != new_bounds:
                    conflicts += 1
            result.copy_cell(obj['voxels'], cell, dest)
    return result, conflicts


def merge_on_grid(objects):
    """Merge only identical and aligned voxel grids, without resampling."""
    objects = list(objects)
    if not objects:
        raise ValueError('Нет объектов для объединения')
    scale = object_scale(objects[0])
    origin = tuple(min(obj['offset'][i] for obj in objects) for i in range(3))
    aligned = []
    for obj in objects:
        positions = tuple((obj['offset'][i] - origin[i]) / scale[i] for i in range(3))
        if (object_scale(obj) != scale
                or any(not isclose(p, round(p), rel_tol=0, abs_tol=1e-6) for p in positions)):
            raise ValueError('Для объединения без потерь нужны одинаковые размеры вокселей и совпадающая сетка объектов.')
        aligned.append(dict(obj, offset=tuple(round(p) for p in positions)))
    voxels, conflicts = combine_objects(aligned)
    size, voxels, shift = normalize_with_shift(voxels)
    return dict(size=size, voxels=voxels, offset=world_point(shift, origin, scale), scale=scale), conflicts
