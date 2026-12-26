"""Grid-preserving object transforms, independent of the editor UI."""
from itertools import product
from math import prod

from .editor import normalize_with_shift
from .model import VoxelMap, cell_quarter_bounds


def rotate_object(obj, low, high, axis, direction):
    """Rotate by a quarter turn, keeping the selection's minimum corner fixed."""
    # For each destination axis: source axis and direction (right-handed).
    mappings = (((0, 1), (2, -1), (1, 1)),
                ((2, 1), (1, 1), (0, -1)),
                ((1, -1), (0, 1), (2, 1)))
    mapping = mappings[axis]
    if direction < 0:
        mapping = tuple(next((j, sign) for j, (src, sign) in enumerate(mapping) if src == i)
                        for i in range(3))
    result = VoxelMap()
    for cell, color in obj['voxels'].items():
        world = tuple(cell[i] + obj['offset'][i] for i in range(3))
        dest = tuple(low[i] + (world[src] - low[src] if sign > 0 else high[src] - world[src] - 1)
                     for i, (src, sign) in enumerate(mapping))
        result[dest] = color
        shape = obj['voxels'].slabs.get(cell)
        if shape is None and cell in obj['voxels'].heights:
            shape = (2, obj['voxels'].heights[cell], False)
        if shape:
            src_axis, quarters, positive = shape
            dest_axis, sign = next((i, sign) for i, (src, sign) in enumerate(mapping) if src == src_axis)
            result.set_shape(dest, dest_axis, quarters, positive != (sign < 0))
    size, voxels, offset = normalize_with_shift(result)
    return dict(obj, size=size, voxels=voxels, offset=offset, undo=[], redo=[])


def scale_object(obj, origin, factors):
    """Resample logical cells at their centers; retain color and slab metadata."""
    old_size = obj['size']
    start = tuple(round((obj['offset'][i] - origin[i]) * factors[i]) for i in range(3))
    stop = tuple(round((obj['offset'][i] + old_size[i] - origin[i]) * factors[i]) for i in range(3))
    size = tuple(max(1, b - a) for a, b in zip(start, stop))
    if max(size) > 128 or prod(size) > 262144:
        raise ValueError('Размер модели превышает 128 по оси или 262144 вокселя')
    sources = [tuple(min(old_size[i] - 1, (2 * j + 1) * old_size[i] // (2 * size[i]))
                     for j in range(size[i])) for i in range(3)]
    result = VoxelMap()
    for dest in product(*(range(n) for n in size)):
        cell = tuple(sources[i][dest[i]] for i in range(3))
        if cell in obj['voxels']:
            result.copy_cell(obj['voxels'], cell, dest)
    if not result:
        raise ValueError('При таком уменьшении объект исчезает. Выберите больший размер.')
    size, voxels, shift = normalize_with_shift(result)
    offset = tuple(origin[i] + start[i] + shift[i] for i in range(3))
    return dict(obj, size=size, voxels=voxels, offset=offset, undo=[], redo=[])


def combine_objects(objects):
    """Flatten world coordinates; count incompatible overlaps (last wins)."""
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
