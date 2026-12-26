"""MVP voxel workspace using Tk canvas and cached perspective projection."""
import math
from copy import deepcopy
import json
import sys
from PIL import Image, ImageDraw, ImageOps, ImageTk
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, colorchooser, simpledialog
from pathlib import Path
from pixel_studio.voxel import VoxelMap, parse_voxels, surface_faces, export_obj
from pixel_studio.voxel_edit import (pick_voxel, apply_model_tool, normalize_model, normalize_with_shift,
                         model_data, make_template, stamp_template, template_placement,
                         placement_valid, select_voxels, paste_voxels)
from pixel_studio.view_gizmo import ViewGizmo
from pixel_studio.parser import save_json
from pixel_studio.sketch import SKETCH_KEY
from pixel_studio.history import record, step
from pixel_studio.shortcuts import event_key, accepts_editor_shortcuts
from pixel_studio.project_format import project_type, versioned
from pixel_studio.theme import BORDER, PANEL, VIEW_BG, ACCENT, ACCENT_HOVER, TEXT
from pixel_studio.palette import Tooltip, parse_hex_color, color_hex
from types import SimpleNamespace

from .bounds import scene_boxes, world_cell_boxes
from .object_transforms import (UNIT_SCALE, combine_objects, merge_on_grid, object_scale,
                                physical_size, rotate_object, scale_object, world_point)

TOOL_KEYS={'select':'V','pencil':'B','erase':'E','paint':'F','eyedropper':'I','pan':'H','orbit':'R','template':'T'}
from pixel_studio.tool_panel import ToolIconButton, FloatingToolPanel

EXAMPLE = '{"mode":"voxel","size":[1,1,1],"palette":{"1":"#93bb26"},"layers":[{"z":0,"pixels":["1"]}]}'

