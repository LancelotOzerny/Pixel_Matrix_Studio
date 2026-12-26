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
from .object_transforms import UNIT_SCALE, object_scale

TOOL_KEYS={'select':'V','pencil':'B','erase':'E','paint':'F','eyedropper':'I','pan':'H','orbit':'R','template':'T'}
from pixel_studio.tool_panel import ToolIconButton, FloatingToolPanel

EXAMPLE = '{"mode":"voxel","size":[1,1,1],"palette":{"1":"#93bb26"},"layers":[{"z":0,"pixels":["1"]}]}'

class SceneHistoryMixin:
    def scene_snapshot(self):
        self.store_scene_object()
        # Geometry is copy-on-write in voxel_edit; copy scene records, not every cell.
        objects = [{k: v for k, v in obj.items() if k not in ('undo', 'redo')}
                   for obj in self.scene_objects]
        return (objects, tuple(self.group_names), tuple(self.group_parents),
                tuple(self.group_visibility), self.active_object, self.selected_group, self.canvas_bounds,
                tuple(sorted(self.selected_objects)), self.scene_selection_anchor)

    def record_scene_history(self):
        record(self.undo_stack, self.redo_stack, self.scene_snapshot())

    def restore_scene_snapshot(self, snapshot):
        objects, names, parents, visibility, active, selected, self.canvas_bounds, *selection = snapshot
        old_offset = self.world_offset
        self.scene_objects = [dict(obj) for obj in objects]
        self.group_names, self.group_parents = list(names), list(parents)
        self.group_visibility = list(visibility)
        self.expanded_groups.intersection_update(range(len(names)))
        self.active_object, self.selected_group = active, selected
        self.selected_objects = set(selection[0]) if selection else ({active} if active is not None and selected is None else set())
        self.scene_selection_anchor = selection[1] if selection else active
        if active is not None:
            obj = self.scene_objects[active]
            self.size, self.voxels, self.world_offset = obj['size'], obj['voxels'], obj['offset']
            self.voxel_scale = object_scale(obj)
        else:
            self.size, self.voxels, self.world_offset = (1, 1, 1), VoxelMap(), (0, 0, 0)
            self.voxel_scale = UNIT_SCALE
        self.target = tuple(self.target[i] + old_offset[i] - self.world_offset[i] for i in range(3))
        if self.is_edit_mode() and len(self.selected_objects) != 1 and self.selected_group is None:
            self.toggle_scene_mode()
        self.layer.set('Все')
        self.cancel_selection_drag()
        self.selection.clear()
        self.selected_cell = self.pointer = None
        self.object_drag = None
        self.stroke_active = self._stroke_recorded = False
        self.cancel_camera_focus()
        self.scene_structure_changed()

    def history(self,redo=False):
        changed, snapshot = step(self.undo_stack, self.redo_stack,
                                 self.scene_snapshot(), forward=redo)
        if changed:
            self.restore_scene_snapshot(snapshot)

