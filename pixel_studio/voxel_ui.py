"""MVP voxel workspace using Tk canvas and cached perspective projection."""
import math
from copy import deepcopy
import json
import sys
from PIL import Image, ImageDraw, ImageOps, ImageTk
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, colorchooser, simpledialog
from pathlib import Path
from .voxel import VoxelMap, parse_voxels, surface_faces, export_obj
from .voxel_edit import (pick_voxel, apply_model_tool, normalize_model, normalize_with_shift,
                         model_data, make_template, stamp_template, template_placement,
                         placement_valid, select_voxels, paste_voxels)
from .view_gizmo import ViewGizmo
from .parser import save_json
from .sketch import SKETCH_KEY
from .history import record, step
from .shortcuts import event_key, accepts_editor_shortcuts
from .project_format import project_type, versioned
from .theme import BORDER, PANEL, VIEW_BG, ACCENT, ACCENT_HOVER, TEXT
from .palette import Tooltip, parse_hex_color, color_hex
from types import SimpleNamespace

TOOL_KEYS={'select':'V','pencil':'B','erase':'E','paint':'F','eyedropper':'I','pan':'H','orbit':'R','template':'T'}
from .tool_panel import ToolIconButton, FloatingToolPanel

EXAMPLE = '{"mode":"voxel","size":[1,1,1],"palette":{"1":"#93bb26"},"layers":[{"z":0,"pixels":["1"]}]}'

