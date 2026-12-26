"""World-space canvas operations for the voxel scene."""
from itertools import product
from math import ceil, floor

from pixel_studio.core.localization import tr
from pixel_studio.editors.voxel.editor import normalize_with_shift
from pixel_studio.voxel import VoxelMap
from .object_transforms import UNIT_SCALE, object_scale, world_point


def world_cell_boxes(voxels, offset, scale=UNIT_SCALE):
    """Full logical cell bounds, in world units (including partial cells)."""
    for cell in voxels:
        yield world_point(cell, offset, scale), world_point(tuple(p + 1 for p in cell), offset, scale)


def scene_boxes(objects):
    for obj in objects:
        yield from world_cell_boxes(obj['voxels'], obj['offset'], object_scale(obj))


def contains_box(bounds, box):
    low, high = box
    return all(start <= a and b <= start + length
               for start, length, a, b in zip(bounds['origin'], bounds['size'], low, high))


def enclosing_boxes(bounds, boxes):
    low = list(bounds['origin'])
    high = [start + length for start, length in zip(low, bounds['size'])]
    for start, end in boxes:
        for i in range(3):
            low[i] = min(low[i], floor(start[i]))
            high[i] = max(high[i], ceil(end[i]))
    return {**bounds, 'origin': low, 'size': [b - a for a, b in zip(low, high)]}


class VoxelBoundsMixin:
    def bounds_after_edit(self, boxes):
        bounds = self.canvas_bounds
        if bounds['mode'] == 'dynamic':
            return enclosing_boxes(bounds, boxes)
        if all(contains_box(bounds, box) for box in boxes):
            return bounds
        self.status.set(tr('canvas_bounds.outside'))
        return None

    def new_object_position(self, preferred):
        bounds = self.canvas_bounds
        if bounds['mode'] == 'dynamic' or contains_box(bounds, (preferred, tuple(p + 1 for p in preferred))):
            return preferred
        occupied = set()
        # A new unit cube cannot occupy any world cell intersecting a scaled object.
        for low, high in scene_boxes(self.scene_objects):
            ranges = (range(floor(a), ceil(b)) for a, b in zip(low, high))
            occupied.update(product(*ranges))
        ranges = (range(start, start + length)
                  for start, length in zip(bounds['origin'], bounds['size']))
        for point in product(*ranges):
            if point not in occupied:
                return point
        self.status.set(tr('canvas_bounds.outside'))
        return None

    def cropped_voxel_count(self, bounds):
        self.store_scene_object()
        return sum(not contains_box(bounds, box) for box in scene_boxes(self.scene_objects))

    def resize_canvas(self, bounds):
        if bounds == self.canvas_bounds:
            return
        self.store_scene_object()
        self.record_scene_history()
        objects = []
        active = None
        selected = set()
        anchor = None
        for index, obj in enumerate(self.scene_objects):
            kept = VoxelMap()
            offset, scale = obj['offset'], object_scale(obj)
            for cell, box in zip(obj['voxels'], world_cell_boxes(obj['voxels'], offset, scale)):
                if contains_box(bounds, box):
                    kept.copy_cell(obj['voxels'], cell, cell)
            if not kept:
                continue
            if len(kept) != len(obj['voxels']):
                size, voxels, shift = normalize_with_shift(kept)
                obj = dict(obj, size=size, voxels=voxels, offset=world_point(shift, offset, scale))
            if index == self.active_object:
                active = len(objects)
            if index in self.selected_objects:
                selected.add(len(objects))
            if index == self.scene_selection_anchor:
                anchor = len(objects)
            objects.append(obj)
        if active is None and objects and self.selected_group is None:
            active = min(selected, default=0)
            if not selected:
                selected.add(active)

        self.canvas_bounds = bounds
        self.restore_scene_snapshot((objects, tuple(self.group_names), tuple(self.group_parents),
                                     tuple(self.group_visibility), active, self.selected_group, bounds,
                                     tuple(sorted(selected)), anchor))
