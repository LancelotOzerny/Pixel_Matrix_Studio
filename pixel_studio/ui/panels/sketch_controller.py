import tkinter as tk
import json
import random
from dataclasses import replace
from pixel_studio.editor import Editor, BLACK, SHAPE_TOOLS, TRANSPARENT
from pixel_studio.localization import localization, tr
from pixel_studio.palette import PalettePanel, Tooltip, color_hex
from pixel_studio.tool_panel import FloatingToolPanel, ToolIconButton
from pathlib import Path
import sys
from tkinter import colorchooser, filedialog, messagebox, ttk

from pixel_studio.exporter import save_png
from pixel_studio.file_drop import FileDropTarget
from pixel_studio.model import PixelDocument
from pixel_studio.notebook import ClosableNotebook
from pixel_studio.parser import PixelFormatError, load_document, save_document
from pixel_studio.project_format import project_type
from pixel_studio.library import ResourceLibrary
from pixel_studio.history_panel import HistoryPanel
from pixel_studio.shortcuts import canonical, event_binding, event_key, accepts_editor_shortcuts
from pixel_studio.settings import DEFAULT_HOTKEYS, EditorSettings, SettingsStore
from pixel_studio.settings_form import SettingsFormRenderer
from pixel_studio.settings_schema import FieldType, all_fields, categories
from pixel_studio.sketch import SKETCH_KEY, SketchImage, SketchPanel
from pixel_studio.viewport import PixelViewport
from pixel_studio.theme import apply_theme, BG, PANEL, RAISED, TEXT, MUTED, ACCENT, ACCENT_HOVER, BORDER


