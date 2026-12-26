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

EXAMPLE = '{"mode":"voxel","size":[1,1,1],"palette":{"1":"#93bb26"},"layers":[{"z":0,"pixels":["1"]}]}'

class CameraMixin:
    MIN_VIEW_RADIUS = 16
    MAX_VIEW_RADIUS = 50
    MAX_ZOOM = 8

    @property
    def view_radius(self):
        if self.canvas_bounds['mode'] == 'fixed':
            longest_axis = max(self.canvas_bounds['size'])
        else:
            bounds = self.scene_extent()
            longest_axis = max(end - start for start, end in zip(*bounds)) if bounds else 0
        return min(self.MAX_VIEW_RADIUS, max(self.MIN_VIEW_RADIUS, 2 * longest_axis))

    @property
    def view_distance(self):
        return self.camera_distance / min(1.0, self.zoom)

    @property
    def minimum_zoom(self):
        return min(1.0, self.camera_distance / self.view_radius)

    def cancel_camera_focus(self):
        if self._focus_job is not None:
            self.after_cancel(self._focus_job)
            self._focus_job = None

    def focus_scene_selection(self, immediate=False):
        bounds = self.scene_selection_bounds()
        if bounds is None:
            return
        self.cancel_camera_focus()
        low, high = bounds
        end = tuple((low[i]+high[i])/2-self.world_offset[i] for i in range(3))
        distance = self._framing_distance(end - start for start, end in zip(low, high))
        if immediate:
            self.target = end
            self.camera_distance = distance
            self.zoom = 1.0
            self.pan_x = self.pan_y = 0
            self.schedule_draw()
            return
        start = self.target
        initial_distance, initial_zoom = self.camera_distance, self.zoom
        initial_pan = (self.pan_x, self.pan_y)

        def frame(step):
            self._focus_job = None
            t = step/24
            ease = t*t*(3-2*t)
            self.target = tuple(start[i]+(end[i]-start[i])*ease for i in range(3))
            self.camera_distance = initial_distance+(distance-initial_distance)*ease
            self.zoom = initial_zoom+(1-initial_zoom)*ease
            self.pan_x, self.pan_y = (v*(1-ease) for v in initial_pan)
            self.schedule_draw()
            if step < 24:
                self._focus_job = self.after(16, lambda: frame(step+1))
        frame(0)

    def move_view(self,dx,dy):
        self.cancel_camera_focus()
        a, b = math.cos(self.angle), math.sin(self.angle)
        s, t = math.sin(self.elevation), math.cos(self.elevation)
        right, down = (a, -b, 0), (s*b, s*a, -t)
        focal = max(1, min(self.canvas.winfo_width(), self.canvas.winfo_height())) * 1.18 * max(1.0, self.zoom)
        scale = self.view_distance / focal
        self.target = tuple(self.target[i] - scale * (dx*right[i] + dy*down[i]) for i in range(3))
        self.schedule_draw()

    def _framing_distance(self, size):
        return min(self.view_radius, max(1, math.hypot(*size) / 2) * 2.8)

    def reset_view(self):
        self.cancel_camera_focus()
        self._axis_view = None
        self.pan_x=self.pan_y=0
        self.angle,self.elevation,self.zoom=0.65,0.55,1.0
        bounds = self.canvas_bounds
        if bounds['mode'] == 'fixed':
            self.target = tuple(origin + length / 2 - offset for origin, length, offset
                                in zip(bounds['origin'], bounds['size'], self.world_offset))
            size = bounds['size']
        else:
            self.target = tuple(n / 2 for n in self.physical_size)
            size = self.physical_size
        self.camera_distance = self._framing_distance(size)
        self.schedule_draw()

    def set_axis_view(self, axis, sign):
        self.cancel_camera_focus()
        if self._axis_view == (axis, sign):
            sign = -sign
        self._axis_view = (axis, sign)
        self.angle = ((math.pi / 2 if sign > 0 else -math.pi / 2) if axis == 0
                      else math.pi if axis == 1 and sign < 0 else 0)
        self.elevation = sign * math.pi / 2 if axis == 2 else 0
        self.canvas.focus_set()
        self.schedule_draw()

    def middle_press(self,e):
        self.middle_drag=True
        self.last=(e.x,e.y)
        self._dragging=True
        self.canvas.focus_set()
        return 'break'

    def middle_motion(self,e):
        if self.middle_drag:
            x,y=self.last
            self.last=(e.x,e.y)
            self.move_view(e.x-x,e.y-y)
        return 'break'

    def middle_release(self,e):
        if self.middle_drag:
            self.middle_drag=False
            self.end_drag(e)
        return 'break'

    def right_press(self,e):
        self.cancel_camera_focus()
        self._right_origin=(e.x,e.y)
        self._right_moved=False
        self.last=(e.x,e.y)

    def right_motion(self,e):
        if not self._right_moved:
            if math.hypot(e.x-self._right_origin[0],e.y-self._right_origin[1])<4:
                return
            self._right_moved=True
            self._dragging=True
        self.drag(e)

    def right_release(self,e):
        if self._right_moved:
            self.end_drag(e)
            return
        if self.selection:
            menu=tk.Menu(self,tearoff=False)
            menu.add_command(label='Создать шаблон…',command=self.create_template)
            menu.add_command(label='Снять выделение',command=self.clear_selection)
            menu.tk_popup(e.x_root,e.y_root)

    def start_drag(self,e):
        self.last=(e.x,e.y)
        self._dragging = True

    def drag(self,e):
        x,y=self.last
        self._axis_view = None
        sensitivity = 0.012 * 0.8
        self.angle+=(e.x-x)*sensitivity
        limit = math.pi / 2 - 0.01
        self.elevation=max(-limit,min(limit,self.elevation+(e.y-y)*sensitivity))
        self.last=(e.x,e.y)
        self.schedule_draw()

    def end_drag(self,e):
        self._dragging = False
        self.schedule_draw()

    def scale(self,factor):
        self.cancel_camera_focus()
        # A resize can reduce the allowed radius while the camera is already outside it.
        # Keep that view until the user moves in, without allowing it to move farther out.
        lower = min(self.minimum_zoom, self.zoom)
        self.zoom = max(lower, min(self.MAX_ZOOM, self.zoom * factor))
        self.schedule_draw()

    def set_zoom(self, slider_value):
        self.scale(math.exp(float(slider_value)) / self.zoom)

