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

TOOL_KEYS={'select':'V','pencil':'B','erase':'E','paint':'F','eyedropper':'I','pan':'H','orbit':'R','template':'T'}
from pixel_studio.tool_panel import ToolIconButton, FloatingToolPanel
from pixel_studio.core.localization import tr
from pixel_studio.projects.bounds import contains
from .bounds import world_cells
from .transforms import extrude_selection, move_selection, paste_near_selection

EXAMPLE = '{"mode":"voxel","size":[1,1,1],"palette":{"1":"#93bb26"},"layers":[{"z":0,"pixels":["1"]}]}'

class SelectionMixin:
    def show_selection_modes(self):
        self.select_edit_tool('select')
        button=self.tool_buttons['select']
        self.selection_menu.tk_popup(button.winfo_rootx()+button.winfo_width(),button.winfo_rooty())

    def set_selection_mode(self,mode):
        self.selection_mode=mode
        self.select_edit_tool('select')

    def select_all(self):
        if self.selected_group is not None or not self.object_is_visible(self.active_object):
            return
        self.select_edit_tool('select')
        self.selection=set(self.voxels)
        self.selected_cell=min(self.selection, default=None)
        self.schedule_draw()

    def begin_selection(self,e):
        self.selection_stroke=True
        self.area_base=set(self.selection) if e.state & 0x0005 else set()
        self.selection=set(self.area_base)
        self.stroke_seen.clear()
        if self.selection_mode=='area':
            self.area_start=self.area_end=(e.x,e.y)
        else:
            self.area_start=self.area_end=None
        self.continue_selection(e)

    def continue_selection(self,e):
        self.pointer=(e.x,e.y)
        if self.selection_mode=='area':
            self.area_end=(e.x,e.y)
            self.selection=self.area_base | self.area_cells()
        else:
            hit=self.hit_at(e.x,e.y)
            if hit and hit[0] not in self.stroke_seen:
                self.stroke_seen.add(hit[0])
                self.selection.add(hit[0])
        self.selected_cell=min(self.selection, default=None)
        self.schedule_draw()

    def area_cells(self):
        # Screen-space rectangle selects all projected voxel centers, including hidden ones.
        if self._render_camera is None or self.area_start is None:
            return set()
        camera,right,down,view,focal,cw,ch,layer,px,py,ortho_scale=self._render_camera
        x0,x1=sorted((self.area_start[0],self.area_end[0]))
        y0,y1=sorted((self.area_start[1],self.area_end[1]))
        if x1-x0<3 and y1-y0<3:
            hit=self.hit_at(*self.area_end)
            return {hit[0]} if hit else set()
        selected=set()
        for cell in self.voxels:
            if layer!='Все' and cell[2]!=int(layer):
                continue
            center=(cell[0]+.5,cell[1]+.5,cell[2]+self.voxels.heights.get(cell,4)/8)
            rel=tuple(center[i]-self.size[i]/2-camera[i] for i in range(3))
            depth=-sum(rel[i]*view[i] for i in range(3))
            if depth<=.01:
                continue
            scale = ortho_scale if ortho_scale is not None else focal/depth
            x=cw/2+px+scale*sum(rel[i]*right[i] for i in range(3))
            y=ch/2+py+scale*sum(rel[i]*down[i] for i in range(3))
            if x0<=x<=x1 and y0<=y<=y1:
                selected.add(cell)
        return selected

    def copy_voxel(self):
        cells = self.selection
        if not cells:
            hit = self.keyboard_hit()
            cells = (hit[0],) if hit else ()
        selected = select_voxels(self.voxels, cells)
        if not selected:
            self.status.set('Выберите воксель или наведите на него курсор')
            return False
        self.parent.voxel_clipboard = normalize_model(selected)
        self.selection = set(selected)
        self.selected_cell = min(self.selection)
        self.select_edit_tool('select')
        self.status.set(f'Скопировано вокселей: {len(selected)}')
        return True

    def cut_voxels(self):
        if self.selection and self.copy_voxel():
            self.delete_voxels()

    def delete_voxels(self):
        if self.selection:
            remaining = select_voxels(self.voxels, self.voxels.keys() - self.selection)
            self.commit_edit(normalize_with_shift(remaining))

    def _selection_fits(self, cells):
        return self.canvas_bounds['mode'] == 'dynamic' or all(
            contains(self.canvas_bounds, point) for point in world_cells(cells, self.world_offset))

    def paste_voxel(self):
        clipboard = self.parent.voxel_clipboard
        if clipboard is None:
            self.status.set('Сначала скопируйте или вырежьте воксели')
            return
        if self.selected_group is not None or not self.object_is_visible(self.active_object):
            self.status.set('Сначала выберите видимый объект')
            return
        try:
            candidate = paste_near_selection(self.voxels, self.selection, clipboard,
                                             self._selection_fits)
            if candidate and self.commit_edit(candidate[0], selected=candidate[1]):
                self.select_edit_tool('select')
                self.pointer = None
                self.focus_scene_selection(immediate=True)
        except ValueError as exc:
            self.status.set(str(exc))

    def selection_transform(self, axis, distance):
        if not self.selection or not distance:
            return None
        if self.edit_tool.get() == 'extrude':
            candidate = extrude_selection(self.voxels, self.selection, axis, distance)
        else:
            delta = tuple(distance if i == axis else 0 for i in range(3))
            candidate = move_selection(self.voxels, self.selection, delta)
        if candidate and not self._selection_fits(candidate[1]):
            raise ValueError(tr('canvas_bounds.outside'))
        return candidate

    def transform_selection(self, axis, distance):
        try:
            candidate = self.selection_transform(axis, distance)
            if candidate:
                return self.commit_edit(candidate[0], selected=candidate[1])
        except ValueError as exc:
            self.status.set(str(exc))
        return False

    def start_selection_drag(self, x, y):
        if not self.selection or not self.object_is_visible(self.active_object):
            return False
        self.selection_drag = self.begin_axis_drag(x, y)
        self.selection_preview = None
        self.selection_drag_error = None
        return self.selection_drag is not None

    def update_selection_drag(self, x, y):
        axis, start_x, start_y, ux, uy, pixels, previous = self.selection_drag
        distance = round(((x - start_x) * ux + (y - start_y) * uy) / pixels)
        if distance == previous:
            return
        self.selection_drag = (axis, start_x, start_y, ux, uy, pixels, distance)
        self.selection_preview = None
        self.selection_drag_error = None
        try:
            self.selection_preview = self.selection_transform(axis, distance)
        except ValueError as exc:
            self.selection_drag_error = str(exc)
        self.schedule_draw()

    def finish_selection_drag(self, x, y):
        self.update_selection_drag(x, y)
        candidate = self.selection_preview
        error = self.selection_drag_error
        self.cancel_selection_drag()
        if candidate:
            self.commit_edit(candidate[0], selected=candidate[1])
        elif error:
            self.selection_drag_error = error
            self.status.set(error)
        self.schedule_draw()

    def cancel_selection_drag(self):
        self.selection_drag = None
        self.selection_preview = None
        self.selection_drag_error = None

    def clear_selection(self):
        self.cancel_selection_drag()
        self.selection.clear()
        self.selected_cell=None
        self.schedule_draw()

