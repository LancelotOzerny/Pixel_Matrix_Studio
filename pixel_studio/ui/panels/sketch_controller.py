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
            if getattr(self, '_sketch_tabbed_active', False):
                self.sketch_tabs.select(self.sketch_area)
            if getattr(self, '_workspace_layout', {}).get('sidebar') == 'hidden':
                self.set_panel_position('sidebar', 'right')
            panel.canvas.focus_set()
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
        self._sketch_changed(key)

    def _remove_sketch(self, key):
        self.sketch_panels[key].set_sketch(None, dirty=True)
        self._sketch_changed(key)

    def _set_sketch(self, key, sketch, *, dirty=False):
        if key not in self.sketch_panels:
            self.sketch_panels[key] = SketchPanel(
                self.sketch_area, lambda: self._sketch_eyedropper(key),
                lambda color: self._pick_sketch_color(key, color),
                lambda: self._choose_sketch(key), lambda: self._remove_sketch(key))
        self.sketch_panels[key].set_sketch(sketch, dirty=dirty)

    def _restore_sketch(self, key, payload):
        if payload is None:
            return
        try:
            sketch = SketchImage.from_project(payload)
        except ValueError as exc:
            messagebox.showwarning(tr('sketch.title'), str(exc), parent=self)
            return
        self._set_sketch(key, sketch)

    def _sync_sketch(self):
        panel = self.sketch_panels.get(self.notebook.select())
        if panel is not None and panel.sketch is None:
            panel = None
        previous = self._shown_sketch
        tabbed = bool(getattr(self, '_workspace_layout', {}).get('sketch_tabbed')) and panel is not None
        if previous is not panel or getattr(self, '_sketch_tabbed_active', False) != tabbed:
            old_tab = self.sketch_tabs.select()
            if previous is not None:
                previous.pack_forget()
            for tab in self.sketch_tabs.tabs():
                self.sketch_tabs.forget(tab)
            for pane in self.sketch_split.panes():
                self.sketch_split.forget(pane)
            self._shown_sketch = panel
            self._sketch_tabbed_active = tabbed
            if tabbed:
                self.sketch_split.add(self.sketch_tabs, stretch='always')
                self.sketch_tabs.add(self.palette_controls, text='Палитра / свойства')
                self.sketch_tabs.add(self.sketch_area, text='Эскиз')
                if old_tab == str(self.sketch_area):
                    self.sketch_tabs.select(self.sketch_area)
            else:
                self.sketch_split.add(self.palette_controls, stretch='never' if panel else 'always')
                if panel is not None:
                    self.sketch_split.add(self.sketch_area, minsize=56, stretch='always')
            if panel is not None:
                panel.pack(fill='both', expand=True)
            self._schedule_sketch_height_limit()
        self.refresh_sketch_tool()

    def _schedule_sketch_height_limit(self):
        if self._sketch_height_adjustment is None:
            self._sketch_height_adjustment = self.after_idle(self._size_sketch_layout)

    def _size_sketch_layout(self):
        has_sketch = self._shown_sketch is not None
        color_height, colors_height = (32, 48) if has_sketch else (104, 96)
        for widget, height in ((self.palette_panel.current, color_height),
                               (self.palette_panel.grid_canvas, colors_height)):
            if int(widget.cget('height')) != height:
                widget.configure(height=height)
        if has_sketch and not getattr(self, '_sketch_tabbed_active', False):
            self.update_idletasks()
            minimum = self.palette_controls.winfo_reqheight()
            self.sketch_split.paneconfigure(self.palette_controls, minsize=minimum)
            chrome = self.winfo_height() - self.sketch_split.winfo_height()
            self.minsize(650, max(400, chrome + minimum + 65))
        else:
            if str(self.palette_controls) in self.sketch_split.panes():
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

