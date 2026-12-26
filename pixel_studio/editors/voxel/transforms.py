"""Copy-on-write voxel selection transforms in the active object's coordinates."""

from math import prod

from .editor import merge_voxels, placement_valid, select_voxels
from .model import VoxelMap


def _extent(cells):
    return (tuple(min(p[i] for p in cells) for i in range(3)),
            tuple(max(p[i] for p in cells) + 1 for i in range(3)))


def _translated(voxels, delta):
    result = VoxelMap()
    for cell, color in voxels.items():
        dest = tuple(p + d for p, d in zip(cell, delta))
        result[dest] = color
        if cell in voxels.heights:
            result.heights[dest] = voxels.heights[cell]
    return result


def move_selection(voxels, cells, delta):
    selected = select_voxels(voxels, cells)
    if not selected or not any(delta):
        return None
    remaining = select_voxels(voxels, voxels.keys() - selected.keys())
    moved = _translated(selected, delta)
    if not placement_valid(remaining, moved):
        raise ValueError('Перемещение невозможно: пересечение или превышение размера')
    return merge_voxels(remaining, moved), set(moved)


def extrude_selection(voxels, cells, axis, distance):
    """Extend the selected pattern along an axis, preserving colors and heights.

    Each new slice repeats the corresponding slice of the selected region,
    including gaps between occupied cells. Existing cells are never overwritten.
    """
    selected = select_voxels(voxels, cells)
    if not selected or not distance:
        return None
    low, high = _extent(selected)
    model_low, model_high = _extent(voxels)
    sign = 1 if distance > 0 else -1
    count = abs(distance)
    edge = high[axis] if sign > 0 else low[axis] - 1
    # Reject excessive dimensions before allocating the repeated geometry.
    end = edge + (count - 1) * sign
    dimensions = [b - a for a, b in zip(model_low, model_high)]
    dimensions[axis] = max(model_high[axis], end + 1) - min(model_low[axis], end)
    if max(dimensions) > 128 or prod(dimensions) > 262144:
        raise ValueError('Вытягивание превышает допустимый размер модели')

    slices = {}
    for cell in selected:
        slices.setdefault(cell[axis], []).append(cell)
    width = high[axis] - low[axis]
    added = VoxelMap()
    for step in range(count):
        source = low[axis] + step % width if sign > 0 else high[axis] - 1 - step % width
        destination = edge + step * sign
        for cell in slices.get(source, ()):
            point = tuple(destination if i == axis else cell[i] for i in range(3))
            if point in voxels:
                raise ValueError('Вытягивание пересекается с существующими вокселями')
            added[point] = selected[cell]
            if cell in selected.heights:
                added.heights[point] = selected.heights[cell]
    if not added:
        return None
    return merge_voxels(voxels, added), set(added)


def paste_near_selection(voxels, cells, stamp, fits=lambda points: True):
    """Place a clipboard shape next to the selection, independent of the mouse.

    Try touching the selected bounding box first (+X, -X, +Y, -Y, +Z, -Z),
    then the active object's bounds if the selection is surrounded by voxels.
    """
    size, copied = stamp
    if not copied:
        return None
    selected = select_voxels(voxels, cells)
    if not voxels:
        if fits(copied):
            return merge_voxels(voxels, copied), set(copied)
        raise ValueError('Нет места для вставки в границах холста')

    regions = [_extent(selected or voxels)]
    model = _extent(voxels)
    if model != regions[0]:
        regions.append(model)
    for low, high in regions:
        for axis in range(3):
            for sign in (1, -1):
                anchor = list(low)
                anchor[axis] = high[axis] if sign > 0 else low[axis] - size[axis]
                translated = _translated(copied, anchor)
                if placement_valid(voxels, translated) and fits(translated):
                    return merge_voxels(voxels, translated), set(translated)
    raise ValueError('Нет свободного места для вставки рядом с выделением')
