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

from ..bounds import world_cell_boxes
from ..object_transforms import world_point
from ..editor import apply_brush, brush_cells
from ..ui.tool_options import PENCIL_TOOLS

TOOL_KEYS={'select':'V','pencil':'B','erase':'E','paint':'F','eyedropper':'I','pan':'H','orbit':'R','template':'T','extrude':'X'}
from pixel_studio.tool_panel import ToolIconButton, FloatingToolPanel

EXAMPLE = '{"mode":"voxel","size":[1,1,1],"palette":{"1":"#93bb26"},"layers":[{"z":0,"pixels":["1"]}]}'

class ToolsMixin:
    def is_edit_mode(self):
        return self.scene_mode.get() == 'Режим редактирования'

    def toggle_scene_mode(self):
        if not self.is_edit_mode() and len(self.selected_objects) != 1 and self.active_object is not None and self.selected_group is None:
            self.activate_scene_object(self.active_object)
        self.scene_mode.set('Обычный режим' if self.is_edit_mode() else 'Режим редактирования')
        self.cancel_selection_drag()
        self.selection.clear()
        self.selected_cell = None
        self.pointer = None
        self.stroke_active = False
        self.object_drag = None
        self.update_scene_mode_tools()
        self.invalidate_model()
        return 'break'

    def update_scene_mode_tools(self):
        controls = [*self.tool_buttons.values(), self.orbit_button, *self.object_buttons.values(), self.template_label]
        for button in controls:
            button.pack_forget()
            button.grid_forget()
        visible = [*self.tool_buttons.values(), self.orbit_button] if self.is_edit_mode() else list(self.object_buttons.values())
        for index, button in enumerate(visible):
            self.floating_tools._grid_positions[button] = (0, index)
            button.grid(row=index, column=0, padx=2, pady=3)
        if not self.is_edit_mode():
            for key, button in self.object_buttons.items():
                button.set_active(key == self.object_tool)
        self.floating_tools.reflow()
        self.tool_options.refresh()

    def select_object_tool(self, tool):
        self.object_tool = tool
        self.object_drag = None
        for key, button in self.object_buttons.items():
            button.set_active(key == tool)
        self.tool_options.refresh()
        self.canvas.focus_set()
        self.schedule_draw()

    def dispatch_key(self,e):
        if not accepts_editor_shortcuts(e):
            return None
        key=event_key(e)
        if key == 'f2':
            return self.rename_scene_node()
        if key == 'tab':
            return self.toggle_scene_mode()
        if not self.is_edit_mode() or e.widget is self.hierarchy_tree:
            actions = {'d': self.duplicate_scene_node, 'c': self.copy_scene_node,
                       'v': self.paste_scene_node}
            if e.state & 4 and key in actions:
                actions[key]()
                return 'break'
            if key == 'delete':
                self.delete_scene_node()
                return 'break'
            if not self.is_edit_mode() and not e.state & 4:
                moves = {'left': (-1, 0, 0), 'right': (1, 0, 0), 'up': (0, 1, 0), 'down': (0, -1, 0), 'prior': (0, 0, 1), 'next': (0, 0, -1)}
                if key in moves:
                    self.move_scene_selection(tuple(n * self.scene_move_step(i) for i, n in enumerate(moves[key])))
                elif key in ('g', 'r', 's'):
                    self.select_object_tool({'g': 'move', 'r': 'rotate', 's': 'scale'}[key])
                elif key == 'escape':
                    self.object_drag = None
                    self.schedule_draw()
                return 'break'
        if e.state & 4:
            actions={'a':self.select_all,'z':lambda:self.history(bool(e.state&1)),'y':lambda:self.history(True),'c':self.copy_voxel,'x':self.cut_voxels,'v':self.paste_voxel,'s':lambda:self.save(bool(e.state&1)),
                     'o':self.parent.load_file,'n':self.parent.create_document,'w':self.parent.close_tab}
            if key in actions:
                actions[key]()
            return 'break'
        directions = {'left': (0, -1), 'right': (0, 1),
                      'up': (1, 1), 'down': (1, -1),
                      'prior': (2, 1), 'next': (2, -1)}
        if self.selection and self.edit_tool.get() in ('select', 'extrude') and key in directions:
            self.transform_selection(*directions[key])
            return 'break'
        if key=='delete':
            self.delete_voxels()
            return 'break'
        if key=='escape':
            return self.cancel_preview()
        if key in '1234' and len(key)==1:
            return self.height_shortcut(e,('1','0.75','0.5','0.25')[int(key)-1])
        for tool,shortcut in TOOL_KEYS.items():
            if key==shortcut.lower():
                return self.tool_shortcut(e,tool)
        return 'break'

    def left_press(self,e):
        self.cancel_camera_focus()
        if not self.is_edit_mode():
            self._drag_history_recorded = False
            self.object_drag = self.begin_axis_drag(e.x, e.y)
            if self.object_drag is None:
                hit = self.pick_scene_object(e.x, e.y)
                if hit is not None:
                    if e.state & 4:
                        self.select_scene_objects(self.selected_objects ^ {hit}, hit)
                    elif hit not in self.selected_objects or self.selected_group is not None:
                        self.activate_scene_object(hit)
            return
        tool=self.edit_tool.get()
        if tool=='pan':
            self._panning=True
            self.last=(e.x,e.y)
            self._dragging=True
        elif tool=='orbit':
            self.start_drag(e)
        elif tool == 'extrude':
            # Extrusion acts on the existing selection, never creates a new one.
            if not self.start_selection_drag(e.x, e.y):
                self.status.set('Сначала выделите область (V), затем потяните за ось')
        elif tool == 'select':
            if not e.state & 0x0005 and self.start_selection_drag(e.x, e.y):
                return
            self.begin_selection(e)
        else:
            self.stroke_seen.clear()
            self.stroke_sources.clear()
            self._stroke_recorded=False
            self.stroke_active=tool in ('1','0.75','0.5','0.25','erase','paint')
            self.edit_3d(e)

    def left_motion(self,e):
        if not self.is_edit_mode():
            if self.object_drag is not None:
                axis, x, y, ux, uy, pixels, applied = self.object_drag
                if self.object_tool != 'move':
                    return
                total = round(((e.x-x)*ux + (e.y-y)*uy) / pixels)
                if total != applied:
                    delta = tuple((total-applied)*self.scene_move_step(axis) if i == axis else 0 for i in range(3))
                    if self.move_scene_selection(delta):
                        self.object_drag = (axis, x, y, ux, uy, pixels, total)
            return
        if self.selection_drag is not None:
            self.update_selection_drag(e.x, e.y)
        elif self._panning:
            x,y=self.last
            self.last=(e.x,e.y)
            self.move_view(e.x-x,e.y-y)
        elif self.edit_tool.get()=='orbit' and self._dragging:
            self.drag(e)
        elif self.selection_stroke:
            self.continue_selection(e)
        elif self.stroke_active:
            self.edit_3d(e)

    def left_release(self,e):
        if not self.is_edit_mode():
            drag, self.object_drag = self.object_drag, None
            if drag is not None and self.object_tool != 'move':
                axis, x, y, ux, uy, pixels, _ = drag
                distance = (e.x-x)*ux + (e.y-y)*uy
                if abs(distance) >= 8:
                    if self.object_tool == 'rotate':
                        self.rotate_scene_selection(axis, 1 if distance > 0 else -1)
                    else:
                        # Exponential dragging works even for objects smaller than one world unit.
                        factor = 2 ** max(-6.64, min(3.32, distance / 76))
                        self.scale_scene_selection(tuple(factor if i == axis else 1 for i in range(3)))
            return
        if self.selection_drag is not None:
            self.finish_selection_drag(e.x, e.y)
            return
        if self.selection_stroke:
            self.continue_selection(e)
            self.selection_stroke=False
            self.area_start=self.area_end=None
            self.schedule_draw()
        self.stroke_active=False
        self._stroke_recorded=False
        self.stroke_seen.clear()
        self.stroke_sources.clear()
        if self._panning or self.edit_tool.get()=='orbit':
            self._panning=False
            self.end_drag(e)

    def current_brush_size(self, tool=None):
        tool = self.edit_tool.get() if tool is None else tool
        return self.brush_sizes.get('pencil' if tool in PENCIL_TOOLS else tool, (1, 1, 1))

    def set_brush_size(self, size):
        tool = self.edit_tool.get()
        tool = 'pencil' if tool in PENCIL_TOOLS else tool
        if tool in self.brush_sizes and len(size) == 3 and all(type(n) is int and 1 <= n <= 50 for n in size):
            self.brush_sizes[tool] = tuple(size)
            self.schedule_draw()

    def current_brush_shape(self, tool=None):
        tool = self.edit_tool.get() if tool is None else tool
        return self.brush_shapes.get('pencil' if tool in PENCIL_TOOLS else tool, 'box')

    def choose_brush_shape(self, shape):
        tool = self.edit_tool.get()
        tool = 'pencil' if tool in PENCIL_TOOLS else tool
        if tool in self.brush_shapes and shape in ('box', 'sphere'):
            self.brush_shapes[tool] = shape
            self.tool_options.refresh()
            self.schedule_draw()

    def choose_pencil_axis(self, axis):
        self.pencil_axis = axis
        self.select_edit_tool(self.pencil_height)

    def choose_height(self, height):
        self.pencil_height = height
        self.select_edit_tool(height)

    def select_edit_tool(self,value):
        self.cancel_selection_drag()
        self.edit_tool.set(value)
        if value in PENCIL_TOOLS:
            self.pencil_height = value
        if self.parent.active_voxel is self:
            self.parent.refresh_sketch_tool()
        self._hover_key=None
        self.schedule_draw()
        if value!='template':
            self.template_label.pack_forget()
        active='pencil' if value in ('1','0.75','0.5','0.25') else value
        for key,button in self.tool_buttons.items():
            button.set_active(key==active)
        self.tool_options.refresh()

    def tool_shortcut(self,e,tool):
        if e.state & 0x000c or isinstance(e.widget,(tk.Entry,ttk.Entry,tk.Text,ttk.Combobox)):
            return
        if tool=='template':
            if self.active_template is not None:
                self.select_edit_tool('template')
            else:
                self.show_templates()
        else:
            self.select_edit_tool(self.pencil_height if tool=='pencil' else tool)
        return 'break'

    def height_shortcut(self,e,height):
        if e.state & 0x000c or isinstance(e.widget,(tk.Entry,ttk.Entry,tk.Text,ttk.Combobox)):
            return
        self.choose_height(height)
        return 'break'

    def cancel_preview(self,e=None):
        if self.selection_drag is not None:
            self.cancel_selection_drag()
            self.schedule_draw()
            return 'break'
        self.clear_selection()
        self.select_edit_tool(self.pencil_height)
        return 'break'

    def edit_3d(self,e):
        self.pointer=(e.x,e.y)
        hit=self.hit_at(e.x,e.y)
        if not hit:
            tool = self.edit_tool.get()
            if not self.voxels and tool in ('1', '0.75', '0.5', '0.25'):
                voxels = VoxelMap()
                cell = (0, 0, 0)
                voxels[cell] = self.edit_color
                voxels.set_shape(cell, self.pencil_axis, int(float(tool) * 4))
                self.stroke_seen.add(self.world_offset)
                self.commit_edit(((1, 1, 1), voxels, cell))
            return
        if self.edit_tool.get()=='select':
            cell=hit[0]
            if e.state & 0x0005:
                if cell in self.selection:
                    self.selection.remove(cell)
                else:
                    self.selection.add(cell)
            else:
                self.selection={cell}
            self.selected_cell=cell if cell in self.selection else next(iter(self.selection),None)
            self.schedule_draw()
            return
        if self.edit_tool.get()=='eyedropper':
            self.set_color(self.voxels[hit[0]])
            self.refresh_palette()
            self.select_edit_tool(self.pencil_height)
            return
        if self.edit_tool.get()=='template':
            try:
                self.commit_edit(stamp_template(self.voxels,*hit,self.active_template))
            except ValueError as exc:
                self.status.set(str(exc))
            return
        self.apply_at(hit, self.edit_tool.get(), self.edit_color)

    def apply_at(self, hit, tool, color):
        cell, normal = hit
        offset = self.world_offset
        skip = {tuple(round((p[i] - offset[i]) / self.voxel_scale[i]) for i in range(3))
                for p in self.stroke_seen} if self.stroke_active else set()
        size = self.current_brush_size(tool)
        shape = self.current_brush_shape(tool)
        world = world_point(cell, offset, self.voxel_scale)
        # Wide stamps must process newly reached edge cells even when their
        # centers overlap the previous stamp. For pencil strokes, do not
        # build another layer on a voxel that the same stroke just created.
        if cell in skip and (size == (1, 1, 1) or tool in PENCIL_TOOLS and world not in self.stroke_sources):
            return
        try:
            result, touched = apply_brush(self.voxels, cell, normal, tool, color,
                                          size, self.pencil_axis, skip, shape)
        except ValueError as exc:
            self.status.set(str(exc))
            return
        if result is None:
            if tool == 'erase':
                self.status.set('Нельзя удалить последний воксель объекта')
            return
        if self.commit_edit(result) and self.stroke_active:
            self.stroke_seen.update(world_point(p, offset, self.voxel_scale) for p in touched)
            self.stroke_sources.update(world_point(p, offset, self.voxel_scale)
                                       for p in brush_cells(cell, normal, size, shape) if p in touched)

    def commit_edit(self, result, selected=None):
        if not self.is_edit_mode():
            return
        if self.selected_group is not None or len(self.selected_objects) != 1 or not self.object_is_visible(self.active_object):
            self.status.set('Сначала выберите видимый объект')
            return
        if not result[1]:
            self.status.set('Нельзя удалить последний воксель объекта')
            return
        size, voxels, shift = result
        offset = world_point(shift, self.world_offset, self.voxel_scale)
        bounds = self.bounds_after_edit(world_cell_boxes(voxels, offset, self.voxel_scale))
        if bounds is None:
            return
        if not self.stroke_active or not self._stroke_recorded:
            self.record_scene_history()
            self._stroke_recorded = self.stroke_active
        self.size, self.voxels, self.world_offset = size, voxels, offset
        self.canvas_bounds = bounds
        self.target=tuple(self.target[i]-shift[i]*self.voxel_scale[i] for i in range(3))
        # Transform coordinates were calculated before normalizing the object.
        self.selection = ({tuple(p[i] - shift[i] for i in range(3)) for p in selected}
                          if selected is not None else set())
        self.selected_cell = min(self.selection, default=None)
        self.dirty=True
        self.parent.voxel_title(self)
        self.layer.set('Все')
        self.invalidate_model()
        return True