class SceneMixin:
    def object_is_visible(self, index):
        if index is None:
            return False
        obj = self.scene_objects[index]
        return self.group_is_visible(obj['group']) and obj.get('visible', True)

    def toggle_scene_visibility(self, group, index=None):
        self.record_scene_history()
        if index is None:
            self.group_visibility[group] = not self.group_visibility[group]
        else:
            obj = self.scene_objects[index]
            obj['visible'] = not obj.get('visible', True)
        self.cancel_selection_drag()
        self.selection.clear()
        self.selected_cell = None
        self.pointer = None
        self.dirty = True
        self.parent.voxel_title(self)
        self.invalidate_model()
        self.redraw_hierarchy()

    def store_scene_object(self):
        if self.active_object is not None:
            obj = self.scene_objects[self.active_object]
            obj.update(size=self.size, voxels=self.voxels,
                       offset=self.world_offset, scale=self.voxel_scale)

    @property
    def physical_size(self):
        return tuple(n * s for n, s in zip(self.size, self.voxel_scale))

    def local_render_point(self, point):
        """Active object's logical coordinates to centered world-space view."""
        return tuple((point[i] - self.size[i] / 2) * self.voxel_scale[i] for i in range(3))

    def select_scene_objects(self, indices, primary=None, anchor=None):
        indices = set(indices)
        # Keep an active working object even when the last selection is toggled off.
        if not indices:
            if self.is_edit_mode():
                self.toggle_scene_mode()
            self.selected_group = None
            self.selected_objects.clear()
            self.scene_selection_anchor = None
            self.redraw_hierarchy()
            self.schedule_draw()
            return
        if len(indices) > 1 and self.is_edit_mode():
            self.toggle_scene_mode()
        if primary not in indices:
            primary = self.active_object if self.active_object in indices else min(indices)
        self.activate_scene_object(primary)
        self.selected_objects = indices
        self.scene_selection_anchor = primary if anchor is None else anchor
        self.redraw_hierarchy()
        self.schedule_draw()

    def activate_scene_object(self, index):
        self.selected_group = None
        self.selected_objects = {index}
        self.scene_selection_anchor = index
        if index == self.active_object:
            self.redraw_hierarchy()
            self.schedule_draw()
            return
        self.cancel_camera_focus()
        old_offset = self.world_offset
        self.store_scene_object()
        obj = self.scene_objects[index]
        self.active_object = index
        self.size, self.voxels = obj['size'], obj['voxels']
        self.world_offset = obj['offset']
        self.voxel_scale = object_scale(obj)

        self.cancel_selection_drag()
        self.selection.clear()
        self.selected_cell = None
        self.pointer = None
        self.layer.set('Все')
        self.target = tuple(self.target[i] + old_offset[i] - self.world_offset[i] for i in range(3))
        self.invalidate_model()
        self.redraw_hierarchy()

    def create_scene_object(self, group):
        self.store_scene_object()
        x = math.ceil(max((obj['offset'][0] + physical_size(obj)[0]
                 for obj in self.scene_objects), default=-1)) + 1
        position = self.new_object_position((x, 0, 0))
        if position is None:
            return
        bounds = self.bounds_after_edit(((position, tuple(p + 1 for p in position)),))
        self.record_scene_history()
        if group is None:
            group = self.add_scene_group('Окружение')
        self.expanded_groups.add(group)
        self.canvas_bounds = bounds
        voxels = VoxelMap()
        voxels[0, 0, 0] = self.edit_color
        self.group_visibility[group] = True
        self.scene_objects.append(dict(name=f'Объект {len(self.scene_objects) + 1}',
                                       group=group, size=(1, 1, 1), voxels=voxels,
                                       offset=position, scale=UNIT_SCALE, undo=[], redo=[]))
        self.activate_scene_object(len(self.scene_objects) - 1)
        self.dirty = True
        self.parent.voxel_title(self)

    def add_scene_group(self, name, visible=True, parent=None):
        self.group_names.append(name)
        self.group_parents.append(parent)
        self.group_visibility.append(visible)
        index = len(self.group_names) - 1
        self.expanded_groups.add(index)
        return index

    def select_scene_group(self, group):
        self.store_scene_object()
        self.selected_group = group
        self.selected_objects.clear()
        self.scene_selection_anchor = None
        self.cancel_selection_drag()
        self.selection.clear()
        self.selected_cell = None
        self.pointer = None
        self.redraw_hierarchy()
        self.schedule_draw()

    def hierarchy_selection(self):
        if self.selected_group is not None:
            return ('group', self.selected_group)
        if self.selected_objects:
            return ('object', self.active_object)
        return None

    def scene_node_snapshot(self):
        self.store_scene_object()
        selection = self.hierarchy_selection()
        if selection is None:
            return None
        kind, index = selection
        if kind == 'group':
            descendants = self.group_descendants(index)
            objects = [obj for obj in self.scene_objects if obj['group'] in descendants]
            name = self.group_names[index]
            visible = self.group_visibility[index]
        else:
            objects = [self.scene_objects[i] for i in self.selected_scene_indices()]
            if len(objects) > 1:
                kind = 'objects'
            name = objects[0]['name']
            visible = objects[0].get('visible', True)
        copies = [deepcopy({k: v for k, v in obj.items() if k not in ('undo', 'redo')})
                  for obj in objects]
        groups = [] if kind != 'group' else [(g, self.group_names[g], self.group_visibility[g], self.group_parents[g]) for g in sorted(descendants)]
        return dict(kind=kind, name=name, visible=visible, objects=copies, groups=groups,
                    root=index if kind == 'group' else None, source=id(self),
                    group_names=tuple(self.group_names))

    def copy_scene_node(self):
        snapshot = self.scene_node_snapshot()
        if snapshot is not None:
            self.parent.scene_clipboard = snapshot

    def duplicate_scene_node(self):
        snapshot = self.scene_node_snapshot()
        if snapshot is not None:
            self.insert_scene_node(snapshot)

    def paste_scene_node(self):
        snapshot = getattr(self.parent, 'scene_clipboard', None)
        if snapshot is not None:
            self.insert_scene_node(snapshot)

    def insert_scene_node(self, snapshot):
        objects = deepcopy(snapshot['objects'])
        bounds = self.bounds_after_edit(scene_boxes(objects))
        if bounds is None:
            return
        self.record_scene_history()
        self.canvas_bounds = bounds
        if snapshot['kind'] == 'group':
            selection = self.hierarchy_selection()
            parent = selection[1] if selection and selection[0] == 'group' else None
            if selection and selection[0] == 'group' and snapshot['root'] == selection[1]:
                parent = self.group_parents[parent]
            group = self.add_scene_group(snapshot['name'] + ' — копия', snapshot['visible'], parent)
            mapping = {snapshot['root']: group}
            pending = [row for row in snapshot['groups'] if row[0] != snapshot['root']]
            while pending:
                for row in pending[:]:
                    old, name, visible, old_parent = row
                    if old_parent in mapping:
                        mapping[old] = self.add_scene_group(name, visible, mapping[old_parent])
                        pending.remove(row)
        else:
            selection = self.hierarchy_selection()
            preserve_groups = (snapshot['kind'] == 'objects' and snapshot.get('source') == id(self)
                               and self.selected_group is None and tuple(self.group_names) == snapshot.get('group_names'))
            group = (objects[0]['group'] if preserve_groups else
                     selection[1] if selection and selection[0] == 'group' else
                     self.scene_objects[selection[1]]['group'] if selection else
                     self.add_scene_group('Окружение'))
        start = len(self.scene_objects)
        for obj in objects:
            destination = group
            if snapshot['kind'] == 'group':
                destination = mapping[obj['group']]
            elif preserve_groups:
                destination = obj['group']
            obj.update(group=destination, undo=[], redo=[])
            self.expanded_groups.add(destination)
            if snapshot['kind'] != 'group':
                obj['name'] += ' — копия'
            self.scene_objects.append(obj)
        self.expanded_groups.add(group)
        if snapshot['kind'] == 'group':
            self.select_scene_group(group)
        elif objects:
            self.select_scene_objects(range(start, len(self.scene_objects)), len(self.scene_objects) - 1)
        self.scene_structure_changed()

    def delete_scene_node(self):
        selection = self.hierarchy_selection()
        if selection is None:
            return
        kind, index = selection
        count = len(self.selected_scene_indices())
        prompt = f'Удалить выбранные объекты ({count})?' if count > 1 else 'Удалить выбранный элемент?'
        if not messagebox.askyesno('Иерархия', prompt, parent=self):
            return
        self.record_scene_history()
        self.store_scene_object()
        active = self.scene_objects[self.active_object] if self.active_object is not None else None
        if kind == 'group':
            removed = self.group_descendants(index)
            keep = [g for g in range(len(self.group_names)) if g not in removed]
            mapping = {old: new for new, old in enumerate(keep)}
            self.scene_objects = [obj for obj in self.scene_objects if obj['group'] not in removed]
            for obj in self.scene_objects:
                obj['group'] = mapping[obj['group']]
            self.group_names = [self.group_names[g] for g in keep]
            self.group_visibility = [self.group_visibility[g] for g in keep]
            self.group_parents = [mapping.get(self.group_parents[g]) for g in keep]
            expanded = {mapping[g] for g in self.expanded_groups if g in mapping}
            self.expanded_groups.clear()
            self.expanded_groups.update(expanded)
        else:
            removed = set(self.selected_scene_indices())
            self.scene_objects = [obj for i, obj in enumerate(self.scene_objects) if i not in removed]
        self.active_object = None
        self.selected_objects.clear()
        self.scene_selection_anchor = None
        self.selected_group = None
        remaining = next((i for i, obj in enumerate(self.scene_objects) if obj is active), None)
        if self.scene_objects:
            self.activate_scene_object(remaining if remaining is not None else 0)
        else:
            self.size = (1, 1, 1)
            self.voxels = VoxelMap()
            self.world_offset = (0, 0, 0)
            self.voxel_scale = UNIT_SCALE
            self.reset_view()
        self.scene_structure_changed()

    def scene_structure_changed(self):
        self.cancel_selection_drag()
        self.selection.clear()
        self.selected_cell = None
        self.pointer = None
        self.dirty = True
        self.parent.voxel_title(self)
        self.invalidate_model()
        self.redraw_hierarchy()

    def group_descendants(self, group):
        result = {group}
        pending = [group]
        while pending:
            parent = pending.pop()
            for index, value in enumerate(self.group_parents):
                if value == parent and index not in result:
                    result.add(index)
                    pending.append(index)
        return result

    def group_is_visible(self, group):
        while group is not None:
            if not self.group_visibility[group]:
                return False
            group = self.group_parents[group]
        return True

    def reparent_scene_node(self, source, target):
        kind, index = source
        if kind == 'group':
            if target in self.group_descendants(index):
                return
            if self.group_parents[index] == target:
                return
            self.record_scene_history()
            self.group_parents[index] = target
        elif target is not None:
            if self.scene_objects[index]['group'] == target:
                return
            self.record_scene_history()
            self.scene_objects[index]['group'] = target
        else:
            return
        if target is not None:
            self.expanded_groups.add(target)
        self.scene_structure_changed()

    def create_scene_group(self, parent):
        name = simpledialog.askstring('Иерархия', 'Название группы:', parent=self)
        if name and name.strip():
            self.record_scene_history()
            self.select_scene_group(self.add_scene_group(name.strip(), parent=parent))
            self.scene_structure_changed()

    def scene_selection_bounds(self):
        return self.scene_extent(self.selected_scene_indices())

    def scene_extent(self, indices=None):
        self.store_scene_object()
        objects = self.scene_objects if indices is None else [self.scene_objects[i] for i in indices]
        if not objects:
            return None
        low = tuple(min(obj['offset'][i] for obj in objects) for i in range(3))
        high = tuple(max(obj['offset'][i] + physical_size(obj)[i] for obj in objects)
                     for i in range(3))
        return low, high

    def selected_scene_indices(self):
        if self.selected_group is not None:
            groups = self.group_descendants(self.selected_group)
            return [i for i, obj in enumerate(self.scene_objects) if obj['group'] in groups]
        return sorted(self.selected_objects)

    def scene_move_step(self, axis):
        return min([1, *(object_scale(self.scene_objects[i])[axis] for i in self.selected_scene_indices())])

    def move_scene_selection(self, delta):
        self.store_scene_object()
        indices = self.selected_scene_indices()
        if not indices:
            return
        if not any(delta):
            return
        offsets = {index: world_point(delta, self.scene_objects[index]['offset']) for index in indices}
        bounds = self.bounds_after_edit(box for index, offset in offsets.items()
                                       for box in world_cell_boxes(self.scene_objects[index]['voxels'], offset,
                                                                   object_scale(self.scene_objects[index])))
        if bounds is None:
            return
        self.cancel_camera_focus()
        if self.object_drag is None or not self._drag_history_recorded:
            self.record_scene_history()
            self._drag_history_recorded = self.object_drag is not None
        self.canvas_bounds = bounds
        for index, offset in offsets.items():
            self.scene_objects[index]['offset'] = offset
        if self.active_object in indices:
            self.world_offset = self.scene_objects[self.active_object]['offset']
            self.target = tuple(self.target[i] - delta[i] for i in range(3))
        self.scene_structure_changed()
        return True

    def _apply_object_transform(self, transformed):
        bounds = self.bounds_after_edit(scene_boxes(transformed.values()))
        if bounds is None:
            return False
        self.record_scene_history()
        self.canvas_bounds = bounds
        for index, obj in transformed.items():
            self.scene_objects[index] = obj
        if self.active_object is not None:
            obj = self.scene_objects[self.active_object]
            old_offset = self.world_offset
            self.size, self.voxels, self.world_offset = obj['size'], obj['voxels'], obj['offset']
            self.voxel_scale = object_scale(obj)
            self.target = tuple(self.target[i] + old_offset[i] - self.world_offset[i] for i in range(3))
        self.cancel_camera_focus()
        self.scene_structure_changed()
        return True

    def rotate_scene_selection(self, axis=2, direction=1):
        self.store_scene_object()
        indices = self.selected_scene_indices()
        if not indices:
            return False
        low, high = self.scene_extent(indices)
        try:
            objects = {index: rotate_object(self.scene_objects[index], low, high, axis, direction)
                       for index in indices}
        except ValueError as exc:
            self.status.set(str(exc))
            return False
        return self._apply_object_transform(objects)

    def scale_scene_selection(self, factors):
        self.store_scene_object()
        indices = self.selected_scene_indices()
        if not indices:
            return False
        if len(factors) != 3 or not all(math.isfinite(f) and f > 0 for f in factors):
            self.status.set('Масштаб должен быть больше нуля')
            return False
        if all(f == 1 for f in factors):
            return False
        low, _ = self.scene_extent(indices)
        try:
            objects = {index: scale_object(self.scene_objects[index], low, factors)
                       for index in indices}
        except (ValueError, OverflowError) as exc:
            self.status.set(str(exc))
            return False
        return self._apply_object_transform(objects)

    def merge_scene_selection(self):
        self.store_scene_object()
        indices = self.selected_scene_indices()
        if len(indices) < 2:
            return False
        primary = self.active_object if self.active_object in indices else indices[-1]
        ordered = [i for i in indices if i != primary] + [primary]
        try:
            geometry, conflicts = merge_on_grid(self.scene_objects[i] for i in ordered)
        except ValueError as exc:
            self.status.set(str(exc))
            return False
        if conflicts and not messagebox.askyesno(
                'Объединение', 'Часть вокселей пересекается. На пересечениях останутся воксели активного объекта или последнего в порядке иерархии. Объединить?', parent=self):
            return False
        self.record_scene_history()
        obj = self.scene_objects[primary]
        merged = dict(obj, **geometry, undo=[], redo=[])
        removed = set(indices)
        start = sum(i not in removed for i in range(min(indices)))
        self.scene_objects = [obj for i, obj in enumerate(self.scene_objects) if i not in removed]
        self.scene_objects.insert(start, merged)
        self.active_object = None
        self.activate_scene_object(start)
        self.scene_structure_changed()
        return True

    def scene_geometry(self, indices=None):
        self.store_scene_object()
        objects = self.scene_objects if indices is None else [self.scene_objects[i] for i in indices]
        if any(object_scale(obj) != UNIT_SCALE or any(p != round(p) for p in obj['offset'])
               for obj in objects):
            raise ValueError('Сцена содержит масштабированные объекты. Используйте экспорт модели.')
        return combine_objects(dict(obj, offset=tuple(round(p) for p in obj['offset'])) for obj in objects)[0]