class SketchMixin:
    def open_sketch(self):
        key = self.notebook.select()
        if not key:
            messagebox.showinfo(tr('sketch.title'), tr('sketch.no_project'), parent=self)
            return
        panel = self.sketch_panels.get(key)
        if panel and panel.sketch:
            if self._workspace_layout['sketch_position'] == 'hidden':
                self.set_sketch_position('sidebar', 'bottom')
            if self._workspace_layout['sketch_target'] == 'sidebar' and self._workspace_layout['sidebar'] == 'hidden':
                self.set_panel_position('sidebar', 'right')
            if getattr(self, '_sketch_tabbed_active', False):
                self._select_panel_tab('sketch')
            self.sketch_panels[key].canvas.focus_set()
        else:
            self._choose_sketch(key)

    def _choose_sketch(self, key):
        selected = filedialog.askopenfilename(
            parent=self, title=tr('sketch.title'),
            filetypes=[(tr('sketch.images'), '*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff'),
                       (tr('files.all'), '*')])
        if not selected:
            return
        try:
            sketch = SketchImage.open(Path(selected))
        except (OSError, ValueError) as exc:
            messagebox.showerror(tr('sketch.title'), str(exc), parent=self)
            return
        self._set_sketch(key, sketch, dirty=True)
        if self._workspace_layout['sketch_position'] == 'hidden':
            self.set_sketch_position('sidebar', 'bottom')
        if self._workspace_layout['sketch_target'] == 'sidebar' and self._workspace_layout['sidebar'] == 'hidden':
            self.set_panel_position('sidebar', 'right')
        self._sketch_changed(key)

    def _remove_sketch(self, key):
        self.sketch_panels[key].set_sketch(None, dirty=True)
        self._sketch_changed(key)

    def _sketch_host(self):
        layout = getattr(self, '_workspace_layout', {})
        return self.sketch_area if layout.get('sketch_target', 'sidebar') == 'sidebar' else self.sketch_external

    def _new_sketch_panel(self, key, host):
        return SketchPanel(host, lambda: self._sketch_eyedropper(key),
                           lambda color: self._pick_sketch_color(key, color),
                           lambda: self._choose_sketch(key), lambda: self._remove_sketch(key))

    def _set_sketch(self, key, sketch, *, dirty=False):
        if key not in self.sketch_panels:
            self.sketch_panels[key] = self._new_sketch_panel(key, self._sketch_host())
        self.sketch_panels[key].set_sketch(sketch, dirty=dirty)

    def _move_sketch_view(self, key, panel, host):
        if panel.master is host:
            return panel
        # Tk cannot reparent live widgets across native windows. Rebuild only
        # the reference viewer; retain its image, dirty flag, zoom and center.
        replacement = self._new_sketch_panel(key, host)
        replacement.set_sketch(panel.sketch, dirty=panel.dirty)
        replacement.zoom = panel.zoom
        replacement.center = panel.center
        self.sketch_panels[key] = replacement
        panel.destroy()
        return replacement

    def _restore_sketch(self, key, payload):
        if payload is None:
            return
        try:
            sketch = SketchImage.from_project(payload)
        except ValueError as exc:
            messagebox.showwarning(tr('sketch.title'), str(exc), parent=self)
            return
        self._set_sketch(key, sketch)

    def _select_panel_tab(self, key):
        self._selected_panel_tab = key
        if key in ('sidebar', 'sketch') and self._sketch_tabbed_active:
            for pane in self.sketch_split.panes():
                self.sketch_split.forget(pane)
            self.sketch_split.add(self.sketch_area if key == 'sketch' else self.palette_controls,
                                  stretch='always')
        if key == 'sidebar':
            self._show_palette()
        self._update_panel_tab_headers()
        self._sync_hierarchy_group()
        self._sync_history_group()
        self._apply_tools()

    def _update_panel_tab_headers(self):
        tabbed = self._sketch_tabbed_active
        self.sidebar_drag_handle.configure(
            style='CardTitle.TLabel' if self._selected_panel_tab == 'sidebar' else 'Muted.TLabel')
        self.grouped_sketch_handle.configure(
            style='CardTitle.TLabel' if self._selected_panel_tab == 'sketch' else 'Muted.TLabel')
        if tabbed:
            if not self.grouped_sketch_handle.winfo_manager():
                if self.grouped_hierarchy_handle.winfo_manager():
                    self.grouped_sketch_handle.pack(side='left', padx=(3, 0), before=self.grouped_hierarchy_handle)
                else:
                    self.grouped_sketch_handle.pack(side='left', padx=(3, 0))
            self.sketch_drag_handle.pack_forget()
        else:
            self.grouped_sketch_handle.pack_forget()
            if not self.sketch_drag_handle.winfo_manager():
                self.sketch_drag_handle.pack(fill='x', padx=4, pady=3,
                                             before=self.sketch_area.winfo_children()[-1]) if len(self.sketch_area.winfo_children()) > 1 and self.sketch_area.winfo_children()[-1].winfo_manager() == 'pack' else self.sketch_drag_handle.pack(fill='x', padx=4, pady=3)

    def _sync_sketch(self):
        from pixel_studio.ui.workspace.docking import dock_pair
        key = self.notebook.select()
        panel = self.sketch_panels.get(key)
        if panel is not None and panel.sketch is None:
            panel = None
        layout = self._workspace_layout
        target, position = layout['sketch_target'], layout['sketch_position']
        visible = panel is not None and position != 'hidden'
        attached = visible and target == 'sidebar'
        tabbed = attached and position == 'tab'
        signature = (key if visible else None, target, position, layout['sidebar'])
        previous = self._shown_sketch
        if signature != self._sketch_layout_signature or previous is not (panel if visible else None):
            self._sketch_layout_signature = signature
            if previous is not None and previous.winfo_exists():
                previous.pack_forget()
            for pane in self.sketch_split.panes():
                self.sketch_split.forget(pane)
            self._sketch_tabbed_active = tabbed
            if tabbed:
                self.sketch_split.add(self.sketch_area if self._selected_panel_tab == 'sketch'
                                      else self.palette_controls, stretch='always')
            elif attached:
                self.sketch_split.configure(orient='horizontal' if position in ('left', 'right') else 'vertical')
                if position in ('left', 'top'):
                    self.sketch_split.add(self.sketch_area, minsize=56, stretch='always')
                self.sketch_split.add(self.palette_controls, stretch='never')
                if position in ('right', 'bottom'):
                    self.sketch_split.add(self.sketch_area, minsize=56, stretch='always')
            else:
                self.sketch_split.add(self.palette_controls, stretch='always')
            external = visible and target == 'editor'
            external_position = position if external else 'hidden'
            external_signature = (external_position, layout['sketch_width'], layout['sketch_height'])
            if self._sketch_external_signature != external_signature:
                self._sketch_external_signature = external_signature
                size = layout['sketch_width'] if position in ('left', 'right') else layout['sketch_height']
                dock_pair(self.reference_panes, self.editor_panes, self.sketch_external, external_position, size)
                if external_position == 'floating':
                    self._float_panel(self.sketch_external, 'sketch', 'Эскиз')
            if visible:
                panel = self._move_sketch_view(key, panel, self._sketch_host())
                panel.pack(fill='both', expand=True)
            if not tabbed and self._selected_panel_tab == 'sketch':
                self._selected_panel_tab = 'sidebar'
            self._update_panel_tab_headers()
            self._shown_sketch = panel if visible else None
            self._schedule_sketch_height_limit()
        self.refresh_sketch_tool()
        self._sync_hierarchy_group()
        self._sync_history_group()

    def _schedule_sketch_height_limit(self):
        if self._sketch_height_adjustment is None:
            self._sketch_height_adjustment = self.after_idle(self._size_sketch_layout)

    def _size_sketch_layout(self):
        layout = self._workspace_layout
        has_sketch = (self._shown_sketch is not None and layout['sketch_target'] == 'sidebar')
        hierarchy_split = (self.active_voxel is not None and layout['hierarchy_target'] == 'sidebar'
                           and layout['hierarchy_relative'] in ('top', 'bottom'))
        color_height, colors_height = (32, 48) if has_sketch or hierarchy_split else (104, 96)
        for widget, height in ((self.palette_panel.current, color_height),
                               (self.palette_panel.grid_canvas, colors_height)):
            if int(widget.cget('height')) != height:
                widget.configure(height=height)
        if (has_sketch and layout['sketch_position'] in ('top', 'bottom')
                and layout['sidebar'] in ('left', 'right')):
            self.update_idletasks()
            minimum = self.palette_controls.winfo_reqheight()
            self.sketch_split.paneconfigure(self.palette_controls, minsize=minimum)
            chrome = self.winfo_height() - self.sketch_split.winfo_height()
            self.minsize(650, max(400, chrome + minimum + 65))
        else:
            if str(self.palette_controls) in tuple(map(str, self.sketch_split.panes())):
                self.sketch_split.paneconfigure(self.palette_controls, minsize=0)
            self.minsize(650, 400)
        self._sketch_height_adjustment = None

    def _close_sketch(self, key):
        panel = self.sketch_panels.pop(key, None)
        if panel is not None:
            if self._shown_sketch is panel:
                self._sync_sketch()
            panel.destroy()

    def _sketch_changed(self, key):
        if key in self.voxel_tabs:
            self.voxel_title(self.voxel_tabs[key])
            self._sync_sketch()
        else:
            self._editor_changed(self.tabs[key][1])

    def _sketch_eyedropper(self, key):
        if key != self.notebook.select():
            return False
        voxel = self.active_voxel
        if voxel:
            return voxel.edit_tool.get() == 'eyedropper'
        return self.active_tool == 'eyedropper' or self._palette_color_target is not None

    def refresh_sketch_tool(self):
        if self._shown_sketch is not None:
            self._shown_sketch.refresh_tool()

    def _pick_sketch_color(self, key, color):
        voxel = self.voxel_tabs.get(key)
        if voxel is None:
            if not self.pick_palette_color(color):
                self.select_color(color)
        elif color[3] != 0:
            voxel.palette_select((*color[:3], 255))

    def add_sketch_data(self, key, data):
        panel = self.sketch_panels.get(key)
        if panel is not None and panel.sketch is not None:
            data[SKETCH_KEY] = panel.sketch.project_data()

    def sketch_is_dirty(self, key):
        panel = self.sketch_panels.get(key)
        return panel is not None and panel.dirty

    def mark_sketch_saved(self, key):
        panel = self.sketch_panels.get(key)
        if panel is not None:
            panel.dirty = False

