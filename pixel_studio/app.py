import tkinter as tk
import json
import random
from dataclasses import replace
from .editor import Editor, BLACK, SHAPE_TOOLS, TRANSPARENT
from .localization import localization, tr
from .palette import PalettePanel, Tooltip, color_hex
from .tool_panel import FloatingToolPanel, ToolIconButton
from pathlib import Path
import sys
from tkinter import colorchooser, filedialog, messagebox, ttk

from .exporter import save_png
from .file_drop import FileDropTarget
from .model import PixelDocument
from .notebook import ClosableNotebook
from .parser import PixelFormatError, load_document, save_document
from .project_format import project_type
from .library import ResourceLibrary
from .history_panel import HistoryPanel
from .shortcuts import canonical, event_binding, accepts_editor_shortcuts
from .settings import DEFAULT_HOTKEYS, EditorSettings, SettingsStore
from .settings_form import SettingsFormRenderer
from .settings_schema import FieldType, all_fields, categories
from .sketch import SKETCH_KEY, SketchImage, SketchPanel
from .viewport import PixelViewport
from .theme import apply_theme, BG, PANEL, RAISED, TEXT, MUTED, ACCENT, ACCENT_HOVER, BORDER


class PixelStudioApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        apply_theme(self)
        self._set_window_icon()
        self.geometry(f'{min(1440, int(self.winfo_screenwidth() * .94))}x'
                      f'{min(880, int(self.winfo_screenheight() * .88))}')
        self.minsize(650, 400)
        self.active_tool = "pencil"
        self.current_color = BLACK
        self.selection_clipboard = None
        self.voxel_clipboard = None
        self._palette_color_target = None
        self.voxel_tabs = {}
        self.tabs: dict[str, tuple[PixelDocument, PixelViewport]] = {}
        self.settings_store = SettingsStore()
        self.settings = self.settings_store.load()
        self.resource_library = ResourceLibrary(self.settings_store.path.with_name('voxel_library.json'))
        self.history_window = None
        localization.reload()
        localization.set_language(self.settings.language)
        if self.settings.language != localization.language_code:
            self.settings = replace(self.settings, language=localization.language_code)
        self.title(tr('app.title'))
        self.checkerboard_enabled = tk.BooleanVar(value=self.settings.checkerboard_background)
        self.tool_titles: dict[str, str] = {}
        self.tool_tooltips: dict[str, Tooltip] = {}
        self._make_menu()
        self._make_ui()
        self._make_settings_ui()
        self.protocol("WM_DELETE_WINDOW", self.request_exit)
        self.file_drop_target = FileDropTarget(self.workspace, self._open_dropped_files)

    @property
    def document(self) -> PixelDocument | None:
        tab = self.tabs.get(self.notebook.select())
        return tab[0] if tab else None

    @property
    def viewport(self) -> PixelViewport:
        tab = self.tabs.get(self.notebook.select())
        return tab[1] if tab else self.empty_viewport

    def _set_window_icon(self) -> None:
        # Keep the existing icon.ico in the project root; PyInstaller bundles it.
        candidates = [Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent.parent)) / 'icon.ico',
                      Path(__file__).resolve().parent.parent / 'icon.ico']
        for icon_path in candidates:
            if icon_path.is_file():
                try:
                    self.iconbitmap(default=str(icon_path))
                    return
                except tk.TclError:
                    pass  # .ico is supported on Windows; don't block Linux launches.

    def _make_menu(self) -> None:
        # Styled application menu bar. Native Windows menubars cannot be themed reliably.
        self.header = ttk.Frame(self, style='Header.TFrame')
        pack_options = {'side': 'top', 'fill': 'x'}
        if hasattr(self, 'editor_frame'):
            pack_options['before'] = self.editor_frame
        self.header.pack(**pack_options)
        brand = ttk.Frame(self.header, style='Header.TFrame')
        brand.pack(side='left', padx=(16, 22), pady=9)
        ttk.Label(brand, text='◆', foreground=ACCENT_HOVER,
                  background=PANEL, font=('Segoe UI', 16)).pack(side='left', padx=(0, 8))
        ttk.Label(brand, text=tr('app.title'), style='Title.TLabel').pack(side='left')
        self.file_menu = self._popup_menu()
        self.recent_menu = self._popup_menu()
        self.export_menu = self._popup_menu()
        self.export_menu.add_command(label='PNG', command=self.export_png)
        self.file_menu_button = ttk.Button(self.header, text=tr('menu.file') + '  ▾', style='Toolbar.TButton',
                                           command=self._show_file_menu)
        self.file_menu_button.pack(side='left', padx=2, pady=9)
        self.mode_buttons=[]
        self.mode_menus=[]

        groups = [
            (tr('menu.editor'), [(tr('menu.undo'), lambda: self.history_action('undo')),
                           (tr('menu.redo'), lambda: self.history_action('redo')),
                           (tr('menu.settings'), self.show_settings)]),
            (tr('menu.image'), [(tr('image.resize'), self.show_resize_dialog),
                                 (tr('image.duplicate'), self.duplicate_document)]),
            (tr('menu.view'), [(tr('menu.checkerboard'), self.toggle_checkerboard, 'check'),
                     (tr('sketch.open'), self.open_sketch),
                      ('История', self.show_history),
                     (None, None),
                     (tr('menu.zoom_in'), lambda: self.viewport.zoom_in()),
                     (tr('menu.zoom_out'), lambda: self.viewport.zoom_out()),
                     (tr('menu.fit'), lambda: self._view_action('fit')),
                     (tr('menu.center'), lambda: self._view_action('center'))]),
        ]
        for title, items in groups:
            button = ttk.Button(self.header, text=title + '  ▾', style='Toolbar.TButton')
            button.pack(side='left', padx=2, pady=9)
            self.mode_buttons.append(button)
            menu = self._popup_menu()
            for item in items:
                label, action = item[:2]
                if label is None:
                    menu.add_separator()
                elif len(item) == 3 and item[2] == 'check':
                    menu.add_checkbutton(label=label, variable=self.checkerboard_enabled, command=action)
                else:
                    menu.add_command(label=label, command=action)
            if title == tr('menu.view'):
                language_menu = self._popup_menu()
                self.language_code = tk.StringVar(value=localization.language_code)
                for code, name in localization.available_languages().items():
                    language_menu.add_radiobutton(label=name, value=code, variable=self.language_code,
                                                   command=lambda code=code: self.change_language(code))
                menu.add_separator()
                menu.add_cascade(label=tr('menu.language'), menu=language_menu)
            self.mode_menus.append(menu)
            button.configure(command=lambda b=button, m=menu, idx=len(self.mode_menus)-1: self.show_mode_menu(b,m,idx))
        new_menu = self._popup_menu()
        new_menu.add_command(label='2D', command=self.create_document)
        new_menu.add_command(label='3D', command=self.open_voxel_mode)
        new_button = ttk.Button(self.header, text='+', width=3, style='Toolbar.TButton')
        new_button.configure(command=lambda: new_menu.tk_popup(
            new_button.winfo_rootx(), new_button.winfo_rooty() + new_button.winfo_height()))
        new_button.pack(side='left', padx=(12, 0))
        if getattr(self, '_shortcuts_bound', False):
            return
        self._shortcuts_bound = True
        self.bind_all('<Control-o>', lambda event: self.load_file())
        self.bind_all('<Control-n>', lambda event: self.open_voxel_mode() if self.active_voxel else self.create_document())
        self.bind_all('<Control-w>', lambda event: self.close_tab())
        for sequence, action in {
            '<Control-s>': self.save_file,
            '<Control-Shift-S>': lambda: self.save_file(save_as=True),
            '<Control-z>': lambda: self.history_action('undo'),
            '<Control-y>': lambda: self.history_action('redo'),
            '<Control-Shift-Z>': lambda: self.history_action('redo'),
            '<Control-d>': lambda: self.viewport.finish(),
            '<Control-c>': lambda: self.selection_action('copy'),
            '<Control-x>': lambda: self.selection_action('cut'),
            '<Control-v>': lambda: self.selection_action('paste'),
            '<Return>': lambda: self.viewport.finish(),
            '<Escape>': lambda: self.viewport.finish(cancel=True),
        }.items():
            self.bind(sequence, lambda event, action=action: (self.active_voxel.dispatch_key(event) if self.active_voxel else self._shortcut(action)) if accepts_editor_shortcuts(event) else None)
        self.bind('<KeyPress>', self._physical_shortcut)
        self.bind('<KeyPress>', self._hotkey_pressed, add='+')

    def show_mode_menu(self,button,menu,index):
        voxel=self.active_voxel
        if not voxel:
            menu.tk_popup(button.winfo_rootx(),button.winfo_rooty()+button.winfo_height())
            return
        current=self._popup_menu()
        groups=[
            [(tr('menu.undo'),lambda:voxel.history()),(tr('menu.redo'),lambda:voxel.history(True)),
             ('Выделить всё',voxel.select_all),('Снять выделение',voxel.clear_selection),
             (tr('menu.settings'),self.show_settings)],
            [('Экспорт OBJ',voxel.export),('Создать шаблон',voxel.create_template)],
            [(tr('menu.zoom_in'),lambda:voxel.scale(1.12)),(tr('menu.zoom_out'),lambda:voxel.scale(1/1.12)),
             (tr('menu.fit'),voxel.reset_view),(tr('menu.center'),voxel.reset_view),
             ('Настройки сетки',voxel.configure_grid),(tr('sketch.open'),self.open_sketch),('История',self.show_history)]
        ]
        for label,action in groups[index]:
            current.add_command(label=label,command=action)
        if index==2:
            current.add_checkbutton(label='Сетка',variable=voxel.grid_enabled,command=voxel.schedule_draw)
        current.tk_popup(button.winfo_rootx(),button.winfo_rooty()+button.winfo_height())

    @property
    def active_voxel(self):
        return self.voxel_tabs.get(self.notebook.select()) if hasattr(self,'notebook') else None

    def open_voxel_mode(self, path=None, data=None):
        from .voxel_ui import VoxelWindow
        if path:
            path=Path(path).resolve()
            for key,frame in self.voxel_tabs.items():
                if frame.path and frame.path.resolve()==path:
                    self.notebook.select(key)
                    return
        frame=VoxelWindow(self.notebook,self)
        if path:
            try:
                if data is None:
                    data = json.loads(path.read_text(encoding='utf-8-sig'))
                frame.set_text(data)
                frame.path=path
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

    def _popup_menu(self):
        return tk.Menu(self, tearoff=False, bg=RAISED, fg=TEXT, activebackground=ACCENT,
                       activeforeground='#ffffff', bd=1, relief='flat', font=('Segoe UI', 10))

    def change_language(self, code: str) -> None:
        selected = localization.set_language(code)
        self.settings = replace(self.settings, language=selected)
        try:
            self.settings_store.save(self.settings)
        except OSError:
            pass
        self.title(tr('app.title'))
        self.header.destroy()
        self._make_menu()
        for tool in self.tool_titles:
            self.tool_titles[tool] = tr(f'tools.{tool}')
        self._update_tooltips()
        self.palette_title.configure(text=tr('palette.title'))
        for panel in self.sketch_panels.values():
            panel.refresh_text()
        for _, viewport in self.tabs.values():
            viewport.canvas.itemconfigure('placeholder', text=tr('viewport.placeholder'))
        self.empty_viewport.canvas.itemconfigure('placeholder', text=tr('viewport.placeholder'))
        if self.settings_window is not None and self.settings_window.winfo_exists():
            self._close_settings()
            self.show_settings()
        self._tab_changed()

    def _show_file_menu(self):
        self._populate_recent_menu()
        self.file_menu.delete(0, 'end')
        self.file_menu.add_command(label=tr('menu.open'), command=self.load_file)
        self.file_menu.add_cascade(label=tr('menu.recent'), menu=self.recent_menu)
        for mode,create,load in [('2D',self.create_document,self.load_file),('3D',self.open_voxel_mode,self.load_voxel_file)]:
            submenu=self._popup_menu()
            submenu.add_command(label='Создать проект',command=create)
            submenu.add_command(label='Открыть JSON',command=load)
            self.file_menu.add_cascade(label=mode,menu=submenu)
        self.file_menu.add_separator()
        self.file_menu.add_command(label=tr('menu.save'), command=self.save_file)
        self.file_menu.add_command(label=tr('menu.save_as'),
                                   command=lambda: self.save_file(save_as=True))
        self.file_menu.add_separator()
        if self.active_voxel:
            self.file_menu.add_command(label='Экспорт OBJ',command=self.active_voxel.export)
        else:
            self.file_menu.add_cascade(label=tr('menu.export_image'), menu=self.export_menu)
        self.file_menu.add_command(label='Закрыть проект',command=self.close_tab)
        self.file_menu.add_separator()
        self.file_menu.add_command(label=tr('menu.exit'), command=self.request_exit)
        self.file_menu.tk_popup(self.file_menu_button.winfo_rootx(),
                                self.file_menu_button.winfo_rooty() + self.file_menu_button.winfo_height())

    def show_resize_dialog(self) -> None:
        document = self.document
        if document is None:
            messagebox.showinfo(tr('dialogs.no_image'), tr('messages.no_image'), parent=self)
            return
        dialog = tk.Toplevel(self)
        dialog.title(tr('image.resize'))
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
                if not (1 <= new_width <= 4096 and 1 <= new_height <= 4096 and
                        new_width * new_height <= 2_000_000):
                    raise ValueError
                horizontal, vertical = anchor.get().split(':')
                self.resize_document(new_width, new_height, (horizontal, vertical))
            except ValueError:
                messagebox.showerror(tr('image.resize'), tr('messages.resize_image_invalid'), parent=dialog)
                return
            dialog.destroy()

        buttons = ttk.Frame(form)
        buttons.grid(row=3, column=0, columnspan=3, sticky='e', pady=(16, 0))
        ttk.Button(buttons, text=tr('image.cancel'), command=dialog.destroy).pack(side='right')
        ttk.Button(buttons, text=tr('image.apply'), style='Accent.TButton', command=submit).pack(
            side='right', padx=(0, 8))
        dialog.bind('<Return>', lambda event: submit())
        dialog.bind('<Escape>', lambda event: dialog.destroy())
        width_input.focus_set()

    def resize_document(self, width: int, height: int, anchor=('center', 'center')) -> None:
        viewport = self.viewport
        if viewport.editor is None:
            return
        viewport.editor.resize_canvas(width, height, anchor)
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

    def _populate_recent_menu(self):
        self.recent_menu.delete(0, 'end')
        if not self.settings.recent_files:
            self.recent_menu.add_command(label=tr('menu.no_recent'), state='disabled')
            return
        for raw_path in self.settings.recent_files:
            path = Path(raw_path)
            label = f'{path.name} — {path.parent}'
            self.recent_menu.add_command(label=label, command=lambda path=path: self.open_recent(path))

    def _physical_shortcut(self, event):
        if self.active_voxel or not accepts_editor_shortcuts(event):
            return None
        # Windows virtual key codes remain stable under Russian keyboard layouts.
        if sys.platform != 'win32' or not event.state & 4:
            return None
        shift = bool(event.state & 1)
        actions = {
            83: lambda: self.save_file(save_as=shift),
            90: lambda: self.history_action('redo' if shift else 'undo'),
            89: lambda: self.history_action('redo'),
            68: lambda: self.viewport.finish(),
            79: self.load_file,
            78: self.create_document,
            87: self.close_tab,
            67: lambda: self.selection_action('copy'),
            88: lambda: self.selection_action('cut'),
            86: lambda: self.selection_action('paste'),
        }
        action = actions.get(event.keycode)
        if action:
            return self._shortcut(action)
        return None

    @staticmethod
    def _canonical_hotkey(value: str) -> str:
        return canonical(value)

    def _event_hotkey(self, event) -> str:
        return event_binding(event)

    def _hotkey_pressed(self, event):
        if not accepts_editor_shortcuts(event):
            return None
        if self.active_voxel:
            return self.active_voxel.dispatch_key(event)
        hotkey = self._event_hotkey(event)
        for action, binding in self.settings.hotkeys.items():
            if binding and self._canonical_hotkey(binding) == hotkey:
                self._run_hotkey_action(action)
                return 'break'
        return None

    def _run_hotkey_action(self, action: str) -> None:
        actions = {
            'export_png': self.export_png,
            'toggle_checkerboard': self._toggle_checkerboard_from_hotkey,
            'fit_image': lambda: self._view_action('fit'),
            'center_image': lambda: self._view_action('center'),
            'zoom_in': self.viewport.zoom_in,
            'zoom_out': self.viewport.zoom_out,
            'select': lambda: self.select_tool('select'),
            'pencil': lambda: self.select_tool('pencil'),
            'eraser': lambda: self.select_tool('eraser'),
            'fill': lambda: self.select_tool('fill'),
            'eyedropper': lambda: self.select_tool('eyedropper'),
            'pan': lambda: self.select_tool('pan'),
        }
        actions[action]()

    def _toggle_checkerboard_from_hotkey(self) -> None:
        self.checkerboard_enabled.set(not self.checkerboard_enabled.get())
        self.toggle_checkerboard()

    def _shortcut(self, action):
        action()
        return "break"

    def _make_ui(self) -> None:
        container = ttk.Frame(self)
        self.editor_frame = container
        container.pack(fill='both', expand=True)

        body = ttk.Frame(container)
        body.pack(fill='both', expand=True)
        panes = tk.PanedWindow(body, orient='horizontal', bg=BG, bd=0, sashwidth=9,
                               sashrelief='flat', showhandle=False, opaqueresize=True)
        panes.pack(fill='both', expand=True, padx=10, pady=(3, 7))
        self.editor_panes = panes
        self._palette_mode = None
        self._palette_widths = {'2D': 200, '3D': 320}
        self._palette_width_adjustment = None
        self._palette_dragging = False
        self.workspace = ttk.Frame(panes)
        self.palette_sidebar = ttk.Frame(panes)
        self.sketch_panels: dict[str, SketchPanel] = {}
        self._shown_sketch = None
        self._sketch_height_adjustment = None
        self.inspector_bar = ttk.Frame(self.palette_sidebar)
        self.inspector_bar.pack(fill='x', pady=(36, 7))
        self.sketch_split = tk.PanedWindow(self.palette_sidebar, orient='vertical', bg=BG, bd=0,
                                          sashwidth=9, sashrelief='flat', opaqueresize=True)
        self.sketch_split.pack(fill='both', expand=True)
        self.palette_controls = ttk.Frame(self.sketch_split)
        self.sketch_area = ttk.Frame(self.sketch_split)
        self.sketch_split.add(self.palette_controls, stretch='always')
        self.palette_title = ttk.Button(self.inspector_bar, text=tr('palette.title'),
                                        style='Selected.Inspector.TButton', command=self._show_palette)
        self.palette_title.pack(side='left', padx=(0, 3))
        self.templates_button = ttk.Button(self.inspector_bar, text='Шаблоны', style='Inspector.TButton',
                                           command=lambda: self.active_voxel.show_templates(self.templates_button))
        self.properties_button = ttk.Button(self.inspector_bar, text='Свойства', style='Inspector.TButton',
                                            command=self._show_inspector_properties)
        self._shown_voxel = None
        self.palette_panel = PalettePanel(self.palette_controls, self.select_color, self.add_palette_color,
                                          self.delete_palette_color, self.edit_palette_color,
                                          self.activate_eyedropper, self.choose_palette_color)
        self.palette_panel.pack(fill='both', expand=True)
        panes.add(self.workspace, minsize=300, stretch='always')
        panes.add(self.palette_sidebar, minsize=180, width=200, stretch='never')
        panes.bind('<Configure>', self._schedule_palette_width_limit, add='+')
        panes.bind('<ButtonPress-1>', self._begin_palette_resize, add='+')
        panes.bind('<ButtonRelease-1>', self._end_palette_resize, add='+')
        self.notebook = ClosableNotebook(self.workspace, on_close=self.close_tab)
        self.notebook.bind('<<NotebookTabChanged>>', self._tab_changed)
        self.empty_viewport = PixelViewport(self.workspace, self.settings.background_color)
        self.empty_viewport.set_checkerboard(self.settings.checkerboard_background)
        self.empty_viewport.pack(fill='both', expand=True)
        self.tool_panel = FloatingToolPanel(self.workspace)
        tools = self.tool_panel.content
        self.tool_buttons = {}
        resource_root = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent.parent))
        assets = resource_root / 'assets' / 'icons'
        for index, tool in enumerate(('select', 'pencil', 'eraser', 'fill', 'eyedropper', 'pan') + SHAPE_TOOLS):
            title = tr(f'tools.{tool}')
            button = ToolIconButton(tools, assets / f'{tool}.png',
                                    command=lambda tool=tool: self.select_tool(tool))
            button.grid(row=index % 6, column=index // 6, padx=2, pady=3)
            self.tool_buttons[tool] = button
            self.tool_titles[tool] = title
            self.tool_tooltips[tool] = Tooltip(button, title)
        self.tool_panel.attach(self.empty_viewport.canvas)

        self.select_tool(self.active_tool)
        self._update_tooltips()
        self.palette_panel.update_colors(None, self.current_color)
        self.status = tk.StringVar(value=tr('status.empty'))
        status_bar = ttk.Frame(container, style='Panel.TFrame')
        status_bar.pack(fill='x')
        self.status_label = ttk.Label(status_bar, textvariable=self.status, style='Status.TLabel')
        self.status_label.pack(side='left', fill='x', expand=True)
        self.zoom_controls = ttk.Frame(status_bar, style='Panel.TFrame')
        self.zoom_label = ttk.Label(self.zoom_controls, style='Status.TLabel', width=6, anchor='center')
        self.zoom_label.pack(side='left')
        ttk.Button(self.zoom_controls, text='−', width=2, style='Toolbar.TButton',
                   command=lambda: self.active_voxel.scale(1 / 1.12)).pack(side='left')
        self.zoom_scale = ttk.Scale(self.zoom_controls, from_=-1.9, to=2.1, length=100)
        self.zoom_scale.pack(side='left', padx=4)
        ttk.Button(self.zoom_controls, text='+', width=2, style='Toolbar.TButton',
                   command=lambda: self.active_voxel.scale(1.12)).pack(side='left')

    def _begin_palette_resize(self, event):
        if self.editor_panes.identify(event.x, event.y):
            self._palette_dragging = True
            if self._palette_width_adjustment is not None:
                self.after_cancel(self._palette_width_adjustment)
                self._palette_width_adjustment = None

    def _end_palette_resize(self, event):
        if self._palette_dragging:
            self._palette_dragging = False
            self.after_idle(self._remember_palette_width)

    def _remember_palette_width(self):
        mode = '3D' if self.active_voxel else '2D'
        self._palette_widths[mode] = self.palette_sidebar.winfo_width()
        self._palette_mode = mode
        self._schedule_palette_width_limit()

    def _schedule_palette_width_limit(self, event=None):
        if not self._palette_dragging and self._palette_width_adjustment is None:
            self._palette_width_adjustment = self.after_idle(self._limit_palette_width)

    def _limit_palette_width(self):
        self._palette_width_adjustment = None
        panes = self.editor_panes
        if self._palette_dragging or panes.winfo_width() <= 1 or not self.palette_sidebar.winfo_exists():
            return
        mode = '3D' if self.active_voxel else '2D'
        sash = int(panes.cget('sashwidth'))
        minimum_workspace = 330 if mode == '3D' else 300
        maximum = max(180, panes.winfo_width() - minimum_workspace - sash)
        self._palette_mode = mode
        target = min(max(self._palette_widths[mode], 180), maximum)
        x = panes.winfo_width() - target - sash
        if abs(panes.sash_coord(0)[0] - x) > 1:
            panes.sash_place(0, x, 0)

    def _show_palette(self):
        voxel = self._shown_voxel
        if voxel is None:
            self.palette_panel.pack(fill='both', expand=True)
        else:
            voxel.layer_card.pack_forget()
            self.palette_panel.pack(fill='x', before=voxel.inspector)
        self.palette_title.configure(style='Selected.Inspector.TButton')
        self.properties_button.configure(style='Inspector.TButton')
        self._schedule_sketch_height_limit()

    def _show_inspector_properties(self):
        voxel = self.active_voxel
        if voxel is None:
            return
        self.palette_panel.pack_forget()
        voxel.layer_card.pack(fill='x', before=voxel.inspector)
        self.palette_title.configure(style='Inspector.TButton')
        self.properties_button.configure(style='Selected.Inspector.TButton')
        self._schedule_sketch_height_limit()

    def open_sketch(self):
        key = self.notebook.select()
        if not key:
            messagebox.showinfo(tr('sketch.title'), tr('sketch.no_project'), parent=self)
            return
        panel = self.sketch_panels.get(key)
        if panel and panel.sketch:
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
        if panel is not self._shown_sketch:
            previous = self._shown_sketch
            self._shown_sketch = panel
            if previous is not None:
                previous.pack_forget()
            if previous is None and panel is not None:
                self.sketch_split.paneconfigure(self.palette_controls, stretch='never')
                self.sketch_split.add(self.sketch_area, minsize=56, stretch='always')
            elif panel is None:
                self.sketch_split.forget(self.sketch_area)
                self.sketch_split.paneconfigure(self.palette_controls, stretch='always')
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
        if has_sketch:
            self.update_idletasks()
            minimum = self.palette_controls.winfo_reqheight()
            self.sketch_split.paneconfigure(self.palette_controls, minsize=minimum)
            chrome = self.winfo_height() - self.sketch_split.winfo_height()
            self.minsize(650, max(400, chrome + minimum + 65))
        else:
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

    def _make_settings_ui(self) -> None:
        self.settings_window: tk.Toplevel | None = None
        self.setting_values: dict[str, tk.Variable] = {}
        self._settings_form_renderer: SettingsFormRenderer | None = None
        self._settings_category_content: ttk.Frame | None = None
        self._settings_content_canvas: tk.Canvas | None = None
        self._settings_category_buttons: dict[str, ttk.Button] = {}
        self._settings_hotkeys: dict[str, tk.StringVar] = {}

    def _update_tooltips(self) -> None:
        for tool, tooltip in self.tool_tooltips.items():
            hotkey = self.settings.hotkeys.get(tool, '')
            tooltip.text = f'{self.tool_titles[tool]} ({hotkey})' if hotkey else self.tool_titles[tool]

    def _setting_value(self, field, index: int):
        value = self.settings.get(field.section_code, field.group_code, field.key)
        return value[index] if field.field_type is FieldType.SIZE else value

    def _create_setting_variables(self, window: tk.Toplevel) -> None:
        self.setting_values = {}
        for field in all_fields():
            for index, key in enumerate(field.keys):
                if key in self.setting_values:
                    continue
                value = self._setting_value(field, index)
                variable_type = tk.BooleanVar if field.field_type is FieldType.BOOLEAN else tk.StringVar
                self.setting_values[key] = variable_type(master=window, value=value)
        self._settings_hotkeys = {
            action: self.setting_values[f'hotkeys.{action}']
            for action in DEFAULT_HOTKEYS
        }
        # Compatibility alias for callers that need the checkbox variable directly.
        self._settings_checkerboard = self.setting_values['checkerboard_background']
        self._settings_form_renderer = SettingsFormRenderer(self.setting_values, self._choose_color)

    def _choose_color(self, key: str) -> None:
        current = self.setting_values[key].get().strip()
        try:
            self.winfo_rgb(current)
        except tk.TclError:
            current = getattr(self.settings, key)
        _, color = colorchooser.askcolor(color=current, parent=self.settings_window or self, title=tr('dialogs.choose_color'))
        if color:
            self.setting_values[key].set(color)

    def show_settings(self, category: str = 'appearance') -> None:
        if self.settings_window is not None and self.settings_window.winfo_exists():
            self._show_settings_category(category)
            self.settings_window.deiconify()
            self.settings_window.lift()
            self.settings_window.focus_force()
            return

        window = tk.Toplevel(self)
        self.settings_window = window
        window.title(tr('settings.title'))
        window.geometry('780x500')
        window.minsize(620, 380)
        window.transient(self)
        window.protocol('WM_DELETE_WINDOW', self._close_settings)
        window.update_idletasks()
        self._center_settings_window()

        self._create_setting_variables(window)

        main = ttk.Frame(window)
        main.pack(fill='both', expand=True)
        navigation = ttk.Frame(main, style='Panel.TFrame', width=190)
        navigation.pack(side='left', fill='y')
        navigation.pack_propagate(False)
        ttk.Label(navigation, text=tr('settings.categories'), background=PANEL, foreground=ACCENT_HOVER,
                  font=('Segoe UI Semibold', 11)).pack(anchor='w', padx=14, pady=(16, 8))
        category_scroll = ttk.Scrollbar(navigation, orient='vertical')
        category_scroll.pack(side='right', fill='y', pady=(0, 12))
        category_canvas = tk.Canvas(navigation, bg=PANEL, highlightthickness=0,
                                    yscrollcommand=category_scroll.set)
        category_canvas.pack(fill='both', expand=True, padx=(6, 0), pady=(0, 12))
        category_scroll.configure(command=category_canvas.yview)
        category_list = tk.Frame(category_canvas, bg=PANEL)
        category_list_item = category_canvas.create_window((0, 0), window=category_list, anchor='nw')
        category_list.bind('<Configure>', lambda event: category_canvas.configure(scrollregion=category_canvas.bbox('all')))
        category_canvas.bind('<Configure>', lambda event: category_canvas.itemconfigure(category_list_item, width=event.width))
        category_canvas.bind('<MouseWheel>',
                             lambda event: category_canvas.yview_scroll(-1 if event.delta > 0 else 1, 'units'))
        self._settings_category_buttons = {}
        for schema_category in categories():
            button = ttk.Button(category_list, text=tr(schema_category.title_key), style='Toolbar.TButton',
                                command=lambda key=schema_category.key: self._show_settings_category(key))
            button.pack(fill='x', pady=3)
            self._settings_category_buttons[schema_category.key] = button

        ttk.Separator(main, orient='vertical').pack(side='left', fill='y')
        right = ttk.Frame(main, padding=24)
        right.pack(side='left', fill='both', expand=True)
        content_scroll = ttk.Scrollbar(right, orient='vertical')
        content_scroll.pack(side='right', fill='y')
        content_canvas = tk.Canvas(right, bg=BG, highlightthickness=0,
                                   yscrollcommand=content_scroll.set)
        content_canvas.pack(fill='both', expand=True)
        content_scroll.configure(command=content_canvas.yview)
        settings_content = ttk.Frame(content_canvas)
        content_item = content_canvas.create_window((0, 0), window=settings_content, anchor='nw')
        settings_content.bind('<Configure>',
                              lambda event: content_canvas.configure(scrollregion=content_canvas.bbox('all')))
        content_canvas.bind('<Configure>', lambda event: content_canvas.itemconfigure(content_item, width=event.width))
        self._settings_content_canvas = content_canvas
        content_canvas.bind('<MouseWheel>', self._scroll_settings_content)
        window.bind('<MouseWheel>', self._scroll_settings_content, add='+')
        self._settings_category_content = settings_content
        footer = ttk.Frame(right)
        footer.pack(fill='x', pady=(16, 0))
        ttk.Button(footer, text=tr('settings.cancel'), command=self._close_settings).pack(side='right')
        ttk.Button(footer, text=tr('settings.save'), style='Accent.TButton', command=self.save_settings).pack(side='right', padx=(0, 8))
        self._show_settings_category(category)

    def _center_settings_window(self) -> None:
        window = self.settings_window
        if window is None or not window.winfo_exists():
            return
        window.update_idletasks()
        target_x = self.winfo_rootx() + (self.winfo_width() - window.winfo_width()) // 2
        target_y = self.winfo_rooty() + (self.winfo_height() - window.winfo_height()) // 2
        frame_x = window.winfo_rootx() - window.winfo_x()
        frame_y = window.winfo_rooty() - window.winfo_y()
        window.geometry(f'+{max(0, target_x - frame_x)}+{max(0, target_y - frame_y)}')

    def _scroll_settings_content(self, event):
        canvas = self._settings_content_canvas
        if canvas is None:
            return None
        if canvas.winfo_rootx() <= event.x_root < canvas.winfo_rootx() + canvas.winfo_width() and \
           canvas.winfo_rooty() <= event.y_root < canvas.winfo_rooty() + canvas.winfo_height():
            canvas.yview_scroll(-1 if event.delta > 0 else 1, 'units')
            return 'break'
        return None

    def _show_settings_category(self, category: str) -> None:
        if self._settings_category_content is None or self._settings_form_renderer is None:
            return
        for child in self._settings_category_content.winfo_children():
            child.destroy()
        if self._settings_content_canvas is not None:
            self._settings_content_canvas.yview_moveto(0)
        for name, button in self._settings_category_buttons.items():
            button.configure(style='Accent.TButton' if name == category else 'Toolbar.TButton')
        schema_category = next((item for item in categories() if item.key == category), None)
        if schema_category is None:
            return
        content = self._settings_category_content
        ttk.Label(content, text=tr(schema_category.title_key), style='Section.TLabel').pack(anchor='w', pady=(0, 8))
        if category == 'hotkeys':
            ttk.Label(content, text=tr('settings.hotkeys_hint'), style='Muted.TLabel').pack(anchor='w', pady=(0, 14))
        for schema_group in schema_category.groups:
            group = ttk.LabelFrame(content, text=tr(schema_group.title_key), padding=10)
            group.pack(fill='x', pady=(0, 10))
            for field in schema_group.fields:
                self._settings_form_renderer.render(group, field)
        return
        if category == 'hotkeys':
            self._show_hotkey_settings(self._settings_category_content)
            return
        if category != 'appearance':
            return
        content = self._settings_category_content
        ttk.Label(content, text=tr('settings.appearance'), style='Section.TLabel').pack(anchor='w', pady=(0, 16))
        image = ttk.LabelFrame(content, text=tr('settings.image'), padding=12)
        image.pack(fill='x', pady=(0, 12))
        self._make_color_setting(image, tr('settings.background'), 'background_color')
        ttk.Checkbutton(image, text=tr('settings.checkerboard'),
                        variable=self._settings_checkerboard).pack(anchor='w', pady=(10, 0))
        grid = ttk.LabelFrame(content, text=tr('settings.grid'), padding=12)
        grid.pack(fill='x')
        size_row = ttk.Frame(grid)
        size_row.pack(fill='x', pady=(0, 8))
        ttk.Label(size_row, text=tr('settings.size')).pack(side='left', padx=(0, 12))
        ttk.Spinbox(size_row, from_=1, to=2147483647, width=8,
                    textvariable=self.setting_values['grid_width']).pack(side='left')
        ttk.Label(size_row, text=' × ').pack(side='left')
        ttk.Spinbox(size_row, from_=1, to=2147483647, width=8,
                    textvariable=self.setting_values['grid_height']).pack(side='left')
        ttk.Label(size_row, text=tr('settings.pixels')).pack(side='left')
        self._make_color_setting(grid, tr('settings.line_color'), 'grid_color')

    def _show_hotkey_settings(self, content: ttk.Frame) -> None:
        ttk.Label(content, text=tr('settings.hotkeys'), style='Section.TLabel').pack(anchor='w', pady=(0, 8))
        ttk.Label(content, text=tr('settings.hotkeys_hint'),
                  style='Muted.TLabel').pack(anchor='w', pady=(0, 14))
        groups = [
            (tr('settings.system'), [(tr('settings.export_png'), 'export_png')]),
            (tr('settings.view'), [(tr('settings.toggle_checkerboard'), 'toggle_checkerboard'),
                     (tr('settings.fit'), 'fit_image'), (tr('settings.center'), 'center_image'),
                     (tr('settings.zoom_in'), 'zoom_in'), (tr('settings.zoom_out'), 'zoom_out')]),
            (tr('settings.editor'), [(tr('tools.select'), 'select'), (tr('tools.pencil'), 'pencil'),
                          (tr('tools.eraser'), 'eraser'), (tr('tools.fill'), 'fill'),
                          (tr('tools.eyedropper'), 'eyedropper'), (tr('tools.pan'), 'pan')]),
        ]
        for group_name, bindings in groups:
            group = ttk.LabelFrame(content, text=group_name, padding=10)
            group.pack(fill='x', pady=(0, 10))
            for label, action in bindings:
                row = ttk.Frame(group)
                row.pack(fill='x', pady=2)
                ttk.Label(row, text=label).pack(side='left')
                ttk.Entry(row, width=12, justify='center', textvariable=self._settings_hotkeys[action]).pack(side='right')

    def _close_settings(self) -> None:
        if self.settings_window is not None and self.settings_window.winfo_exists():
            self.settings_window.destroy()
        self.settings_window = None
        self._settings_category_content = None
        self._settings_content_canvas = None

    def show_editor(self) -> None:
        self.deiconify()
        self.lift()

    def _configured_values_from_form(self):
        settings = self.settings
        for field in all_fields():
            raw_values = [self.setting_values[key].get() for key in field.keys]
            if field.field_type is FieldType.SIZE:
                value = [int(value) for value in raw_values]
            elif field.field_type is FieldType.NUMBER:
                value = int(raw_values[0])
            else:
                value = raw_values[0]
            numeric_values = value if isinstance(value, list) else [value]
            if field.field_type in (FieldType.NUMBER, FieldType.SIZE):
                if field.minimum is not None and any(item < field.minimum for item in numeric_values):
                    raise ValueError
                if field.maximum is not None and any(item > field.maximum for item in numeric_values):
                    raise ValueError
            settings = settings.with_value(field.section_code, field.group_code, field.key, value)
        return settings.values

    def save_settings(self) -> None:
        try:
            settings = EditorSettings(
                background_color=self.setting_values["background_color"].get().strip(),
                grid_width=int(self.setting_values["grid_width"].get()),
                grid_height=int(self.setting_values["grid_height"].get()),
                grid_color=self.setting_values["grid_color"].get().strip(),
                checkerboard_background=self.setting_values['checkerboard_background'].get(),
                recent_files=self.settings.recent_files,
                hotkeys={action: value.get() for action, value in self._settings_hotkeys.items()},
                language=self.settings.language,
                values=self._configured_values_from_form(),
            )
        except ValueError:
            messagebox.showerror(tr('dialogs.settings_invalid'), tr('messages.settings_invalid'),
                                 parent=self.settings_window or self)
            return
        try:
            self.settings_store.save(settings)
        except OSError as exc:
            messagebox.showerror(tr('dialogs.settings_save_error'), str(exc), parent=self.settings_window or self)
            return
        self.settings = settings
        self.checkerboard_enabled.set(settings.checkerboard_background)
        self._update_tooltips()
        for viewport in [self.empty_viewport, *(tab[1] for tab in self.tabs.values())]:
            viewport.set_background(settings.background_color)
            viewport.set_grid(settings.grid_width, settings.grid_height, settings.grid_color)
            viewport.set_checkerboard(settings.checkerboard_background)
        self._tab_changed()
        self._close_settings()

    def toggle_checkerboard(self) -> None:
        enabled = self.checkerboard_enabled.get()
        self.settings = replace(self.settings, checkerboard_background=enabled)
        for viewport in [self.empty_viewport, *(tab[1] for tab in self.tabs.values())]:
            viewport.set_checkerboard(enabled)
        try:
            self.settings_store.save(self.settings)
        except OSError:
            # The visual toggle still works if a local settings file cannot be written.
            pass

    def _tab_changed(self, event: tk.Event | None = None) -> None:
        panel=self.palette_panel
        voxel=self.active_voxel
        if voxel is not self._shown_voxel:
            self.palette_panel.pack_forget()
            previous = self._shown_voxel
            if previous is not None and previous.inspector.winfo_exists():
                previous.inspector.pack_forget()
                previous.layer_card.pack_forget()
            self._shown_voxel = voxel
            if voxel is not None:
                self.templates_button.pack(side='left', padx=(0, 3))
                self.properties_button.pack(side='left')
                voxel.inspector.pack(fill='x')
                self.zoom_controls.pack(side='right', padx=(0, 10), before=self.status_label)
                self.zoom_label.configure(textvariable=voxel.zoom_percent)
                self.zoom_scale.configure(variable=voxel.zoom_slider, command=voxel.set_zoom)
            else:
                self.templates_button.pack_forget()
                self.properties_button.pack_forget()
                self.zoom_controls.pack_forget()
                self.zoom_scale.configure(command='', variable='')
                self.zoom_label.configure(textvariable='', text='')
            self._show_palette()
            self._schedule_palette_width_limit()
        self.status_label.configure(textvariable=voxel.status if voxel else self.status)
        self._sync_sketch()
        if voxel:
            self.tool_panel.detach()
            panel.include_transparent=False
            panel.on_select=voxel.palette_select
            panel.on_add=voxel.choose_edit_color
            panel.on_delete=voxel.palette_delete
            panel.on_edit=voxel.palette_edit
            panel.on_eyedropper=lambda:voxel.select_edit_tool('eyedropper')
            panel.on_color_dialog=voxel.choose_edit_color
            voxel.refresh_palette()
            voxel.floating_tools.attach(voxel.canvas)
            voxel.canvas.focus_set()
            return
        panel.include_transparent=True
        panel.on_select=self.select_color
        panel.on_add=self.add_palette_color
        panel.on_delete=self.delete_palette_color
        panel.on_edit=self.edit_palette_color
        panel.on_eyedropper=self.activate_eyedropper
        panel.on_color_dialog=self.choose_palette_color
        self.tool_panel.attach(self.viewport.canvas)
        document = self.document
        self.palette_panel.update_colors(document, self.current_color)
        if document is None:
            self.status.set(tr('status.empty_menu'))
            return
        self.status.set(tr('status.document', width=document.width, height=document.height,
                           name=document.source.name if document.source else document.name))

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
                self.empty_viewport.pack(fill='both',expand=True)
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
            self.empty_viewport.pack(fill="both", expand=True)
        self._tab_changed()

    def _view_action(self, action: str) -> None:
        if action == "fit":
            self.viewport.fit_image()
        else:
            self.viewport.reset_view()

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
        elif action == 'paste' and self.selection_clipboard is not None:
            editor.paste_selection(self.selection_clipboard)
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
            ('paste', 'selection.paste'), ('delete_outside', 'selection.delete_outside'),
            ('cancel', 'selection.cancel'), ('new_canvas', 'selection.new_canvas'),
        ):
            enabled = selected if action not in ('paste',) else self.selection_clipboard is not None
            menu.add_command(label=tr(label_key), state='normal' if enabled else 'disabled',
                             command=lambda action=action: self.selection_action(action, viewport))
        menu.tk_popup(event.x_root, event.y_root)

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

    def open_file(self, path: str | Path) -> None:
        try:
            path = Path(path).resolve()
            raw=json.loads(path.read_text(encoding='utf-8-sig'))
            if project_type(raw) == '3D':
                self.open_voxel_mode(path, raw)
                return
            for tab_id, (opened_document, _) in self.tabs.items():
                if opened_document.source and opened_document.source.resolve() == path:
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

    def show_history(self):
        if self.history_window is None or not self.history_window.winfo_exists():
            self.history_window = HistoryPanel(self)
        else:
            self.history_window.lift()

    def history_action(self, action):
        voxel = self.active_voxel
        if voxel is not None:
            voxel.history(action == 'redo')
            return
        viewport = self.viewport
        if viewport.editor is not None:
            getattr(viewport.editor, action)()
            viewport.refresh()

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
            save_document(replace(document, metadata=metadata), path)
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
        self.destroy()
