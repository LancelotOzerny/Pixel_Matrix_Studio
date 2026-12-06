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
from .previews import pixel_preview, read_preview, scene_preview


class ProjectMixin:
    @property
    def document(self) -> PixelDocument | None:
        tab = self.tabs.get(self.notebook.select())
        return tab[0] if tab else None

    @property
    def viewport(self) -> PixelViewport:
        tab = self.tabs.get(self.notebook.select())
        return tab[1] if tab else self.empty_viewport

    @property
    def active_voxel(self):
        return self.voxel_tabs.get(self.notebook.select()) if hasattr(self,'notebook') else None

    def open_voxel_mode(self, path=None, data=None):
        from pixel_studio.voxel_ui import VoxelWindow
        if path:
            path=Path(path).resolve()
            for key,frame in self.voxel_tabs.items():
                if frame.path and frame.path.resolve()==path:
                    self._record_project(path, '3D', lambda: self._read_voxel_preview(path, data))
                    self._add_recent_file(path)
                    self.notebook.select(key)
                    return
        frame=VoxelWindow(self.notebook,self)
        if path:
            try:
                if data is None:
                    data = json.loads(path.read_text(encoding='utf-8-sig'))
                frame.set_text(data)
                frame.path=path
                self._record_project(path, '3D', lambda: scene_preview(data))
                self._add_recent_file(path)
            except (OSError,ValueError) as exc:
                frame.dispose()
                messagebox.showerror('JSON',str(exc),parent=self)
                return
        self.voxel_tabs[str(frame)]=frame
        self.notebook.add(frame, text=path.name if path else 'Новый проект',
                          image=self.notebook.badges['3D'], compound='left')
        if data is not None:
            self._restore_sketch(str(frame), data.get(SKETCH_KEY))
        self.empty_viewport.pack_forget()
        self.notebook.pack(fill='both',expand=True)
        self.notebook.select(frame)
        self._tab_changed()

    def voxel_title(self,frame):
        if str(frame) in self.voxel_tabs:
            dirty = frame.dirty or self.sketch_is_dirty(str(frame))
            self.notebook.tab(frame,text=(frame.path.name if frame.path else 'Новый проект')+(' *' if dirty else ''))

    def load_voxel_file(self):
        path=filedialog.askopenfilename(parent=self,filetypes=[('JSON','*.json')])
        if path:
            self.open_voxel_mode(path)

    def close_tab(self, tab_id: str | None = None) -> None:
        selected = tab_id if tab_id is not None else self.notebook.select()
        voxel=self.voxel_tabs.get(selected)
        if voxel is not None:
            if not voxel.confirm():
                return
            self.voxel_tabs.pop(selected)
            self.notebook.forget(selected)
            self._close_sketch(selected)
            voxel.dispose()
            if not self.tabs and not self.voxel_tabs:
                self.notebook.pack_forget()
            self._tab_changed()
            return
        tab = self.tabs.get(selected)
        if tab is not None:
            tab[1].finish()
            if not self._confirm_close(selected):
                return
        tab = self.tabs.pop(selected, None)
        if tab is None:
            return
        self.notebook.forget(selected)
        self._close_sketch(selected)
        tab[1].destroy()
        if not self.tabs and not self.voxel_tabs:
            self.notebook.pack_forget()
        self._tab_changed()

    def load_file(self) -> None:
        path = filedialog.askopenfilename(
            title=tr('dialogs.load_image'), filetypes=[(tr('files.json'), "*.json"), (tr('files.all'), "*.*")]
        )
        if not path:
            return
        self.open_file(path)

    def create_document(self) -> None:
        dialog = tk.Toplevel(self)
        dialog.title(tr('dialogs.new_image'))
        dialog.configure(bg=BG)
        dialog.resizable(False, False)
        dialog.transient(self)
        dialog.grab_set()
        dialog.geometry(f'+{self.winfo_rootx() + 80}+{self.winfo_rooty() + 80}')
        form = ttk.Frame(dialog, padding=18)
        form.pack(fill='both', expand=True)
        ttk.Label(form, text=tr('new_document.heading'), style='Section.TLabel').grid(
            row=0, column=0, columnspan=2, sticky='w', pady=(0, 14))
        width = tk.StringVar(value='16')
        height = tk.StringVar(value='16')
        ttk.Label(form, text=tr('new_document.width')).grid(row=1, column=0, sticky='w', padx=(0, 10), pady=4)
        width_input = ttk.Spinbox(form, from_=1, to=4096, width=10, textvariable=width)
        width_input.grid(row=1, column=1, sticky='ew', pady=4)
        ttk.Label(form, text=tr('new_document.height')).grid(row=2, column=0, sticky='w', padx=(0, 10), pady=4)
        ttk.Spinbox(form, from_=1, to=4096, width=10, textvariable=height).grid(row=2, column=1, sticky='ew', pady=4)

        def submit():
            try:
                image_width, image_height = int(width.get()), int(height.get())
                if not (1 <= image_width <= 4096 and 1 <= image_height <= 4096 and image_width * image_height <= 2_000_000):
                    raise ValueError
            except ValueError:
                messagebox.showerror(tr('dialogs.new_image'), tr('messages.new_image_invalid'),
                                     parent=dialog)
                return
            dialog.destroy()
            self._create_document(image_width, image_height)

        buttons = ttk.Frame(form)
        buttons.grid(row=3, column=0, columnspan=2, sticky='e', pady=(14, 0))
        ttk.Button(buttons, text=tr('new_document.cancel'), command=dialog.destroy).pack(side='right')
        ttk.Button(buttons, text=tr('new_document.create'), style='Accent.TButton', command=submit).pack(side='right', padx=(0, 8))
        dialog.bind('<Return>', lambda event: submit())
        dialog.bind('<Escape>', lambda event: dialog.destroy())
        width_input.focus_set()

    def _create_document(self, width: int, height: int) -> None:
        document = PixelDocument(width, height, {'.': (0, 0, 0, 0)},
                                 tuple('.' * width for _ in range(height)), tr('app.untitled'), None)
        self._show_document(document)

    def _create_document_from_colors(self, colors) -> None:
        height, width = len(colors), len(colors[0])
        palette, symbols, rows = {'.': TRANSPARENT}, {TRANSPARENT: '.'}, []
        for row in colors:
            output = []
            for color in row:
                if color not in symbols:
                    symbol = chr(33 + len(symbols))
                    symbols[color] = symbol
                    palette[symbol] = color
                output.append(symbols[color])
            rows.append(''.join(output))
        self._show_document(PixelDocument(width, height, palette, tuple(rows), tr('app.untitled'), None))

    def _open_dropped_files(self, paths: list[str]) -> None:
        for path in paths:
            if Path(path).suffix.lower() == ".json":
                self.open_file(path)

    def open_recent(self, path: str | Path) -> None:
        path = Path(path)
        if not path.is_file():
            messagebox.showerror(tr('dialogs.file_not_found'), tr('messages.file_not_found', path=path), parent=self)
            return
        self.open_file(path)

    def _add_recent_file(self, path: Path) -> None:
        normalized = str(path.resolve())
        recent = [entry for entry in self.settings.recent_files if entry.casefold() != normalized.casefold()]
        recent.insert(0, normalized)
        self.settings = replace(self.settings, recent_files=tuple(recent[:10]))
        try:
            self.settings_store.save(self.settings)
        except OSError:
            pass

    @staticmethod
    def _read_voxel_preview(path, data):
        return scene_preview(data) if data is not None else read_preview(path)[1]

    def _import_recent_projects(self):
        for raw_path in self.settings.recent_files:
            path = Path(raw_path)
            try:
                if self.project_catalog.contains(path):
                    continue
                kind, preview = read_preview(path)
                self.project_catalog.record(path, kind, lambda: preview)
            except (OSError, ValueError, TypeError, KeyError, IndexError):
                continue

    def _record_project(self, path, kind, preview, *, saved=False):
        try:
            self.project_catalog.record(path, kind, preview, opened=not saved, saved=saved)
        except OSError as exc:
            messagebox.showwarning(tr('home.catalog_error'), str(exc), parent=self)

    def open_file(self, path: str | Path) -> None:
        try:
            path = Path(path).resolve()
            raw=json.loads(path.read_text(encoding='utf-8-sig'))
            if project_type(raw) == '3D':
                self.open_voxel_mode(path, raw)
                return
            for tab_id, (opened_document, _) in self.tabs.items():
                if opened_document.source and opened_document.source.resolve() == path:
                    self._record_project(path, '2D', lambda: pixel_preview(load_document(path)))
                    self._add_recent_file(path)
                    self.notebook.select(tab_id)
                    self.show_editor()
                    self._tab_changed()
                    return
            document = load_document(path)
        except (PixelFormatError, OSError, ValueError) as exc:
            messagebox.showerror(tr('dialogs.read_error'), str(exc), parent=self)
            return
        self._add_recent_file(path)
        self._record_project(path, '2D', lambda: pixel_preview(document))
        self._show_document(document)

    def _show_document(self, document: PixelDocument, inherited_sketch=None) -> None:
        payload = document.metadata.get(SKETCH_KEY)
        if SKETCH_KEY in document.metadata:
            metadata = dict(document.metadata)
            del metadata[SKETCH_KEY]
            document = replace(document, metadata=metadata)
        image = document.to_image()
        viewport = PixelViewport(self.notebook, self.settings.background_color)
        viewport.set_checkerboard(self.settings.checkerboard_background)
        viewport.editor = Editor(document)
        viewport.tool = self.active_tool
        viewport.color = self.current_color
        viewport.on_change = lambda: self._editor_changed(viewport)
        viewport.on_color = self.select_color
        viewport.on_palette_pick = self.pick_palette_color
        viewport.on_selection_menu = lambda event: self.show_selection_menu(viewport, event)
        viewport.set_grid(self.settings.grid_width, self.settings.grid_height, self.settings.grid_color)
        self.tabs[str(viewport)] = (document, viewport)
        self.notebook.add(viewport, text=document.source.name if document.source else document.name,
                          image=self.notebook.badges['2D'], compound='left')
        if inherited_sketch is not None:
            self._set_sketch(str(viewport), inherited_sketch)
        else:
            self._restore_sketch(str(viewport), payload)
        self.empty_viewport.pack_forget()
        self.notebook.pack(fill="both", expand=True)
        self.notebook.select(viewport)
        self.show_editor()
        self.update_idletasks()
        viewport.set_image(image)
        self._tab_changed()

    def export_png(self) -> None:
        self.viewport.finish()
        document = self.document
        if document is None:
            messagebox.showinfo(tr('dialogs.no_image'), tr('messages.no_image'), parent=self)
            return
        destination = filedialog.asksaveasfilename(
            title=tr('dialogs.save_png'), defaultextension=".png",
            initialfile=f"{document.source.stem if document.source else document.name}.png",
            filetypes=[(tr('files.png'), "*.png")]
        )
        if not destination:
            return
        try:
            save_png(document, destination)
        except OSError as exc:
            messagebox.showerror(tr('dialogs.save_error'), str(exc), parent=self)
            return
        self._tab_changed()

    def _editor_changed(self, viewport):
        key = str(viewport)
        if key not in self.tabs:
            return
        editor = viewport.editor
        document = editor.document
        self.tabs[key] = (document, viewport)
        name = document.source.name if document.source else document.name
        self.notebook.tab(key, text=name + (' *' if editor.dirty or self.sketch_is_dirty(key) else ''))
        if self.viewport is viewport:
            self._tab_changed()

    def save_file(self, save_as=False, tab_id=None):
        key=tab_id or self.notebook.select()
        if key in self.voxel_tabs:
            return self.voxel_tabs[key].save(save_as)
        tab = self.tabs.get(key)
        if tab is None:
            return False
        _, viewport = tab
        viewport.finish()
        document = viewport.editor.document
        path = document.source
        if save_as or path is None:
            destination = filedialog.asksaveasfilename(parent=self, title=tr('dialogs.save_json'),
                defaultextension='.json', initialfile=path.name if path else document.name + '.json',
                filetypes=[(tr('files.json'), '*.json')])
            if not destination:
                return False
            path = Path(destination).resolve()
            if any(key != str(viewport) and doc.source and doc.source.resolve() == path
                   for key, (doc, _) in self.tabs.items()):
                messagebox.showerror(tr('dialogs.json_save'), tr('messages.file_open_elsewhere'), parent=self)
                return False
        try:
            metadata = dict(document.metadata)
            self.add_sketch_data(key, metadata)
            from pixel_studio import app
            app.save_document(replace(document, metadata=metadata), path)
        except (OSError, ValueError) as exc:
            messagebox.showerror(tr('dialogs.save_json_error'), str(exc), parent=self)
            return False
        # The path belongs to the tab, including when navigating history.
        editor = viewport.editor
        editor.document = replace(document, source=path)
        editor.undo_stack = [replace(doc, source=path) for doc in editor.undo_stack]
        editor.redo_stack = [replace(doc, source=path) for doc in editor.redo_stack]
        editor.saved = editor.document
        self.mark_sketch_saved(key)
        self._editor_changed(viewport)
        self._record_project(path, '2D', lambda: pixel_preview(editor.document), saved=True)
        return True

    def _confirm_close(self, tab_id):
        document, viewport = self.tabs[tab_id]
        if not viewport.editor.dirty and not self.sketch_is_dirty(tab_id):
            return True
        answer = messagebox.askyesnocancel(tr('dialogs.unsaved'),
            tr('messages.save_changes', name=document.source.name if document.source else document.name), parent=self)
        if answer is None:
            return False
        return not answer or self.save_file(tab_id=tab_id)

    def request_exit(self):
        for frame in list(self.voxel_tabs.values()):
            if not frame.confirm():
                return
        for key, (_, viewport) in list(self.tabs.items()):
            viewport.finish()
            if not self._confirm_close(key):
                return
        if hasattr(self, 'workspace_store'):
            self._persist_workspace()
        self.destroy()

