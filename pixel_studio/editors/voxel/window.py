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

TOOL_KEYS={'select':'V','pencil':'B','erase':'E','paint':'F','eyedropper':'I','pan':'H','orbit':'R','template':'T','extrude':'X'}
from pixel_studio.tool_panel import ToolIconButton, FloatingToolPanel

EXAMPLE = '{"mode":"voxel","size":[1,1,1],"palette":{"1":"#93bb26"},"layers":[{"z":0,"pixels":["1"]}]}'

from .ui.voxel_hierarchy import HierarchyMixin
from .ui.tool_options import VoxelToolOptions
from .scene import SceneMixin
from .camera import CameraMixin
from .renderer import RendererMixin
from .selection import SelectionMixin
from .tools.controller import ToolsMixin
from .history import SceneHistoryMixin
from .resources import ResourceMixin
from .project import VoxelProjectMixin

from .bounds import VoxelBoundsMixin

class VoxelWindow(HierarchyMixin, SceneMixin, CameraMixin, RendererMixin, SelectionMixin, ToolsMixin, SceneHistoryMixin, ResourceMixin, VoxelProjectMixin, VoxelBoundsMixin, ttk.Frame):
    def __init__(self, master, parent):
        super().__init__(master)
        self.parent = parent
        self.path = None
        self.size = (1,1,1)
        self.voxels = {}
        self.scene_objects = []
        self.group_visibility = [True, True]
        self.group_names = ['Окружение', 'Персонажи']
        self.group_parents = [None, None]
        self.scene_mode = tk.StringVar(master=self, value='Обычный режим')
        self.object_tool = 'move'
        self.object_drag = None
        self._drag_history_recorded = False
        self._focus_job = None
        self._move_axes = []
        self.selected_group = None
        self.active_object = None
        self.selected_objects = set()
        self.scene_selection_anchor = None
        self.angle = 0.65
        self.elevation = 0.55
        self.zoom = 1.0
        self.zoom_slider = tk.DoubleVar(master=self, value=0)
        self.zoom_percent = tk.StringVar(master=self, value='100%')
        self._faces = None
        self._face_layer = None
        self._pending_draw = None
        self._image = None
        self._dragging = False
        self.layer = tk.StringVar(value='Все')
        self.status = tk.StringVar()
        self.edit_tool = tk.StringVar(value='1')
        self.edit_color = '#93bb26'
        self.pan_x = self.pan_y = 0
        self.dirty = False
        self.undo_stack=[]
        self.redo_stack=[]
        self._panning = False
        self._recent = list(parent.settings.recent_files)
        self._render_camera = None
        self.tool_buttons = {}
        self.pencil_height = '1'
        self.pencil_axis = 2
        self.brush_sizes = {tool: (1, 1, 1) for tool in ('pencil', 'erase', 'paint')}
        self.brush_shapes = {tool: 'box' for tool in self.brush_sizes}
        self._axis_view = None
        self.selected_cell = None
        self.selection=set()
        self.selection_mode='brush'
        self.selection_stroke=False
        self.selection_drag = None
        self.selection_preview = None
        self.selection_drag_error = None
        self.area_start=None
        self.area_end=None
        self.area_base=set()
        self.middle_drag=False
        self.target=(0.5,0.5,0.5)
        self.camera_distance=2.8
        self.grid_enabled=tk.BooleanVar(master=self,value=True)
        self.grid_step=tk.IntVar(master=self,value=1)
        self.grid_color='#343945'
        self.grid_plane=tk.StringVar(master=self,value='XY')
        self.library=parent.resource_library.for_mode('3D')
        self.active_template=None
        self.template_voxels=None
        self._hover_key=None
        self._ghost_cache=None
        self._scene_cache=None
        self._right_moved=False
        bar = ttk.Frame(self)
        bar.pack(fill='x', pady=(7, 8))
        self.undo_button = ttk.Button(bar, text='↶', width=3, command=self.history)
        self.undo_button.pack(side='left', padx=(4, 2))
        self.redo_button = ttk.Button(bar, text='↷', width=3, command=lambda: self.history(True))
        self.redo_button.pack(side='left', padx=(0, 12))
        Tooltip(self.undo_button, 'Отменить (Ctrl+Z)')
        Tooltip(self.redo_button, 'Повторить (Ctrl+Y)')
        ttk.Button(bar, text='Экспорт OBJ', command=self.export).pack(side='left')
        ttk.Checkbutton(bar, text='Сетка', variable=self.grid_enabled,
                        command=self.schedule_draw).pack(side='left', padx=(16, 5))
        grid_button = ttk.Button(bar, text='▦', width=3, command=self.configure_grid)
        grid_button.pack(side='left')
        Tooltip(grid_button, 'Настройки сетки')
        ttk.Button(bar, text='⛶', width=3, command=self.reset_view).pack(side='left', padx=(5, 0))
        ttk.Button(bar, textvariable=self.scene_mode, command=self.toggle_scene_mode).pack(side='left', padx=8)
        self.tool_options = VoxelToolOptions(self, self)
        self.tool_options.pack(fill='x', pady=(0, 6))
        self._make_inspector(parent.palette_controls)
        self.scene_panes = tk.PanedWindow(self, orient='horizontal', bg=BORDER,
                                          bd=0, sashwidth=7, sashrelief='flat')
        self.scene_panes.pack(fill='both', expand=True)
        viewport = ttk.Frame(self.scene_panes, style='Card.TFrame', padding=1)
        self.viewport_frame = viewport
        self.scene_panes.add(viewport, minsize=160, stretch='always')
        self.floating_tools=FloatingToolPanel(parent.tool_panes)
        tools=self.floating_tools.content
        assets=Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parents[3]))/'assets'/'icons'
        for label,value,icon,action in [
            ('Выделение','select','select',lambda:self.select_edit_tool('select')),
            ('Вытягивание выделения по осям','extrude','extrude',lambda:self.select_edit_tool('extrude')),
            ('Карандаш','pencil','pencil',lambda:self.select_edit_tool(self.pencil_height)),
            ('Удалить','erase','eraser',lambda:self.select_edit_tool('erase')),
            ('Закрасить','paint','fill',lambda:self.select_edit_tool('paint')),
            ('Пипетка','eyedropper','eyedropper',lambda:self.select_edit_tool('eyedropper')),
            ('Шаблоны','template','model',self.show_templates),
            ('Переместить вид','pan','pan',lambda:self.select_edit_tool('pan')),
        ]:
            icon_path=assets/(icon+'.png')
            if icon=='model' and not icon_path.is_file():
                icon_path=assets/'select.png'
            button=ToolIconButton(tools,icon_path,action)
            button.grid(row=len(self.tool_buttons), column=0, padx=2, pady=3)
            self.tool_buttons[value]=button
            Tooltip(button,label+' ('+TOOL_KEYS[value]+')')
        self.move_button = ToolIconButton(tools, assets/'pan.png', lambda: self.select_object_tool('move'))
        self.rotate_button = ToolIconButton(tools, assets/'rotate.png', lambda: self.select_object_tool('rotate'))
        self.scale_button = ToolIconButton(tools, assets/'scale.png', lambda: self.select_object_tool('scale'))
        self.object_buttons = {'move': self.move_button, 'rotate': self.rotate_button, 'scale': self.scale_button}
        Tooltip(self.move_button, 'Перемещение объекта по осям (G)')
        Tooltip(self.rotate_button, 'Вращение объектов по осям (R)')
        Tooltip(self.scale_button, 'Размер объектов (S)')
        orbit=ttk.Button(tools,text='↻',width=3,command=lambda:self.select_edit_tool('orbit'))
        self.orbit_button = orbit
        orbit.grid(row=len(self.tool_buttons), column=0, padx=2, pady=3)
        Tooltip(orbit,'Вращение (R)')
        self.template_button=self.tool_buttons['template']
        self.template_label=ttk.Label(tools, text='', wraplength=42, background=PANEL)
        self.canvas = tk.Canvas(viewport,bg=VIEW_BG,highlightthickness=0)
        self.hierarchy_panel = self.build_hierarchy_panel(self.scene_panes)
        self.scene_panes.add(self.hierarchy_panel, minsize=150, width=220, stretch='never')
        self.canvas.pack(side='left',fill='both',expand=True)
        self.view_gizmo = ViewGizmo(viewport, self.set_axis_view)
        self.view_gizmo.place(in_=self.canvas, relx=1, x=-8, y=8, anchor='ne')
        self.floating_tools.attach(self.canvas)
        self.canvas.bind('<Map>',lambda e:self.floating_tools.attach(self.canvas),add='+')
        self.canvas.bind('<Configure>',lambda e:self.schedule_draw(),add='+')
        self.canvas.bind('<ButtonPress-1>',self.left_press)
        self.canvas.bind('<Enter>',lambda e:self.canvas.focus_set())
        self.canvas.bind('<Motion>',self.pointer_motion)
        self.canvas.bind('<Leave>',lambda e:self.clear_pointer())
        self.canvas.bind('<B1-Motion>',self.left_motion)
        self.canvas.bind('<ButtonRelease-1>',self.left_release)
        self.canvas.bind('<ButtonPress-2>',self.middle_press)
        self.canvas.bind('<B2-Motion>',self.middle_motion)
        self.canvas.bind('<ButtonRelease-2>',self.middle_release)
        self.canvas.bind('<ButtonPress-3>',self.right_press)
        self.canvas.bind('<B3-Motion>',self.right_motion)
        self.canvas.bind('<ButtonRelease-3>',self.right_release)
        self.canvas.bind('<MouseWheel>',lambda e:self.scale(1.12 if e.delta>0 else 1/1.12))
        self.canvas.bind('<Button-4>',lambda e:self.scale(1.12))
        self.canvas.bind('<Button-5>',lambda e:self.scale(1/1.12))

        self.stroke_seen=set()
        self.stroke_sources=set()
        self.stroke_active=False
        self._stroke_recorded=False
        self.world_offset=(0,0,0)
        self.voxel_scale = (1, 1, 1)
        self.select_edit_tool('1')
        self.set_text(EXAMPLE)
        self.update_scene_mode_tools()
        if hasattr(parent, '_workspace_layout'):
            parent._bind_dock_handle(self.hierarchy_drag_handle, 'hierarchy', self.scene_panes)
            self.scene_panes.bind('<ButtonRelease-1>', lambda e: self.after_idle(lambda: parent._remember_hierarchy_size(self)) if self.scene_panes.identify(e.x, e.y) else None, add='+')
            parent._apply_hierarchy(self)
            self.floating_tools.set_visible(False)
        for widget in (self.canvas, self.hierarchy_tree):
            widget.bind('<Tab>', lambda event: self.toggle_scene_mode())

    def _make_inspector(self, sidebar):
        self.layer_card = ttk.Frame(sidebar, style='Card.TFrame', padding=10)
        ttk.Label(self.layer_card, text='Слой Z', style='CardTitle.TLabel').pack(side='left')
        self.layers = ttk.Combobox(self.layer_card, textvariable=self.layer, state='readonly', width=8)
        self.layers.pack(side='right')
        self.layers.bind('<<ComboboxSelected>>', lambda event: self.schedule_draw())

        self.inspector = ttk.Frame(sidebar)
        grid = ttk.Frame(self.inspector, style='Card.TFrame', padding=10)
        grid.pack(fill='x', pady=(7, 0))
        ttk.Label(grid, text='Сетка', style='CardTitle.TLabel').grid(row=0, column=0, sticky='w')
        ttk.Checkbutton(grid, style='Card.TCheckbutton', variable=self.grid_enabled,
                        command=self.schedule_draw).grid(row=0, column=1, sticky='e')
        ttk.Label(grid, text='Цвет', style='Card.TLabel').grid(row=1, column=0, sticky='w')
        self.grid_swatch = tk.Label(grid, background=self.grid_color, width=4, highlightthickness=1,
                                    highlightbackground=BORDER)
        self.grid_swatch.grid(row=1, column=1, sticky='e', pady=(5, 0))
        ttk.Button(grid, text='Настройки сетки', command=self.configure_grid).grid(
            row=2, column=0, columnspan=2, sticky='ew', pady=(8, 0))
        grid.columnconfigure(0, weight=1)

        view = ttk.Frame(self.inspector, style='Card.TFrame', padding=10)
        view.pack(fill='x', pady=(7, 0))
        ttk.Label(view, text='Вид', style='CardTitle.TLabel').pack(anchor='w')
        ttk.Button(view, text='⛶  Сбросить вид', command=self.reset_view).pack(fill='x', pady=(6, 0))

    def destroy(self):
        if hasattr(self, 'floating_tools') and self.floating_tools.winfo_exists():
            self.floating_tools.destroy()
        self.cancel_camera_focus()
        if self._pending_draw is not None:
            self.after_cancel(self._pending_draw)
            self._pending_draw=None
        super().destroy()

    def dispose(self):
        if self.hierarchy_panel.master is not self.scene_panes:
            self.hierarchy_panel.destroy()
        self.inspector.destroy()
        self.layer_card.destroy()
        self.destroy()

