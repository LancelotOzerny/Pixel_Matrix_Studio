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


class PixelControllerMixin:
    def show_resize_dialog(self) -> None:
        document = self.document
        if document is None:
            messagebox.showinfo(tr('dialogs.no_image'), tr('messages.no_image'), parent=self)
            return
        dialog = tk.Toplevel(self)
        dialog.title(tr('canvas_bounds.title'))
        dialog.configure(bg=BG)
        dialog.resizable(False, False)
        dialog.transient(self)
        dialog.grab_set()
        dialog.geometry(f'+{self.winfo_rootx() + 100}+{self.winfo_rooty() + 100}')
        form = ttk.Frame(dialog, padding=18)
        form.pack(fill='both', expand=True)
        form.columnconfigure(1, weight=1)
        ttk.Label(form, text=tr('image.canvas'), style='Section.TLabel').grid(
            row=0, column=0, columnspan=2, sticky='w', pady=(0, 10))
        width = tk.StringVar(value=str(document.width))
        height = tk.StringVar(value=str(document.height))
        ttk.Label(form, text=tr('image.width')).grid(row=1, column=0, sticky='w', padx=(0, 10), pady=4)
        width_input = ttk.Spinbox(form, from_=1, to=4096, width=9, textvariable=width)
        width_input.grid(row=1, column=1, sticky='ew', pady=4)
        ttk.Label(form, text=tr('image.height')).grid(row=2, column=0, sticky='w', padx=(0, 10), pady=4)
        ttk.Spinbox(form, from_=1, to=4096, width=9, textvariable=height).grid(row=2, column=1, sticky='ew', pady=4)

        mode = tk.StringVar(value=document.canvas_mode)
        ttk.Label(form, text=tr('new_project.canvas')).grid(row=3, column=0, sticky='w', pady=4)
        modes = ttk.Frame(form)
        modes.grid(row=3, column=1, columnspan=2, sticky='w', pady=4)
        for value in ('fixed', 'dynamic'):
            ttk.Radiobutton(modes, text=tr('new_project.' + value), value=value, variable=mode,
                            style='Tool.TRadiobutton').pack(side='left', padx=(0, 6))

        anchor_frame = ttk.Frame(form)
        anchor_frame.grid(row=0, column=2, rowspan=3, padx=(28, 0), sticky='nsew')
        ttk.Label(anchor_frame, text=tr('image.anchor'), style='Section.TLabel').grid(
            row=0, column=0, columnspan=3, sticky='w', pady=(0, 10))
        anchor = tk.StringVar(value='center:center')
        anchors = (
            ('left:top', '↖'), ('center:top', '↑'), ('right:top', '↗'),
            ('left:center', '←'), ('center:center', '●'), ('right:center', '→'),
            ('left:bottom', '↙'), ('center:bottom', '↓'), ('right:bottom', '↘'),
        )
        for index, (value, label) in enumerate(anchors):
            row, column = divmod(index, 3)
            button = ttk.Radiobutton(anchor_frame, text=label, value=value, variable=anchor,
                                     style='Tool.TRadiobutton')
            button.grid(row=row + 1, column=column, padx=2, pady=2, ipadx=4, ipady=3)
            Tooltip(button, tr(f'image.anchors.{value.replace(":", "_")}'))

        def submit():
            try:
                new_width, new_height = int(width.get()), int(height.get())
                horizontal, vertical = anchor.get().split(':')
                target = (horizontal, vertical)
                editor = self.viewport.editor
                bounds = editor.resize_bounds(new_width, new_height, target, mode.get())
                count = editor.cropped_pixel_count(bounds)
                if count and not messagebox.askyesno(
                        tr('canvas_bounds.title'), tr('canvas_bounds.crop_pixels', count=count), parent=dialog):
                    return
                self.resize_document(new_width, new_height, target, mode=mode.get())
            except ValueError:
                messagebox.showerror(tr('canvas_bounds.title'), tr('messages.resize_image_invalid'), parent=dialog)
                return
            dialog.destroy()

        buttons = ttk.Frame(form)
        buttons.grid(row=4, column=0, columnspan=3, sticky='e', pady=(16, 0))
        ttk.Button(buttons, text=tr('image.cancel'), command=dialog.destroy).pack(side='right')
        ttk.Button(buttons, text=tr('image.apply'), style='Accent.TButton', command=submit).pack(
            side='right', padx=(0, 8))
        dialog.bind('<Return>', lambda event: submit())
        dialog.bind('<Escape>', lambda event: dialog.destroy())
        width_input.focus_set()

    def resize_document(self, width: int, height: int, anchor=('center', 'center'), *, mode=None) -> None:
        viewport = self.viewport
        if viewport.editor is None:
            return
        viewport.editor.resize_canvas(width, height, anchor, mode=mode)
        viewport.refresh()

    def duplicate_document(self) -> None:
        viewport = self.viewport
        if viewport.editor is None:
            return
        viewport.finish()
        document = viewport.editor.document
        duplicate = replace(document, palette=dict(document.palette), metadata=dict(document.metadata),
                            name=tr('image.duplicate_name', name=document.name), source=None)
        sketch = self.sketch_panels.get(str(viewport))
        self._show_document(duplicate, inherited_sketch=sketch.sketch if sketch else None)

    def selection_action(self, action: str, viewport=None) -> None:
        viewport = viewport or self.viewport
        editor = viewport.editor
        if editor is None:
            return
        if action == 'copy' and editor.selection is not None:
            self.selection_clipboard = editor.selection_colors()
        elif action == 'cut' and editor.selection is not None:
            self.selection_clipboard = editor.selection_colors()
            editor.delete_selection()
        elif action in ('paste', 'duplicate'):
            colors = self.selection_clipboard if action == 'paste' else editor.selection_colors()
            if colors is None:
                return
            if viewport is self.viewport and self.active_tool != 'select':
                self.select_tool('select')
            editor.float_selection(colors)
        elif action == 'delete' and editor.selection is not None:
            editor.delete_selection()
        elif action == 'delete_outside' and editor.selection is not None:
            editor.delete_outside_selection()
        elif action == 'cancel':
            editor.finish_selection(cancel=True)
        elif action == 'new_canvas' and editor.selection is not None:
            self._create_document_from_colors(editor.selection_colors())
            return
        viewport.refresh()

    def show_selection_menu(self, viewport, event) -> None:
        editor = viewport.editor
        if editor is None or (editor.selection is None and self.selection_clipboard is None):
            return
        menu = self._popup_menu()
        selected = editor.selection is not None
        for action, label_key in (
            ('delete', 'selection.delete'), ('copy', 'selection.copy'), ('cut', 'selection.cut'),
            ('paste', 'selection.paste'), ('duplicate', 'selection.duplicate'), ('delete_outside', 'selection.delete_outside'),
            ('cancel', 'selection.cancel'), ('new_canvas', 'selection.new_canvas'),
        ):
            enabled = selected if action != 'paste' else self.selection_clipboard is not None
            if action == 'delete_outside' and editor.floating_colors is not None:
                enabled = False
            menu.add_command(label=tr(label_key), state='normal' if enabled else 'disabled',
                             command=lambda action=action: self.selection_action(action, viewport))
        menu.tk_popup(event.x_root, event.y_root)

    def select_tool(self, tool):
        if hasattr(self, 'empty_viewport'):
            self.viewport.finish()
        self.active_tool = tool
        for key, button in self.tool_buttons.items():
            button.set_active(key == tool)
        for _, viewport in self.tabs.values():
            viewport.tool = tool
            viewport.canvas.configure(cursor='fleur' if tool == 'pan' else 'crosshair')
        self.refresh_sketch_tool()

    def select_color(self, color):
        self.current_color = color
        for _, viewport in self.tabs.values():
            viewport.color = color
        self.palette_panel.update_colors(self.document, color)

    def activate_eyedropper(self):
        """Arm the palette-only eyedropper without changing the editor tool."""
        if self.viewport.editor is None:
            return
        self._palette_color_target = self.current_color
        self.status.set(tr('status.palette_pick'))
        self.refresh_sketch_tool()

    def pick_palette_color(self, color):
        target = self._palette_color_target
        if target is None:
            return False
        self._palette_color_target = None
        if target == TRANSPARENT:
            self.select_color(color)
        else:
            self.edit_palette_color(target, color)
        self.refresh_sketch_tool()
        document = self.document
        if document is not None:
            self.status.set(tr('status.document', width=document.width, height=document.height, name=document.name))
        return True

    def choose_palette_color(self):
        if self.current_color == (0, 0, 0, 0):
            return
        _, value = colorchooser.askcolor(color=color_hex(self.current_color)[:7], parent=self,
                                         title=tr('dialogs.choose_color'))
        if value:
            red, green, blue = (int(value[index:index + 2], 16) for index in (1, 3, 5))
            self.edit_palette_color(self.current_color, (red, green, blue, 255))

    def _commit_palette_change(self, change):
        viewport = self.viewport
        if viewport.editor is None:
            return False
        viewport.editor.begin()
        change(viewport.editor)
        viewport.editor.commit()
        if viewport.editor.document != self.document:
            viewport.refresh()
            return True
        return False

    def add_palette_color(self):
        viewport = self.viewport
        if viewport.editor is None:
            return
        existing = set(viewport.editor.document.palette.values())
        color = tuple(random.randrange(256) for _ in range(3)) + (255,)
        while color in existing:
            color = tuple(random.randrange(256) for _ in range(3)) + (255,)
        self._commit_palette_change(lambda editor: editor.ensure_color(color))
        self.select_color(color)

    def edit_palette_color(self, source, target):
        if source == (0, 0, 0, 0):
            self.select_color(source)
            return
        viewport = self.viewport
        if viewport.editor is None:
            self.select_color(target)
            return
        if source in viewport.editor.document.palette.values():
            self._commit_palette_change(lambda editor: editor.replace_color(source, target))
        self.select_color(target)

    def delete_palette_color(self, color):
        if color == (0, 0, 0, 0):
            return
        self._commit_palette_change(lambda editor: editor.remove_color(color))
        if self.current_color == color:
            self.select_color((0, 0, 0, 0))

