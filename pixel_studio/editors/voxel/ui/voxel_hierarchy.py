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

class HierarchyMixin:
    def build_hierarchy_panel(self, master):
        """Scene hierarchy with independent editable voxel objects."""
        panel = tk.Frame(master, bg=VIEW_BG, width=220, padx=6, pady=6)
        panel.pack_propagate(False)
        self.hierarchy_drag_handle = ttk.Label(panel, text='⠿  Иерархия', cursor='fleur', style='Muted.TLabel')
        self.hierarchy_drag_handle.pack(fill='x', pady=(0, 4))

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
        # The draggable title is the sole heading.

        # A borderless canvas gives explicit control over row spacing,
        # centered disclosure arrows and the thin orange selection outline.
        tree = tk.Canvas(panel, bg=VIEW_BG, bd=0, highlightthickness=0,
                         relief='flat', takefocus=False)
        tree.pack(fill='both', expand=True)
        expanded = set(getattr(self, 'expanded_groups', ()))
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
                        not is_group and self.selected_group is None and child_index in self.selected_objects):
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
            if node is None or (self.selected_group is None and len(self.selected_objects) > 1):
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
                if event.state & 1:
                    ordered = [child for _, child, _, _ in visible_rows if child is not None]
                    anchor = self.scene_selection_anchor
                    if anchor not in ordered:
                        anchor = child_index
                    a, b = sorted((ordered.index(anchor), ordered.index(child_index)))
                    indices = set(ordered[a:b+1])
                    if event.state & 4:
                        indices.update(self.selected_objects)
                    self.select_scene_objects(indices, child_index, anchor)
                elif event.state & 4:
                    indices = self.selected_objects ^ {child_index}
                    self.select_scene_objects(indices, child_index if child_index in indices else None)
                else:
                    self.activate_scene_object(child_index)
            else:
                self.select_scene_group(group_index)
            if not event.state & 5 and event.x < tree.winfo_width() - 30 and not (child_index is None and event.x <= 20 + depth * 20):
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
                elif child not in self.selected_objects:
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
                elif child not in self.selected_objects or self.selected_group is not None:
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
            count = len(self.selected_scene_indices())
            if self.selected_group is None and count > 1:
                menu.add_command(label='Объединить', command=self.merge_scene_selection)
            else:
                menu.add_command(label='Переименовать', accelerator='F2', command=start_rename, state=state)
            menu.add_command(label='Экспорт отдельной модели…', command=self.export_scene_selection,
                             state='normal' if count else 'disabled')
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

