"""World-space canvas operations for the voxel scene."""
from itertools import product

from pixel_studio.core.localization import tr
from pixel_studio.editors.voxel.editor import normalize_with_shift
from pixel_studio.projects.bounds import canvas_bounds, contains, enclosing_canvas
from pixel_studio.voxel import VoxelMap


def world_cells(voxels, offset):
    for cell in voxels:
        yield tuple(coordinate + start for coordinate, start in zip(cell, offset))


def scene_cells(objects):
    for obj in objects:
        yield from world_cells(obj['voxels'], obj['offset'])


class VoxelBoundsMixin:
    def bounds_after_edit(self, points):
        """Return the bounds to commit alongside the candidate geometry."""
        bounds = self.canvas_bounds
        if bounds['mode'] == 'dynamic':
            return enclosing_canvas(bounds, points)
        if all(contains(bounds, point) for point in points):
            return bounds
        self.status.set(tr('canvas_bounds.outside'))
        return None

    def new_object_position(self, preferred):
        bounds = self.canvas_bounds
        if bounds['mode'] == 'dynamic' or contains(bounds, preferred):
            return preferred
        occupied = set(scene_cells(self.scene_objects))
        ranges = (range(start, start + length)
                  for start, length in zip(bounds['origin'], bounds['size']))
        for point in product(*ranges):
            if point not in occupied:
                return point
        self.status.set(tr('canvas_bounds.outside'))
        return None

    def cropped_voxel_count(self, bounds):
        self.store_scene_object()
        return sum(not contains(bounds, cell) for cell in scene_cells(self.scene_objects))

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
            offset = obj['offset']
            for cell, world in zip(obj['voxels'], world_cells(obj['voxels'], offset)):
                if contains(bounds, world):
                    kept.copy_cell(obj['voxels'], cell, cell)
            if not kept:
                continue
            if len(kept) != len(obj['voxels']):
                size, voxels, shift = normalize_with_shift(kept)
                obj = dict(obj, size=size, voxels=voxels, offset=tuple(
                    start + delta for start, delta in zip(offset, shift)))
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
