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
from pixel_studio.projects.previews import scene_preview
from pixel_studio.theme import BORDER, PANEL, VIEW_BG, ACCENT, ACCENT_HOVER, TEXT
from pixel_studio.palette import Tooltip, parse_hex_color, color_hex
from types import SimpleNamespace

from .bounds import scene_cells
from pixel_studio.core.localization import tr
from pixel_studio.ui.dialogs.new_project import NewProjectDialog
from pixel_studio.projects.bounds import canvas_bounds, enclosing_canvas

TOOL_KEYS={'select':'V','pencil':'B','erase':'E','paint':'F','eyedropper':'I','pan':'H','orbit':'R','template':'T'}
from pixel_studio.tool_panel import ToolIconButton, FloatingToolPanel

EXAMPLE = '{"mode":"voxel","size":[1,1,1],"palette":{"1":"#93bb26"},"layers":[{"z":0,"pixels":["1"]}]}'

class VoxelProjectMixin:
    def show_bounds_dialog(self):
        def apply(kind, mode, size, dialog):
            current = self.canvas_bounds
            if mode == current['mode'] and list(size) == current['size']:
                return True
            bounds = canvas_bounds(kind, mode, size, current['origin'])
            count = self.cropped_voxel_count(bounds)
            if count and not messagebox.askyesno(
                    tr('canvas_bounds.title'), tr('canvas_bounds.crop_voxels', count=count), parent=dialog):
                return False
            self.resize_canvas(bounds)
            return True

        NewProjectDialog(self.winfo_toplevel(), apply, '3D', bounds=self.canvas_bounds)

    def confirm(self):
        if not self.dirty and not self.parent.sketch_is_dirty(str(self)):
            return True
        ans=messagebox.askyesnocancel('3D','Сохранить изменения JSON?',parent=self)
        return False if ans is None else self.save() if ans else True

    def remember(self,path):
        self.parent._add_recent_file(Path(path))

    def set_text(self,raw):
        data = raw if isinstance(raw, dict) else json.loads(raw)
        if project_type(data) != '3D':
            raise ValueError('Expected 3D project')
        size,vox=parse_voxels(data)
        self.size,self.voxels=normalize_model(vox)
        self._project_metadata = deepcopy(data)
        names = data.get('group_names', ['Окружение', 'Персонажи'])
        if not isinstance(names, list) or any(not isinstance(n, str) for n in names):
            raise ValueError('Некорректные группы')
        visibility = data.get('group_visibility', [True] * len(names))
        if not isinstance(visibility, list) or len(visibility) != len(names) or any(type(v) is not bool for v in visibility):
            raise ValueError('Некорректная видимость групп')
        self.group_visibility = visibility.copy()
        self.group_names = names.copy()
        parents = data.get('group_parents', [None] * len(names))
        if not isinstance(parents, list) or len(parents) != len(names) or any(p is not None and (type(p) is not int or not 0 <= p < len(names)) for p in parents):
            raise ValueError('Некорректная иерархия групп')
        self.group_parents = parents.copy()
        for group in range(len(names)):
            seen = set()
            current = group
            while current is not None:
                if current in seen:
                    raise ValueError('Циклическая иерархия групп')
                seen.add(current)
                current = parents[current]
        self.expanded_groups.clear()
        self.expanded_groups.update(range(len(names)))
        self.selected_group = None
        objects = []
        for entry in data.get('scene_objects', []):
            obj_size, obj_voxels = parse_voxels(entry['model'])
            offset = tuple(entry['offset'])
            if len(offset) != 3 or any(type(n) is not int for n in offset):
                raise ValueError('Некорректная позиция объекта')
            if not obj_voxels or type(entry['group']) is not int or not 0 <= entry['group'] < len(names):
                raise ValueError('Некорректный объект сцены')
            objects.append(dict(name=str(entry['name']), group=entry['group'],
                                size=obj_size, voxels=obj_voxels, offset=offset,
                                visible=entry.get('visible', True) is not False,
                                undo=[], redo=[]))
        if 'scene_objects' not in data and self.voxels:
            objects = [dict(name='Модель', group=0, size=self.size,
                            voxels=self.voxels, offset=(0, 0, 0), undo=[], redo=[])]
        raw_bounds = data.get('canvas_bounds', {'mode': 'dynamic', 'size': [16] * 3})
        if not isinstance(raw_bounds, dict):
            raise ValueError('Некорректные границы холста')
        mode = raw_bounds.get('mode')
        size = raw_bounds.get('size')
        origin = raw_bounds.get('origin', [0, 0, 0])
        if not isinstance(size, list) or not isinstance(origin, list):
            raise ValueError('Некорректные границы холста')
        bounds = canvas_bounds('3D', mode, size, origin)
        extent = enclosing_canvas(bounds, scene_cells(objects))
        if mode == 'fixed' and extent != bounds:
            if 'origin' in raw_bounds:
                raise ValueError('Воксели выходят за границы фиксированного холста')
            # P03 saved the setting before enforcing it. Keep all existing geometry.
            try:
                bounds = canvas_bounds('3D', mode, extent['size'], extent['origin'])
            except ValueError:
                bounds = {**extent, 'mode': 'dynamic'}
        elif mode == 'dynamic':
            bounds = extent
        self.canvas_bounds = bounds
        self.scene_objects = objects
        self.active_object = 0 if objects else None
        self.selected_objects = {0} if objects else set()
        self.scene_selection_anchor = self.active_object
        obj = objects[0] if objects else dict(size=(1, 1, 1), voxels=VoxelMap(),
                                               offset=(0, 0, 0), undo=[], redo=[])
        self.size, self.voxels = obj['size'], obj['voxels']

        self.dirty=False
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.world_offset=obj['offset']
        self.redraw_hierarchy()
        self.selected_cell=None
        self.cancel_selection_drag()
        self.selection.clear()
        self.pointer=None
        self.layer.set('Все')
        self.reset_view()
        self.invalidate_model()

    def save(self,save_as=False):
        path=self.path
        if save_as or path is None:
            destination=filedialog.asksaveasfilename(parent=self,defaultextension='.json',initialfile=self.path.name if self.path else 'voxel.json',filetypes=[('JSON','*.json')])
            if not destination:
                return False
            path=Path(destination)
        try:
            self.store_scene_object()
            data = {**getattr(self, '_project_metadata', {}), **model_data(self.size, self.voxels)}
            data = versioned(data, '3D')
            data['canvas_bounds'] = self.canvas_bounds
            data['group_names'] = self.group_names.copy()
            data['group_parents'] = self.group_parents.copy()
            data['group_visibility'] = self.group_visibility.copy()
            data['scene_objects'] = [
                dict(name=obj['name'], group=obj['group'], offset=list(obj['offset']),
                     visible=obj.get('visible', True),
                     model=model_data(obj['size'], obj['voxels']))
                for obj in self.scene_objects
            ]
            data.pop(SKETCH_KEY, None)
            self.parent.add_sketch_data(str(self), data)
            save_json(data, path)
        except (OSError,ValueError) as e:
            messagebox.showerror('JSON',str(e),parent=self)
            return False
        self.path=path
        self.dirty=False
        self.parent.mark_sketch_saved(str(self))
        self.parent._record_project(path, '3D', lambda: scene_preview(data), saved=True)
        self.remember(path)
        self.parent.voxel_title(self)
        return True

    def export(self):
        path=filedialog.asksaveasfilename(parent=self,defaultextension='.obj',filetypes=[('OBJ','*.obj')])
        if path:
            try:
                export_obj(path,self.scene_geometry())
            except OSError as e:
                messagebox.showerror('OBJ',str(e),parent=self)



    def export_scene_selection(self):
        indices = self.selected_scene_indices()
        if not indices:
            return False
        path = filedialog.asksaveasfilename(
            parent=self, defaultextension='.obj',
            initialfile=self.scene_objects[self.active_object]['name'] if self.active_object in indices else 'model',
            filetypes=[('OBJ', '*.obj'), ('JSON', '*.json')])
        if not path:
            return False
        try:
            geometry = self.scene_geometry(indices)
            if not geometry:
                return False
            if Path(path).suffix.lower() == '.json':
                size, voxels, _ = normalize_with_shift(geometry)
                save_json(versioned(model_data(size, voxels), '3D'), Path(path))
            else:
                origin = tuple(min(p[i] for p in geometry) for i in range(3))
                local = VoxelMap()
                for cell in geometry:
                    local.copy_cell(geometry, cell, tuple(cell[i] - origin[i] for i in range(3)))
                export_obj(path, local)
        except (OSError, ValueError) as exc:
            messagebox.showerror('Экспорт модели', str(exc), parent=self)
            return False
        return True