class VoxelWindow(ttk.Frame):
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
        self.object_drag = None
        self._drag_history_recorded = False
        self._focus_job = None
        self._move_axes = []
        self.selected_group = None
        self.active_object = None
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
        self._axis_view = None
        self.selected_cell = None
        self.selection=set()
        self.selection_mode='brush'
        self.selection_stroke=False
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
        self._make_inspector(parent.palette_controls)
        self.scene_panes = tk.PanedWindow(self, orient='horizontal', bg=BORDER,
                                          bd=0, sashwidth=7, sashrelief='flat')
        self.scene_panes.pack(fill='both', expand=True)
        viewport = ttk.Frame(self.scene_panes, style='Card.TFrame', padding=1)
        self.scene_panes.add(viewport, minsize=160, stretch='always')
        self.floating_tools=FloatingToolPanel(viewport)
        tools=self.floating_tools.content
        assets=Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parent.parent))/'assets'/'icons'
        for label,value,icon,action in [
            ('Выделение — кисть / область','select','select',self.show_selection_modes),
            ('Карандаш — высота блока','pencil','pencil',self.show_pencil_menu),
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
            button.pack(pady=1)
            self.tool_buttons[value]=button
            Tooltip(button,label+' ('+TOOL_KEYS[value]+')')
        self.pencil_menu=tk.Menu(self, tearoff=False)
        for index,height in enumerate(('1','0.75','0.5','0.25'),1):
            self.pencil_menu.add_command(label=height,accelerator=str(index),command=lambda h=height:self.choose_height(h))
        self.move_button = ToolIconButton(tools, assets/'pan.png', lambda: self.canvas.focus_set())
        Tooltip(self.move_button, 'Перемещение объекта по осям')
        orbit=ttk.Button(tools,text='↻',width=3,command=lambda:self.select_edit_tool('orbit'))
        self.orbit_button = orbit
        orbit.pack(fill='x', pady=1)
        Tooltip(orbit,'Вращение (R)')
        self.template_button=self.tool_buttons['template']
        self.template_label=ttk.Label(tools, text='', wraplength=42, background=PANEL)
        self.selection_menu=tk.Menu(self, tearoff=False)
        self.selection_menu.add_command(label='Кисть',command=lambda:self.set_selection_mode('brush'))
        self.selection_menu.add_command(label='Область',command=lambda:self.set_selection_mode('area'))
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
        self.stroke_active=False
        self._stroke_recorded=False
        self.world_offset=(0,0,0)
        self.select_edit_tool('1')
        self.set_text(EXAMPLE)
        self.update_scene_mode_tools()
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

    def build_hierarchy_panel(self, master):
        """Scene hierarchy with independent editable voxel objects."""
        panel = ttk.Frame(master, style='Card.TFrame', width=220, padding=6)
        panel.pack_propagate(False)

        # Draw crisp, transparent icons independently of the native Tk theme.
        def make_icon(kind):
            image = Image.new('RGBA', (20, 20))
            draw = ImageDraw.Draw(image)
            if kind == 'hierarchy':
                for offset in (10, 5, 0):
                    draw.line([(2, 5 + offset), (10, 1 + offset),
                               (18, 5 + offset), (10, 9 + offset),
                               (2, 5 + offset)], fill=ACCENT_HOVER, width=2)
            elif kind == 'folder':
                draw.polygon([(2, 4), (8, 4), (10, 6), (18, 6),
                              (18, 16), (2, 16)], fill=ACCENT_HOVER)
                draw.line([(3, 7), (17, 7)], fill='#ffbc68')
            elif kind in ('eye', 'eye_off'):
                color = TEXT if kind == 'eye' else '#777d8a'
                draw.line([(2, 10), (6, 6), (10, 5), (14, 6), (18, 10),
                           (14, 14), (10, 15), (6, 14), (2, 10)], fill=color, width=1)
                draw.ellipse((8, 8, 12, 12), fill=color)
                if kind == 'eye_off':
                    draw.line([(3, 17), (17, 3)], fill=color, width=2)
            else:
                draw.line([(10, 2), (17, 6), (17, 14), (10, 18),
                           (3, 14), (3, 6), (10, 2),
                           (17, 6), (10, 10), (3, 6)], fill=TEXT, width=1)
                draw.line([(10, 10), (10, 18)], fill=TEXT, width=1)
            return ImageTk.PhotoImage(image, master=panel)

        heading_icon = make_icon('hierarchy')
        folder_icon = make_icon('folder')
        object_icon = make_icon('cube')
        eye_icon = make_icon('eye')
        eye_off_icon = make_icon('eye_off')
        panel.hierarchy_icons = (heading_icon, folder_icon, object_icon, eye_icon, eye_off_icon)
        ttk.Label(panel, text='Иерархия', image=heading_icon, compound='left',
                  padding=(4, 2), style='CardTitle.TLabel').pack(
                      fill='x', pady=(2, 6))
        tk.Frame(panel, bg=BORDER, height=1).pack(fill='x', pady=(0, 5))

        # A borderless canvas gives explicit control over row spacing,
        # centered disclosure arrows and the thin orange selection outline.
        tree = tk.Canvas(panel, bg=VIEW_BG, bd=0, highlightthickness=0,
                         relief='flat', takefocus=False)
        tree.pack(fill='both', expand=True)
        expanded = set()
        self.expanded_groups = expanded
        visible_rows = []
        row_height = 30

        drag_source = None
        drag_start = None
        drag_target = None
        rename_entry = None
        rename_node = None
        def redraw(event=None):
            tree.delete('all')
            visible_rows.clear()
            def append_group(group_index, depth):
                visible_rows.append((group_index, None, self.group_names[group_index], depth))
                if group_index in expanded:
                    for child, parent in enumerate(self.group_parents):
                        if parent == group_index:
                            append_group(child, depth + 1)
                    visible_rows.extend((group_index, index, obj['name'], depth + 1)
                                        for index, obj in enumerate(self.scene_objects)
                                        if obj['group'] == group_index)
            for group_index, parent in enumerate(self.group_parents):
                if parent is None:
                    append_group(group_index, 0)
            width = max(1, tree.winfo_width())
            tree.configure(scrollregion=(0, 0, width, len(visible_rows) * row_height))
            for index, (group_index, child_index, name, depth) in enumerate(visible_rows):
                y = index * row_height
                cy = y + row_height // 2
                is_group = child_index is None
                if (is_group and self.selected_group == group_index or
                        not is_group and self.selected_group is None and child_index == self.active_object):
                    tree.create_rectangle(1, y + 1, width - 2, y + row_height - 1,
                                          fill='#3c2b1d', outline=ACCENT_HOVER)
                indent = depth * 20
                if is_group and drag_target == group_index:
                    tree.create_rectangle(1, y + 1, width - 2, y + row_height - 1, outline=ACCENT_HOVER, width=2)
                if is_group:
                    if group_index in expanded:
                        points = (7, cy - 3, 15, cy - 3, 11, cy + 2)
                    else:
                        points = (8, cy - 4, 8, cy + 4, 13, cy)
                    points = tuple(value + indent if i % 2 == 0 else value for i, value in enumerate(points))
                    tree.create_polygon(*points, fill=TEXT, outline='')
                icon_x = 29 + indent
                tree.create_image(icon_x, cy, image=folder_icon if is_group else object_icon)
                visible = (self.group_is_visible(group_index) if is_group
                           else self.object_is_visible(child_index))
                own_visible = (self.group_visibility[group_index] if is_group
                               else self.scene_objects[child_index].get('visible', True))
                node = ('group', group_index) if is_group else ('object', child_index)
                if rename_entry is not None and rename_node == node:
                    tree.create_window(icon_x + 16, cy, window=rename_entry, anchor='w',
                                       width=max(25, width - icon_x - 49), height=24)
                else:
                    tree.create_text(icon_x + 16, cy, text=name, anchor='w',
                                     fill=TEXT if visible else '#777d8a', font=('Segoe UI', 10))
                tree.create_image(width - 15, cy, image=eye_icon if own_visible else eye_off_icon)

        def finish_rename(commit):
            nonlocal rename_entry, rename_node
            if rename_entry is None:
                return 'break'
            entry, node = rename_entry, rename_node
            name = entry.get().strip()
            rename_entry = rename_node = None
            entry.destroy()
            if commit and name:
                kind, index = node
                previous = self.group_names[index] if kind == 'group' else self.scene_objects[index]['name']
                if previous != name:
                    self.record_scene_history()
                if kind == 'group':
                    self.group_names[index] = name
                else:
                    self.scene_objects[index]['name'] = name
                self.dirty = True
                self.parent.voxel_title(self)
            redraw()
            tree.focus_set()
            return 'break'

        def start_rename(event=None):
            nonlocal rename_entry, rename_node
            if rename_entry is not None:
                return 'break'
            node = self.hierarchy_selection()
            if node is None:
                return 'break'
            kind, index = node
            group = index if kind == 'group' else self.scene_objects[index]['group']
            parent = self.group_parents[group] if kind == 'group' else group
            while parent is not None:
                expanded.add(parent)
                parent = self.group_parents[parent]
            redraw()
            row = next((i for i, (g, c, _, _) in enumerate(visible_rows)
                        if (('group', g) if c is None else ('object', c)) == node), None)
            if row is None:
                return 'break'
            y = row * row_height
            if y < tree.canvasy(0) or y + row_height > tree.canvasy(tree.winfo_height()):
                tree.yview_moveto(y / max(1, len(visible_rows) * row_height))
            rename_node = node
            rename_entry = ttk.Entry(tree)
            name = self.group_names[index] if kind == 'group' else self.scene_objects[index]['name']
            rename_entry.insert(0, name)
            rename_entry.bind('<Return>', lambda e: finish_rename(True))
            rename_entry.bind('<Escape>', lambda e: finish_rename(False))
            rename_entry.bind('<FocusOut>', lambda e: finish_rename(True))
            redraw()
            rename_entry.focus_set()
            rename_entry.selection_range(0, 'end')
            return 'break'

        def select_row(event):
            nonlocal drag_source, drag_start, drag_target
            drag_source = drag_start = drag_target = None
            tree.focus_set()
            index = int(tree.canvasy(event.y)) // row_height
            if index >= len(visible_rows):
                return
            group_index, child_index, _, depth = visible_rows[index]
            if event.x >= tree.winfo_width() - 30:
                self.toggle_scene_visibility(group_index, child_index)
            elif child_index is None and event.x <= 20 + depth * 20:
                if group_index in expanded:
                    expanded.remove(group_index)
                else:
                    expanded.add(group_index)
            elif child_index is not None:
                self.activate_scene_object(child_index)
            else:
                self.select_scene_group(group_index)
            if event.x < tree.winfo_width() - 30 and not (child_index is None and event.x <= 20 + depth * 20):
                drag_source = ('group', group_index) if child_index is None else ('object', child_index)
                drag_start = (event.x, event.y)
            redraw()

        def focus_row(event):
            index = int(tree.canvasy(event.y)) // row_height
            if 0 <= index < len(visible_rows):
                group, child, _, depth = visible_rows[index]
                if event.x >= tree.winfo_width() - 30 or event.x <= 20 + depth * 20:
                    return 'break'
                if child is None:
                    self.select_scene_group(group)
                else:
                    self.activate_scene_object(child)
                self.focus_scene_selection()
            return 'break'

        def drag_row(event):
            nonlocal drag_target
            if drag_source is None or abs(event.x - drag_start[0]) + abs(event.y - drag_start[1]) < 6:
                return
            index = int(tree.canvasy(event.y)) // row_height
            drag_target = visible_rows[index][0] if 0 <= index < len(visible_rows) else None
            redraw()

        def drop_row(event):
            nonlocal drag_source, drag_start, drag_target
            if drag_source is not None and abs(event.x - drag_start[0]) + abs(event.y - drag_start[1]) >= 6:
                index = int(tree.canvasy(event.y)) // row_height
                target = visible_rows[index][0] if 0 <= index < len(visible_rows) else None
                self.reparent_scene_node(drag_source, target)
            drag_source = drag_start = drag_target = None
            redraw()

        menu = tk.Menu(tree, tearoff=False)
        def context_menu(event):
            tree.focus_set()
            index = int(tree.canvasy(event.y)) // row_height
            if index < len(visible_rows):
                group, child, _, _ = visible_rows[index]
                if child is None:
                    self.select_scene_group(group)
                else:
                    self.activate_scene_object(child)
            else:
                group = self.selected_group if self.selected_group is not None else (
                    self.scene_objects[self.active_object]['group'] if self.active_object is not None else None)
            menu.delete(0, 'end')
            def create():
                self.create_scene_object(group)
                redraw()
            menu.add_command(label='Создать объект', command=create)
            menu.add_command(label='Создать группу', command=lambda: self.create_scene_group(group))
            menu.add_separator()
            state = 'normal' if self.hierarchy_selection() is not None else 'disabled'
            menu.add_command(label='Переименовать', accelerator='F2', command=start_rename, state=state)
            menu.add_command(label='Дублировать', accelerator='Ctrl+D', command=self.duplicate_scene_node, state=state)
            menu.add_command(label='Удалить', accelerator='Delete', command=self.delete_scene_node, state=state)
            menu.add_separator()
            menu.add_command(label='Копировать', accelerator='Ctrl+C', command=self.copy_scene_node, state=state)
            menu.add_command(label='Вставить', accelerator='Ctrl+V', command=self.paste_scene_node,
                             state='normal' if getattr(self.parent, 'scene_clipboard', None) else 'disabled')
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()

        tree.bind('<Configure>', redraw)
        tree.bind('<Button-1>', select_row)
        tree.bind('<Double-Button-1>', focus_row)
        tree.bind('<B1-Motion>', drag_row)
        tree.bind('<ButtonRelease-1>', drop_row)
        tree.bind('<Button-3>', context_menu)
        tree.bind('<MouseWheel>', lambda e: tree.yview_scroll(-1 if e.delta > 0 else 1, 'units'))
        tree.bind('<Button-4>', lambda e: tree.yview_scroll(-1, 'units'))
        tree.bind('<Button-5>', lambda e: tree.yview_scroll(1, 'units'))
        self.redraw_hierarchy = redraw
        self.rename_scene_node = start_rename
        self.hierarchy_tree = tree
        return panel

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
                       offset=self.world_offset)

    def activate_scene_object(self, index):
        self.selected_group = None
        if index == self.active_object:
            self.redraw_hierarchy()
            return
        self.cancel_camera_focus()
        old_offset = self.world_offset
        self.store_scene_object()
        obj = self.scene_objects[index]
        self.active_object = index
        self.size, self.voxels = obj['size'], obj['voxels']
        self.world_offset = obj['offset']

        self.selection.clear()
        self.selected_cell = None
        self.pointer = None
        self.layer.set('Все')
        self.target = tuple(self.target[i] + old_offset[i] - self.world_offset[i] for i in range(3))
        self.invalidate_model()
        self.redraw_hierarchy()

    def create_scene_object(self, group):
        self.record_scene_history()
        if group is None:
            group = self.add_scene_group('Окружение')
        self.expanded_groups.add(group)
        self.store_scene_object()
        x = max((obj['offset'][0] + obj['size'][0]
                 for obj in self.scene_objects), default=-1) + 1
        voxels = VoxelMap()
        voxels[0, 0, 0] = self.edit_color
        self.group_visibility[group] = True
        self.scene_objects.append(dict(name=f'Объект {len(self.scene_objects) + 1}',
                                       group=group, size=(1, 1, 1), voxels=voxels,
                                       offset=(x, 0, 0), undo=[], redo=[]))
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
        self.selection.clear()
        self.selected_cell = None
        self.pointer = None
        self.redraw_hierarchy()
        self.schedule_draw()

    def hierarchy_selection(self):
        if self.selected_group is not None:
            return ('group', self.selected_group)
        if self.active_object is not None:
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
            objects = [self.scene_objects[index]]
            name = objects[0]['name']
            visible = objects[0].get('visible', True)
        copies = [deepcopy({k: v for k, v in obj.items() if k not in ('undo', 'redo')})
                  for obj in objects]
        groups = [] if kind == 'object' else [(g, self.group_names[g], self.group_visibility[g], self.group_parents[g]) for g in sorted(descendants)]
        return dict(kind=kind, name=name, visible=visible, objects=copies, groups=groups,
                    root=index if kind == 'group' else None)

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
        self.record_scene_history()
        self.store_scene_object()
        objects = deepcopy(snapshot['objects'])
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
            group = (selection[1] if selection and selection[0] == 'group' else
                     self.scene_objects[selection[1]]['group'] if selection else
                     self.add_scene_group('Окружение'))
        for obj in objects:
            obj.update(group=mapping[obj['group']] if snapshot['kind'] == 'group' else group,
                       undo=[], redo=[])
            if snapshot['kind'] == 'object':
                obj['name'] += ' — копия'
            self.scene_objects.append(obj)
        self.expanded_groups.add(group)
        if snapshot['kind'] == 'group':
            self.select_scene_group(group)
        elif objects:
            self.activate_scene_object(len(self.scene_objects) - 1)
        self.scene_structure_changed()

    def delete_scene_node(self):
        selection = self.hierarchy_selection()
        if selection is None:
            return
        kind, index = selection
        if not messagebox.askyesno('Иерархия', 'Удалить выбранный элемент?', parent=self):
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
            del self.scene_objects[index]
        self.active_object = None
        self.selected_group = None
        remaining = next((i for i, obj in enumerate(self.scene_objects) if obj is active), None)
        if self.scene_objects:
            self.activate_scene_object(remaining if remaining is not None else 0)
        else:
            self.size = (1, 1, 1)
            self.voxels = VoxelMap()
            self.world_offset = (0, 0, 0)
            self.reset_view()
        self.scene_structure_changed()

    def scene_structure_changed(self):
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

    def is_edit_mode(self):
        return self.scene_mode.get() == 'Режим редактирования'

    def toggle_scene_mode(self):
        self.scene_mode.set('Обычный режим' if self.is_edit_mode() else 'Режим редактирования')
        self.selection.clear()
        self.selected_cell = None
        self.pointer = None
        self.stroke_active = False
        self.object_drag = None
        self.update_scene_mode_tools()
        self.invalidate_model()
        return 'break'

    def update_scene_mode_tools(self):
        self.move_button.pack_forget()
        self.orbit_button.pack_forget()
        self.template_label.pack_forget()
        for button in self.tool_buttons.values():
            button.pack_forget()
        if self.is_edit_mode():
            for button in self.tool_buttons.values():
                button.pack(pady=1)
            self.orbit_button.pack(fill='x', pady=1)
        else:
            self.move_button.pack(pady=1)
            self.move_button.set_active(True)

    def cancel_camera_focus(self):
        if self._focus_job is not None:
            self.after_cancel(self._focus_job)
            self._focus_job = None

    def scene_selection_bounds(self):
        self.store_scene_object()
        objects = [self.scene_objects[i] for i in self.selected_scene_indices()]
        if not objects:
            return None
        low = tuple(min(obj['offset'][i] for obj in objects) for i in range(3))
        high = tuple(max(obj['offset'][i] + obj['size'][i] for obj in objects)
                     for i in range(3))
        return low, high

    def focus_scene_selection(self):
        bounds = self.scene_selection_bounds()
        if bounds is None:
            return
        self.cancel_camera_focus()
        low, high = bounds
        end = tuple((low[i]+high[i])/2-self.world_offset[i] for i in range(3))
        distance = max(1, math.sqrt(sum((high[i]-low[i])**2 for i in range(3)))/2)*2.8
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

    def draw_move_axes(self, project, in_front, quality):
        self.canvas.delete('move_axes')
        self._move_axes = []
        if self.is_edit_mode():
            return
        bounds = self.scene_selection_bounds()
        if bounds is None or not any(self.object_is_visible(i) for i in self.selected_scene_indices()):
            return
        low, high = bounds
        center = tuple((low[i]+high[i])/2-self.world_offset[i]-self.size[i]/2 for i in range(3))
        if not in_front((center,)):
            return
        start = tuple(v/quality for v in project(center))
        for axis, color, label in ((0, '#f05252', 'X'), (1, '#66c65b', 'Y'), (2, '#4b9dff', 'Z')):
            point = tuple(center[i]+(1 if i == axis else 0) for i in range(3))
            if not in_front((point,)):
                continue
            end = tuple(v/quality for v in project(point))
            dx, dy = end[0]-start[0], end[1]-start[1]
            pixels = math.hypot(dx, dy)
            if pixels < 0.1:
                continue
            ux, uy = dx/pixels, dy/pixels
            tip = (start[0]+ux*76, start[1]+uy*76)
            self.canvas.create_line(*start, *tip, fill=color, width=3,
                                    arrow='last', arrowshape=(11, 14, 5), tags='move_axes')
            self.canvas.create_text(tip[0]+ux*12, tip[1]+uy*12, text=label,
                                    fill=color, font=('Segoe UI Semibold', 10), tags='move_axes')
            self._move_axes.append((axis, start, tip, ux, uy, pixels))
        self.canvas.tag_raise('move_axes')

    def begin_axis_drag(self, x, y):
        candidates = []
        for axis, start, tip, ux, uy, pixels in self._move_axes:
            along = (x-start[0])*ux+(y-start[1])*uy
            perpendicular = abs((x-start[0])*uy-(y-start[1])*ux)
            if 10 <= along <= 90 and perpendicular <= 9:
                candidates.append((perpendicular, axis, ux, uy, pixels))
        if not candidates:
            return None
        _, axis, ux, uy, pixels = min(candidates)
        return axis, x, y, ux, uy, pixels, 0

    def selected_scene_indices(self):
        if self.selected_group is not None:
            groups = self.group_descendants(self.selected_group)
            return [i for i, obj in enumerate(self.scene_objects) if obj['group'] in groups]
        return [] if self.active_object is None else [self.active_object]

    def move_scene_selection(self, delta):
        self.cancel_camera_focus()
        self.store_scene_object()
        indices = self.selected_scene_indices()
        if not indices:
            return
        if not any(delta):
            return
        if self.object_drag is None or not self._drag_history_recorded:
            self.record_scene_history()
            self._drag_history_recorded = self.object_drag is not None
        for index in indices:
            obj = self.scene_objects[index]
            obj['offset'] = tuple(obj['offset'][i] + delta[i] for i in range(3))
        if self.active_object in indices:
            self.world_offset = self.scene_objects[self.active_object]['offset']
            self.target = tuple(self.target[i] - delta[i] for i in range(3))
        self.scene_structure_changed()

    def rotate_scene_selection(self):
        self.store_scene_object()
        indices = self.selected_scene_indices()
        if not indices:
            return
        self.record_scene_history()
        origin = self.scene_objects[indices[0]]['offset']
        for index in indices:
            obj = self.scene_objects[index]
            w, d, h = obj['size']
            rotated = VoxelMap()
            for (x, y, z), color in obj['voxels'].items():
                cell = (d - 1 - y, x, z)
                rotated[cell] = color
                if (x, y, z) in obj['voxels'].heights:
                    rotated.heights[cell] = obj['voxels'].heights[x, y, z]
            x, y, z = obj['offset']
            obj.update(size=(d, w, h), voxels=rotated,
                       offset=(origin[0] - (y - origin[1]) - d + 1,
                               origin[1] + x - origin[0], z), undo=[], redo=[])
        if self.active_object is not None:
            obj = self.scene_objects[self.active_object]
            old_offset = self.world_offset
            self.size, self.voxels, self.world_offset = obj['size'], obj['voxels'], obj['offset']
            self.target = tuple(self.target[i]+old_offset[i]-self.world_offset[i] for i in range(3))

        self.scene_structure_changed()

    def pick_scene_object(self, x, y):
        if self._render_camera is None:
            return None
        self.store_scene_object()
        camera, right, down, view, focal, cw, ch, layer, px, py, ortho = self._render_camera
        scale = focal if ortho is None else ortho
        dx, dy = (x-cw/2-px)/scale, (y-ch/2-py)/scale
        screen = tuple(dx*right[i]+dy*down[i] for i in range(3))
        origin = tuple(camera[i]+self.size[i]/2+self.world_offset[i] for i in range(3))
        if ortho is not None:
            origin = tuple(origin[i]+screen[i] for i in range(3))
        direction = tuple(-view[i]+(screen[i] if ortho is None else 0) for i in range(3))
        candidates = []
        for index, obj in enumerate(self.scene_objects):
            if not self.object_is_visible(index):
                continue
            local = tuple(origin[i]-obj['offset'][i] for i in range(3))
            hit = pick_voxel(obj['voxels'], local, direction, obj['size'])
            if hit:
                cell, normal = hit
                axis = next(i for i, value in enumerate(normal) if value)
                edge = cell[axis] + (obj['voxels'].heights.get(cell, 4)/4 if axis == 2 and normal[axis] > 0 else int(normal[axis] > 0))
                distance = (edge-local[axis])/direction[axis] if direction[axis] else float('inf')
                candidates.append((distance, index))
        return min(candidates)[1] if candidates else None

    def scene_geometry(self):
        self.store_scene_object()
        result = VoxelMap()
        for obj in self.scene_objects:
            for cell, color in obj['voxels'].items():
                position = tuple(cell[i] + obj['offset'][i] for i in range(3))
                result[position] = color
                result.heights.pop(position, None)
                if cell in obj['voxels'].heights:
                    result.heights[position] = obj['voxels'].heights[cell]
        return result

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
                    self.move_scene_selection(moves[key])
                elif key == 'r':
                    self.rotate_scene_selection()
                return 'break'
        if e.state & 4:
            actions={'a':self.select_all,'z':lambda:self.history(bool(e.state&1)),'y':lambda:self.history(True),'c':self.copy_voxel,'x':self.cut_voxels,'v':self.paste_voxel,'s':lambda:self.save(bool(e.state&1)),
                     'o':self.parent.load_file,'n':self.parent.open_voxel_mode,'w':self.parent.close_tab}
            if key in actions:
                actions[key]()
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

    def confirm(self):
        if not self.dirty and not self.parent.sketch_is_dirty(str(self)):
            return True
        ans=messagebox.askyesnocancel('3D','Сохранить изменения JSON?',parent=self)
        return False if ans is None else self.save() if ans else True

    def destroy(self):
        self.cancel_camera_focus()
        if self._pending_draw is not None:
            self.after_cancel(self._pending_draw)
            self._pending_draw=None
        super().destroy()

    def dispose(self):
        self.inspector.destroy()
        self.layer_card.destroy()
        self.destroy()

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
        self.scene_objects = objects
        self.active_object = 0 if objects else None
        obj = objects[0] if objects else dict(size=(1, 1, 1), voxels=VoxelMap(),
                                               offset=(0, 0, 0), undo=[], redo=[])
        self.size, self.voxels = obj['size'], obj['voxels']

        self.dirty=False
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.world_offset=obj['offset']
        self.redraw_hierarchy()
        self.selected_cell=None
        self.selection.clear()
        self.pointer=None
        self.layer.set('Все')
        self.reset_view()
        self.invalidate_model()

    def invalidate_model(self):
        self._faces=None
        self._render_camera=None
        self._scene_cache=None
        self._ghost_cache=None
        self._hover_key=None
        self.layers.configure(values=['Все']+[str(i) for i in range(self.size[2])])
        if self.layer.get() not in self.layers['values']:
            self.layer.set('Все')
        self.refresh_palette()
        self.schedule_draw()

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

    def move_view(self,dx,dy):
        self.cancel_camera_focus()
        a, b = math.cos(self.angle), math.sin(self.angle)
        s, t = math.sin(self.elevation), math.cos(self.elevation)
        right, down = (a, -b, 0), (s*b, s*a, -t)
        focal = max(1, min(self.canvas.winfo_width(), self.canvas.winfo_height())) * 1.18 * self.zoom
        scale = self.camera_distance / focal
        self.target = tuple(self.target[i] - scale * (dx*right[i] + dy*down[i]) for i in range(3))
        self.schedule_draw()

    def limit_camera(self):
        # The camera is shared by the scene, not bounded by the active model.
        self.camera_distance = max(0.1, self.camera_distance)

    def reset_view(self):
        self.cancel_camera_focus()
        self._axis_view = None
        self.pan_x=self.pan_y=0
        self.angle,self.elevation,self.zoom=0.65,0.55,1.0
        self.target=tuple(n/2 for n in self.size)
        self.camera_distance=max(1,math.sqrt(sum(n*n for n in self.size))/2)*2.8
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

    def left_press(self,e):
        self.cancel_camera_focus()
        if not self.is_edit_mode():
            self._drag_history_recorded = False
            self.object_drag = self.begin_axis_drag(e.x, e.y)
            if self.object_drag is None:
                hit = self.pick_scene_object(e.x, e.y)
                if hit is not None:
                    self.activate_scene_object(hit)
            return
        tool=self.edit_tool.get()
        if tool=='pan':
            self._panning=True
            self.last=(e.x,e.y)
            self._dragging=True
        elif tool=='orbit':
            self.start_drag(e)
        elif tool=='select':
            self.begin_selection(e)
        else:
            self.stroke_seen.clear()
            self._stroke_recorded=False
            self.stroke_active=tool in ('1','0.75','0.5','0.25','erase','paint')
            self.edit_3d(e)

    def left_motion(self,e):
        if not self.is_edit_mode():
            if self.object_drag is not None:
                axis, x, y, ux, uy, pixels, applied = self.object_drag
                total = round(((e.x-x)*ux + (e.y-y)*uy) / pixels)
                if total != applied:
                    delta = tuple(total-applied if i == axis else 0 for i in range(3))
                    self.move_scene_selection(delta)
                    self.object_drag = (axis, x, y, ux, uy, pixels, total)
            return
        if self._panning:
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
            self.object_drag = None
            return
        if self.selection_stroke:
            self.continue_selection(e)
            self.selection_stroke=False
            self.area_start=self.area_end=None
            self.schedule_draw()
        self.stroke_active=False
        self._stroke_recorded=False
        self.stroke_seen.clear()
        if self._panning or self.edit_tool.get()=='orbit':
            self._panning=False
            self.end_drag(e)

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
        self.selected_cell=next(iter(self.selection),None)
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
        self.selected_cell=next(iter(self.selection),None)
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

    def choose_edit_color(self):
        _,color=colorchooser.askcolor(color=self.edit_color,parent=self)
        if color:
            self.set_color(color)
            if color not in self.library['colors']:
                self.library['colors'].append(color)
                self.save_library()
            self.refresh_palette()

    def show_pencil_menu(self):
        self.select_edit_tool(self.pencil_height)
        button=self.tool_buttons['pencil']
        self.pencil_menu.tk_popup(button.winfo_rootx()+button.winfo_width(),button.winfo_rooty())

    def choose_height(self,height):
        self.pencil_height=height
        self.select_edit_tool(height)

    def select_edit_tool(self,value):
        self.edit_tool.set(value)
        if self.parent.active_voxel is self:
            self.parent.refresh_sketch_tool()
        self._hover_key=None
        self.schedule_draw()
        if value!='template':
            self.template_label.pack_forget()
        active='pencil' if value in ('1','0.75','0.5','0.25') else value
        for key,button in self.tool_buttons.items():
            button.set_active(key==active)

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
        self.clear_selection()
        self.select_edit_tool(self.pencil_height)
        return 'break'

    def pointer_motion(self,e):
        self.pointer=(e.x,e.y)
        if self._dragging:
            return
        hit=self.hit_at(e.x,e.y)
        if hit!=self._hover_key:
            self._hover_key=hit
            self.schedule_draw()

    def clear_pointer(self):
        self.pointer=None
        self._hover_key=None
        self.schedule_draw()

    def hit_at(self,x,y):
        if self.selected_group is not None or not self.object_is_visible(self.active_object) or self._dragging or self._render_camera is None:
            return None
        camera,right,down,view,focal,cw,ch,shown_layer,px,py,ortho_scale=self._render_camera
        if shown_layer!=self.layer.get():
            return None
        origin=tuple(camera[i]+self.size[i]/2 for i in range(3))
        scale = focal if ortho_scale is None else ortho_scale
        dx=(x-cw/2-px)/scale
        dy=(y-ch/2-py)/scale
        offset=tuple(dx*right[i]+dy*down[i] for i in range(3))
        if ortho_scale is None:
            direction=tuple(-view[i]+offset[i] for i in range(3))
        else:
            origin=tuple(origin[i]+offset[i] for i in range(3))
            direction=tuple(-component for component in view)
        vox=self.voxels if shown_layer=='Все' else self.voxels.layer(int(shown_layer))
        return pick_voxel(vox,origin,direction,self.size)

    def keyboard_hit(self):
        pointer=getattr(self,'pointer',None)
        if pointer is not None:
            return self.hit_at(*pointer)
        return None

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
        self.status.set(f'Скопировано вокселей: {len(selected)}')
        return True

    def cut_voxels(self):
        if self.selection and self.copy_voxel():
            self.delete_voxels()

    def delete_voxels(self):
        if self.selection:
            remaining = select_voxels(self.voxels, self.voxels.keys() - self.selection)
            self.commit_edit(normalize_with_shift(remaining))

    def paste_voxel(self):
        clipboard = self.parent.voxel_clipboard
        if clipboard is None:
            self.status.set('Сначала скопируйте или вырежьте воксели')
            return
        cell, normal = self.keyboard_hit() or ((self.size[0]-1 if self.voxels else -1, 0, 0), (1, 0, 0))
        try:
            self.commit_edit(paste_voxels(self.voxels, cell, normal, *clipboard))
        except ValueError as exc:
            self.status.set(str(exc))

    def edit_3d(self,e):
        self.pointer=(e.x,e.y)
        hit=self.hit_at(e.x,e.y)
        if not hit:
            tool = self.edit_tool.get()
            if not self.voxels and tool in ('1', '0.75', '0.5', '0.25'):
                voxels = VoxelMap()
                cell = (0, 0, 0)
                voxels[cell] = self.edit_color
                if tool != '1':
                    voxels.heights[cell] = int(float(tool) * 4)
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
        if self.stroke_active:
            cell,normal=hit
            world=tuple(cell[i]+self.world_offset[i] for i in range(3))
            key=world
            if key in self.stroke_seen:
                return
            self.stroke_seen.add(key)
            tool=self.edit_tool.get()
            if tool not in ('erase','paint'):
                self.stroke_seen.add(tuple(world[i]+normal[i] for i in range(3)))
        self.apply_at(hit,self.edit_tool.get(),self.edit_color)

    def apply_at(self,hit,tool,color):
        cell,normal=hit
        try:
            result=apply_model_tool(self.voxels,cell,normal,tool,color,with_shift=True)
        except ValueError as exc:
            messagebox.showerror('3D',str(exc),parent=self)
            return
        if result is None:
            if tool=='erase' and len(self.voxels)==1:
                self.status.set('Нельзя удалить последний воксель')
            return
        self.commit_edit(result)

    def commit_edit(self,result):
        if not self.is_edit_mode():
            return
        if self.selected_group is not None or not self.object_is_visible(self.active_object):
            self.status.set('Сначала выберите видимый объект')
            return
        if not result[1]:
            self.status.set('Нельзя удалить последний воксель объекта')
            return
        if not self.stroke_active or not self._stroke_recorded:
            self.record_scene_history()
            self._stroke_recorded = self.stroke_active
        self.size,self.voxels,shift=result
        self.world_offset=tuple(self.world_offset[i]+shift[i] for i in range(3))
        self.target=tuple(self.target[i]-shift[i] for i in range(3))
        self.limit_camera()
        self.selected_cell=None
        self.selection.clear()
        self.dirty=True
        self.parent.voxel_title(self)
        self.layer.set('Все')
        self.invalidate_model()

    def scene_snapshot(self):
        self.store_scene_object()
        # Geometry is copy-on-write in voxel_edit; copy scene records, not every cell.
        objects = [{k: v for k, v in obj.items() if k not in ('undo', 'redo')}
                   for obj in self.scene_objects]
        return (objects, tuple(self.group_names), tuple(self.group_parents),
                tuple(self.group_visibility), self.active_object, self.selected_group)

    def record_scene_history(self):
        record(self.undo_stack, self.redo_stack, self.scene_snapshot())

    def restore_scene_snapshot(self, snapshot):
        objects, names, parents, visibility, active, selected = snapshot
        old_offset = self.world_offset
        self.scene_objects = [dict(obj) for obj in objects]
        self.group_names, self.group_parents = list(names), list(parents)
        self.group_visibility = list(visibility)
        self.expanded_groups.intersection_update(range(len(names)))
        self.active_object, self.selected_group = active, selected
        if active is not None:
            obj = self.scene_objects[active]
            self.size, self.voxels, self.world_offset = obj['size'], obj['voxels'], obj['offset']
        else:
            self.size, self.voxels, self.world_offset = (1, 1, 1), VoxelMap(), (0, 0, 0)
        self.target = tuple(self.target[i] + old_offset[i] - self.world_offset[i] for i in range(3))
        self.layer.set('Все')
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

    def load_library(self):
        return self.parent.resource_library.for_mode('3D')

    def save_library(self):
        try:
            self.parent.resource_library.save()
        except OSError as exc:
            messagebox.showerror('Библиотека',str(exc),parent=self)

    def set_color(self,color):
        self.edit_color=color

    def palette_select(self,color):
        if color[3]!=255:
            return
        self.set_color(color_hex(color).lower())
        self.refresh_palette()

    def palette_delete(self,color):
        value=color_hex(color).lower()
        if value in self.voxels.values():
            messagebox.showinfo('Палитра','Цвет используется в модели',parent=self)
            return
        self.library['colors']=[c for c in self.library['colors'] if c.lower()!=value]
        self.save_library()
        self.refresh_palette()

    def palette_edit(self,source,target):
        if target[3]!=255:
            self.refresh_palette()
            return
        # Hex edits create a reusable color rather than recoloring existing voxels.
        value=color_hex(target).lower()
        if value not in self.library['colors']:
            self.library['colors'].append(value)
            self.save_library()
        self.set_color(value)
        self.refresh_palette()

    def refresh_palette(self):
        colors=list(dict.fromkeys(self.library['colors']+sorted(set(self.voxels.values()))+[self.edit_color]))
        rgba=[parse_hex_color(c) for c in colors]
        document=SimpleNamespace(palette={i:c for i,c in enumerate(rgba) if c and c[3]==255})
        if self.parent.active_voxel is self:
            self.parent.palette_panel.update_colors(document,parse_hex_color(self.edit_color))

    def configure_grid(self):
        step=simpledialog.askinteger('Сетка','Шаг сетки (вокселей)',initialvalue=self.grid_step.get(),minvalue=1,maxvalue=128,parent=self)
        if step is None:
            return
        plane=simpledialog.askstring('Сетка','Плоскость: XY, XZ или YZ',initialvalue=self.grid_plane.get(),parent=self)
        if plane is None or plane.upper() not in ('XY','XZ','YZ'):
            return
        _,color=colorchooser.askcolor(color=self.grid_color,parent=self)
        self.grid_step.set(step)
        self.grid_plane.set(plane.upper())
        if color:
            self.grid_color=color
            self.grid_swatch.configure(background=color)
        self.grid_enabled.set(True)
        self.schedule_draw()

    def draw_grid(self, painter, project, view, camera):
        axes={'XY':(0,1,2),'XZ':(0,2,1),'YZ':(1,2,0)}
        a,b,_=axes[self.grid_plane.get()]
        step=self.grid_step.get()
        # Anchor the grid to world coordinates, not to the active object's bounds.
        world_target = tuple(self.target[i] + self.world_offset[i] for i in range(3))
        radius = max(24 * step, self.camera_distance / self.zoom * 5)
        grid_step = step * max(1, math.ceil(radius / (150 * step)))
        low = [math.floor((world_target[i] - radius) / grid_step) * grid_step for i in range(3)]
        high = [math.ceil((world_target[i] + radius) / grid_step) * grid_step for i in range(3)]
        # Clip at the near plane before perspective projection.
        near = max(0.1, self.camera_distance * 0.25)
        for axis,other in ((a,b),(b,a)):
            for k in range(low[axis], high[axis] + 1, grid_step):
                p=[0,0,0]
                q=[0,0,0]
                p[axis]=q[axis]=k
                p[other], q[other] = low[other], high[other]
                points = [tuple(v[i] - self.world_offset[i] - self.size[i] / 2
                                for i in range(3)) for v in (p,q)]
                if self._axis_view is not None:
                    painter.line([project(point) for point in points], fill=self.grid_color, width=1)
                    continue
                depths = [sum((camera[i] - point[i]) * view[i] for i in range(3)) for point in points]
                if max(depths) < near:
                    continue
                for index, depth in enumerate(depths):
                    if depth < near:
                        amount = (near - depth) / (depths[1 - index] - depth)
                        start, end = points[index], points[1 - index]
                        points[index] = tuple(x + (y - x) * amount for x,y in zip(start,end))
                painter.line([project(point) for point in points], fill=self.grid_color, width=1)

    def draw_axes(self, height, right, down):
        self.canvas.delete('axes')
        x, y, length = 53, height - 49, 31
        for axis, (label, color) in enumerate((('X', '#ff545e'), ('Y', '#79da63'), ('Z', '#62a9ff'))):
            dx, dy = right[axis] * length, down[axis] * length
            self.canvas.create_line(x, y, x + dx, y + dy, fill=color, arrow='last',
                                    arrowshape=(6, 7, 2), width=2, tags='axes')
            self.canvas.create_text(x + dx * 1.35, y + dy * 1.35, text=label, fill=color,
                                    font=('Segoe UI Semibold', 10), tags='axes')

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

    def clear_selection(self):
        self.selection.clear()
        self.selected_cell=None
        self.schedule_draw()

    def create_template(self):
        dialog=tk.Toplevel(self)
        dialog.title('Сохранить шаблон')
        dialog.transient(self.winfo_toplevel())
        dialog.resizable(False,False)
        form=ttk.Frame(dialog,padding=20)
        form.pack(fill='both',expand=True)
        ttk.Label(form,text='Сохранение шаблона',style='Section.TLabel').pack(anchor='w',pady=(0,12))
        ttk.Label(form,text=f'Выбрано вокселей: {len(self.selection)}').pack(anchor='w')
        group=tk.StringVar(master=dialog)
        name=tk.StringVar(master=dialog)
        ttk.Label(form,text='Группа — новая или существующая').pack(anchor='w',pady=(12,3))
        groups=ttk.Combobox(form,textvariable=group,values=sorted(self.library['templates']),width=34)
        groups.pack(fill='x')
        ttk.Label(form,text='Название — новое или существующее').pack(anchor='w',pady=(12,3))
        names=ttk.Combobox(form,textvariable=name,width=34)
        names.pack(fill='x')
        def update_names(*args):
            names.configure(values=sorted(self.library['templates'].get(group.get().strip(),{})))
        group.trace_add('write',update_names)
        def save():
            g,n=group.get().strip(),name.get().strip()
            if not g or not n:
                messagebox.showwarning('Шаблон','Укажите группу и название',parent=dialog)
                return
            items=self.library['templates'].setdefault(g,{})
            if n in items and not messagebox.askyesno('Шаблон','Заменить существующий шаблон?',parent=dialog):
                return
            items[n]=make_template(self.voxels,self.selection)
            self.save_library()
            self.status.set('Шаблон сохранён: '+g+' / '+n)
            dialog.destroy()
        footer=ttk.Frame(form)
        footer.pack(fill='x',pady=(18,0))
        ttk.Button(footer,text='Отмена',command=dialog.destroy).pack(side='right')
        ttk.Button(footer,text='Сохранить',style='Accent.TButton',command=save).pack(side='right',padx=6)
        dialog.grab_set()
        groups.focus_set()

    def show_templates(self, anchor=None):
        menu=tk.Menu(self,tearoff=False)
        for group,templates in sorted(self.library['templates'].items()):
            submenu=tk.Menu(menu,tearoff=False)
            for name,template in sorted(templates.items()):
                submenu.add_command(label=name,command=lambda t=template,n=name:self.choose_template(t,n))
            menu.add_cascade(label=group,menu=submenu)
        if not self.library['templates']:
            menu.add_command(label='Нет шаблонов',state='disabled')
        if anchor is None:
            menu.tk_popup(self.template_button.winfo_rootx()+self.template_button.winfo_width(),
                          self.template_button.winfo_rooty())
        else:
            menu.tk_popup(anchor.winfo_rootx(), anchor.winfo_rooty()+anchor.winfo_height())

    def choose_template(self,template,name):
        try:
            self.template_voxels=parse_voxels(json.dumps(template))
        except ValueError as exc:
            messagebox.showerror('Шаблон',str(exc),parent=self)
            return
        self.active_template=template
        self._ghost_cache=None
        self.select_edit_tool('template')
        self.template_label.configure(text=name)
        self.template_label.pack()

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
        self.zoom=max(0.15,min(8,self.zoom*factor))
        self.limit_camera()
        self.schedule_draw()

    def set_zoom(self, slider_value):
        self.scale(math.exp(float(slider_value)) / self.zoom)

    def schedule_draw(self):
        # Coalesce bursts of mouse and resize events; render latest camera only.
        if self._pending_draw is None:
            self._pending_draw = self.after(16,self.draw)

    def mesh(self):
        layer=self.layer.get()
        if self._faces is not None and self._face_layer==layer:
            return self._faces
        w,d,h=self.size
        vox=self.voxels if layer=='Все' else self.voxels.layer(int(layer))
        if not self.object_is_visible(self.active_object):
            vox = VoxelMap()
        # Merge adjacent coplanar faces of the same color into rectangles.
        planes={}
        for normal,pts,color in surface_faces(vox):
            axis=next(i for i,v in enumerate(normal) if v)
            u,v=[i for i in range(3) if i!=axis]
            plane=pts[0][axis]
            key=(axis,normal[axis],plane,color)
            # Integer quarter-grid for vertical spans; horizontal axes stay unit-sized.
            su,sv=4 if u==2 else 1,4 if v==2 else 1
            lo_u,hi_u=int(min(p[u] for p in pts)*su),int(max(p[u] for p in pts)*su)
            lo_v,hi_v=int(min(p[v] for p in pts)*sv),int(max(p[v] for p in pts)*sv)
            planes.setdefault(key,set()).update((i,j) for i in range(lo_u,hi_u) for j in range(lo_v,hi_v))
        faces=[]
        for (axis,sign,plane,color), cells in planes.items():
            u,v=[i for i in range(3) if i!=axis]
            su,sv=4 if u==2 else 1,4 if v==2 else 1
            shade=0.98 if axis==2 else 0.78 if axis==0 else 0.60
            fill=tuple(int(int(color[i:i+2],16)*shade) for i in (1,3,5))
            while cells:
                a,b=min(cells,key=lambda p:(p[1],p[0]))
                width=1
                while (a+width,b) in cells:
                    width+=1
                height=1
                while all((a+i,b+height) in cells for i in range(width)):
                    height+=1
                for j in range(height):
                    for i in range(width):
                        cells.remove((a+i,b+j))
                corners=[]
                for x,y in ((a,b),(a+width,b),(a+width,b+height),(a,b+height)):
                    p=[0,0,0]
                    p[axis],p[u],p[v]=plane,x/su,y/sv
                    corners.append((p[0]-w/2,p[1]-d/2,p[2]-h/2))
                center=tuple(sum(p[i] for p in corners)/4 for i in range(3))
                faces.append((axis,sign,tuple(corners),center,fill))
        self.store_scene_object()
        for index, obj in enumerate(self.scene_objects):
            if index == self.active_object or not self.object_is_visible(index):
                continue
            offset = tuple(obj['offset'][i] - self.world_offset[i] for i in range(3))
            for normal, points, color in surface_faces(obj['voxels']):
                axis = next(i for i, value in enumerate(normal) if value)
                corners = tuple(tuple(p[i] + offset[i] - self.size[i] / 2
                                      for i in range(3)) for p in points)
                center = tuple(sum(p[i] for p in corners) / 4 for i in range(3))
                shade = 0.98 if axis == 2 else 0.78 if axis == 0 else 0.60
                fill = tuple(int(int(color[i:i+2], 16) * shade) for i in (1, 3, 5))
                faces.append((axis, normal[axis], corners, center, fill))
        self._faces=faces
        self._face_layer=layer
        self._voxel_count=len(vox)
        return faces

    def draw(self):
        self._pending_draw=None
        w,d,h=self.size
        cw,ch=self.canvas.winfo_width(),self.canvas.winfo_height()
        if cw<2 or ch<2:
            return
        faces=self.mesh()
        # Perspective orbit camera. Keep the camera outside the bounding sphere.
        a,b=math.cos(self.angle),math.sin(self.angle)
        s,t=math.sin(self.elevation),math.cos(self.elevation)
        vx,vy,vz=b*t,a*t,s
        distance=self.camera_distance
        focal=min(cw,ch)*1.18*self.zoom
        center_offset=tuple(self.target[i]-self.size[i]/2 for i in range(3))
        camera=tuple(center_offset[i]+(vx,vy,vz)[i]*distance for i in range(3))
        right, down, view = (a,-b,0), (s*b,s*a,-t), (vx,vy,vz)
        ortho_scale = focal/distance if self._axis_view is not None else None
        self._render_camera=(camera,right,down,view,focal,cw,ch,self.layer.get(),self.pan_x,self.pan_y,ortho_scale)
        quality=0.65 if self._dragging else 1.0
        iw,ih=max(1,int(cw*quality)),max(1,int(ch*quality))
        scene_key=(id(faces),cw,ch,self.angle,self.elevation,self.zoom,self.target,self.camera_distance,self.pan_x,self.pan_y,quality,self.grid_enabled.get(),self.grid_step.get(),self.grid_plane.get(),self.grid_color,ortho_scale)
        cached=self._scene_cache is not None and self._scene_cache[0]==scene_key
        image=(self._scene_cache[1].copy() if cached else
               ImageOps.colorize(Image.linear_gradient('L'), '#1c1f28', '#171a23').resize((iw, ih)))
        painter=ImageDraw.Draw(image)
        projected={}
        def project(p):
            if p not in projected:
                x,y,z=(p[i]-center_offset[i] for i in range(3))
                depth=x*vx+y*vy+z*vz
                k=ortho_scale if ortho_scale is not None else focal/max(0.01,distance-depth)
                projected[p]=((cw/2+self.pan_x+k*(a*x-b*y))*quality,
                              (ch/2+self.pan_y+k*(s*(b*x+a*y)-t*z))*quality)
            return projected[p]
        def toward_camera(axis, center):
            return view[axis] if ortho_scale is not None else camera[axis]-center[axis]

        def in_front(points):
            return ortho_scale is not None or all(
                sum((p[i]-camera[i])*view[i] for i in range(3)) < -0.01 for p in points)

        if not cached:
            if self.grid_enabled.get():
                background = image.copy()
                self.draw_grid(painter, project, (vx,vy,vz), camera)
                fade = Image.linear_gradient('L').point(
                    lambda value: max(0, 205 - value * 2)).resize((iw, ih))
                image = Image.composite(background, image, fade)
                painter = ImageDraw.Draw(image)
            visible=[]
            for axis,sign,pts,center,fill in faces:
                if sign*toward_camera(axis, center)<=1e-8 or not in_front(pts):
                    continue
                depth=center[0]*vx+center[1]*vy+center[2]*vz
                visible.append((depth,pts,fill))
            for _,pts,fill in sorted(visible,key=lambda f:f[0]):
                painter.polygon([project(p) for p in pts],fill=fill)
            self._scene_cache=(scene_key,image.copy())
        for selected in self.selection if self.object_is_visible(self.active_object) else ():
            if selected not in self.voxels or (self.layer.get()!='Все' and selected[2]!=int(self.layer.get())):
                continue
            x,y,z=selected
            height=self.voxels.heights.get(selected,4)/4
            vertices=[(x+i-w/2,y+j-d/2,z+k*height-h/2)
                      for i in (0,1) for j in (0,1) for k in (0,1)]
            for i in range(8):
                for bit in (1,2,4):
                    j=i^bit
                    if i<j:
                        painter.line([project(vertices[i]),project(vertices[j])],fill='#ffe16b',width=2)
        hit=None if self._dragging or not self.is_edit_mode() else self.keyboard_hit()
        self._hover_key=hit
        tool=self.edit_tool.get()
        hint=''
        if hit and tool not in ('pan','orbit'):
            cell,normal=hit
            if tool=='template' and self.template_voxels is not None:
                cache_key=(id(self.voxels),id(self.template_voxels),hit)
                if self._ghost_cache is None or self._ghost_cache[0]!=cache_key:
                    size,stamp=self.template_voxels
                    ghost=template_placement(cell,normal,size,stamp)
                    valid=placement_valid(self.voxels,ghost)
                    self._ghost_cache=(cache_key,valid,list(surface_faces(ghost)))
                _,valid,ghost_faces=self._ghost_cache
                overlay=image.copy()
                brush=ImageDraw.Draw(overlay)
                items=[]
                for n,pts,color in ghost_faces:
                    points=tuple(tuple(p[i]-self.size[i]/2 for i in range(3)) for p in pts)
                    center=tuple(sum(p[i] for p in points)/4 for i in range(3))
                    if sum(n[i]*toward_camera(i, center) for i in range(3))<=1e-8 or not in_front(points):
                        continue
                    shade=0.98 if n[2] else 0.78 if n[0] else 0.60
                    fill=tuple(int(int(color[i:i+2],16)*shade) for i in (1,3,5)) if valid else (225,72,72)
                    items.append((sum(center[i]*(vx,vy,vz)[i] for i in range(3)),points,fill))
                for _,points,fill in sorted(items,key=lambda f:f[0]):
                    brush.polygon([project(p) for p in points],fill=fill)
                image=Image.blend(image,overlay,0.48)
                hint=' | Шаблон: '+('ЛКМ — установить' if valid else 'пересечение или превышение размера')
            else:
                x,y,z=cell
                height=self.voxels.heights.get(cell,4)/4
                vertices=[(x+i-w/2,y+j-d/2,z+k*height-h/2)
                          for i in (0,1) for j in (0,1) for k in (0,1)]
                if in_front(vertices):
                    overlay=image.copy()
                    brush=ImageDraw.Draw(overlay)
                    for i in range(8):
                        for bit in (1,2,4):
                            j=i^bit
                            if i<j:
                                brush.line([project(vertices[i]),project(vertices[j])],fill='white',width=2)
                    image=Image.blend(image,overlay,0.35)
        if self.area_start is not None and self.area_end is not None:
            overlay=image.copy()
            brush=ImageDraw.Draw(overlay)
            x0,x1=sorted((self.area_start[0]*quality,self.area_end[0]*quality))
            y0,y1=sorted((self.area_start[1]*quality,self.area_end[1]*quality))
            brush.rectangle((x0,y0,x1,y1),fill='#537bcb',outline='#d0e0ff',width=2)
            image=Image.blend(image,overlay,0.22)
        if quality!=1:
            image=image.resize((cw,ch),Image.Resampling.NEAREST)
        self._image=ImageTk.PhotoImage(image,master=self.canvas)
        if not hasattr(self,'_image_item'):
            self._image_item=self.canvas.create_image(0,0,anchor='nw',image=self._image)
        else:
            self.canvas.itemconfigure(self._image_item,image=self._image)
        self.draw_axes(ch, right, down)
        self.draw_move_axes(project, in_front, quality)
        self.view_gizmo.draw(right, down, view)
        self.undo_button.state(['!disabled' if self.undo_stack else 'disabled'])
        self.redo_button.state(['!disabled' if self.redo_stack else 'disabled'])
        self.zoom_slider.set(math.log(self.zoom))
        self.zoom_percent.set(f'{self.zoom:.0%}')
        self.status.set(f'{w} × {d} × {h}   │   Вокселей: {self._voxel_count}   │   '
                        f'Выделено: {len(self.selection)}   │   ЛКМ: инструмент   │   '
                        'СКМ: перемещение   │   ПКМ: вращение   │   Колесо: масштаб' + hint)
