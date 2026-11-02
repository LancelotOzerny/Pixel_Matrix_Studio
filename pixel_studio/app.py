import tkinter as tk
from dataclasses import replace
from .editor import Editor, BLACK
from .palette import PalettePanel, Tooltip
from .tool_panel import FloatingToolPanel, ToolIconButton
from pathlib import Path
import sys
from tkinter import colorchooser, filedialog, messagebox, ttk

from .exporter import save_png
from .file_drop import FileDropTarget
from .model import PixelDocument
from .notebook import ClosableNotebook
from .parser import PixelFormatError, load_document, save_document
from .settings import EditorSettings, SettingsStore
from .viewport import PixelViewport
from .theme import apply_theme, BG, PANEL, RAISED, TEXT, MUTED, ACCENT, ACCENT_HOVER


class PixelStudioApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Pixel Forge")
        apply_theme(self)
        self._set_window_icon()
        self.geometry("1050x720")
        self.minsize(650, 400)
        self.active_tool = "pencil"
        self.current_color = BLACK
        self.tabs: dict[str, tuple[PixelDocument, PixelViewport]] = {}
        self.settings_store = SettingsStore()
        self.settings = self.settings_store.load()
        self.checkerboard_enabled = tk.BooleanVar(value=self.settings.checkerboard_background)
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
        self.header.pack(side='top', fill='x')
        brand = ttk.Frame(self.header, style='Header.TFrame')
        brand.pack(side='left', padx=(16, 22), pady=9)
        ttk.Label(brand, text='◆', foreground=ACCENT_HOVER,
                  background=PANEL, font=('Segoe UI', 16)).pack(side='left', padx=(0, 8))
        ttk.Label(brand, text='Pixel Forge', style='Title.TLabel').pack(side='left')
        self.file_menu = self._popup_menu()
        self.recent_menu = self._popup_menu()
        self.export_menu = self._popup_menu()
        self.export_menu.add_command(label='PNG', command=self.export_png)
        self.file_menu_button = ttk.Button(self.header, text='Файл  ▾', style='Toolbar.TButton',
                                           command=self._show_file_menu)
        self.file_menu_button.pack(side='left', padx=2, pady=9)
        groups = [
            ('Редактор', [('Отменить     Ctrl+Z', lambda: self.history_action('undo')),
                           ('Повторить     Ctrl+Y', lambda: self.history_action('redo')),
                           ('Настройки', self.show_settings)]),
            ('Вид', [('Шахматный фон', self.toggle_checkerboard, 'check'),
                     (None, None),
                     ('Увеличить', lambda: self.viewport.zoom_in()),
                     ('Уменьшить', lambda: self.viewport.zoom_out()),
                     ('Вписать в окно', lambda: self._view_action('fit')),
                     ('По центру', lambda: self._view_action('center'))]),
        ]
        for title, items in groups:
            button = ttk.Button(self.header, text=title + '  ▾', style='Toolbar.TButton')
            button.pack(side='left', padx=2, pady=9)
            menu = self._popup_menu()
            for item in items:
                label, action = item[:2]
                if label is None:
                    menu.add_separator()
                elif len(item) == 3 and item[2] == 'check':
                    menu.add_checkbutton(label=label, variable=self.checkerboard_enabled, command=action)
                else:
                    menu.add_command(label=label, command=action)
            button.configure(command=lambda b=button, m=menu: m.tk_popup(
                b.winfo_rootx(), b.winfo_rooty() + b.winfo_height()))
        self.bind_all('<Control-o>', lambda event: self.load_file())
        self.bind_all('<Control-w>', lambda event: self.close_tab())
        for sequence, action in {
            '<Control-s>': self.save_file,
            '<Control-Shift-S>': lambda: self.save_file(save_as=True),
            '<Control-z>': lambda: self.history_action('undo'),
            '<Control-y>': lambda: self.history_action('redo'),
            '<Control-Shift-Z>': lambda: self.history_action('redo'),
            '<Control-d>': lambda: self.viewport.finish(),
            '<Return>': lambda: self.viewport.finish(),
            '<Escape>': lambda: self.viewport.finish(cancel=True),
        }.items():
            self.bind(sequence, lambda event, action=action: self._shortcut(action))
        self.bind('<KeyPress>', self._physical_shortcut)

    def _popup_menu(self):
        return tk.Menu(self, tearoff=False, bg=RAISED, fg=TEXT, activebackground=ACCENT,
                       activeforeground='#ffffff', bd=1, relief='flat', font=('Segoe UI', 10))

    def _show_file_menu(self):
        self._populate_recent_menu()
        self.file_menu.delete(0, 'end')
        self.file_menu.add_command(label='Создать', command=self.create_document)
        self.file_menu.add_command(label='Открыть     Ctrl+O', command=self.load_file)
        self.file_menu.add_cascade(label='Недавнее', menu=self.recent_menu)
        self.file_menu.add_separator()
        self.file_menu.add_command(label='Сохранить     Ctrl+S', command=self.save_file)
        self.file_menu.add_command(label='Сохранить как…     Ctrl+Shift+S',
                                   command=lambda: self.save_file(save_as=True))
        self.file_menu.add_separator()
        self.file_menu.add_cascade(label='Экспорт изображения', menu=self.export_menu)
        self.file_menu.add_separator()
        self.file_menu.add_command(label='Выход', command=self.request_exit)
        self.file_menu.tk_popup(self.file_menu_button.winfo_rootx(),
                                self.file_menu_button.winfo_rooty() + self.file_menu_button.winfo_height())

    def _populate_recent_menu(self):
        self.recent_menu.delete(0, 'end')
        if not self.settings.recent_files:
            self.recent_menu.add_command(label='Нет недавних файлов', state='disabled')
            return
        for raw_path in self.settings.recent_files:
            path = Path(raw_path)
            label = f'{path.name} — {path.parent}'
            self.recent_menu.add_command(label=label, command=lambda path=path: self.open_recent(path))

    def _physical_shortcut(self, event):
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
            87: self.close_tab,
        }
        action = actions.get(event.keycode)
        if action:
            return self._shortcut(action)
        return None

    def _shortcut(self, action):
        action()
        return "break"

    def _make_ui(self) -> None:
        container = ttk.Frame(self)
        self.editor_frame = container
        container.pack(fill='both', expand=True)

        body = ttk.Frame(container)
        body.pack(fill='both', expand=True)
        self.palette_panel = PalettePanel(body, self.select_color)
        self.palette_panel.pack(side='right', fill='y', padx=(0, 10), pady=7)
        self.workspace = ttk.Frame(body)
        self.workspace.pack(fill='both', expand=True, padx=10, pady=(3, 7))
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
        for tool, title in [('select', 'Выделение'), ('pencil', 'Карандаш'),
                            ('eraser', 'Ластик'), ('fill', 'Заливка'),
                            ('eyedropper', 'Пипетка'), ('pan', 'Перемещение')]:
            button = ToolIconButton(tools, assets / f'{tool}.png',
                                    command=lambda tool=tool: self.select_tool(tool))
            button.pack(pady=3)
            self.tool_buttons[tool] = button
            Tooltip(button, title)
        self.tool_panel.attach(self.empty_viewport.canvas)

        self.select_tool(self.active_tool)
        self.palette_panel.update_colors(None, self.current_color)
        self.status = tk.StringVar(value='Откройте JSON  •  Колёсико — масштаб  •  Перетаскивание — перемещение')
        ttk.Label(container, textvariable=self.status, style='Status.TLabel').pack(fill='x')

    def _make_settings_ui(self) -> None:
        self.settings_frame = ttk.Frame(self, padding=24)
        ttk.Label(self.settings_frame, text="Настройки", style="Section.TLabel").pack(anchor="w", pady=(0, 16))
        customization = ttk.LabelFrame(self.settings_frame, text="Кастомизация", padding=12)
        customization.pack(fill="x")
        self.setting_values = {
            key: tk.StringVar() for key in ("background_color", "grid_width", "grid_height", "grid_color")
        }

        background = ttk.LabelFrame(customization, text="Фон", padding=10)
        background.pack(fill="x", pady=(0, 12))
        self._make_color_setting(background, "Цвет фона", "background_color")

        grid = ttk.LabelFrame(customization, text="Сетка", padding=10)
        grid.pack(fill="x")
        size_row = ttk.Frame(grid)
        size_row.pack(fill="x", pady=(0, 8))
        ttk.Label(size_row, text="Размер сетки").pack(side="left", padx=(0, 12))
        ttk.Spinbox(size_row, from_=1, to=2147483647, width=8,
                    textvariable=self.setting_values["grid_width"]).pack(side="left")
        ttk.Label(size_row, text=" × ").pack(side="left")
        ttk.Spinbox(size_row, from_=1, to=2147483647, width=8,
                    textvariable=self.setting_values["grid_height"]).pack(side="left")
        ttk.Label(size_row, text=" пикселей").pack(side="left")
        self._make_color_setting(grid, "Цвет линии", "grid_color")

        buttons = ttk.Frame(self.settings_frame)
        buttons.pack(fill="x", pady=16)
        ttk.Button(buttons, text="Сохранить", command=self.save_settings).pack(side="left")
        ttk.Button(buttons, text="Назад", command=self.show_editor).pack(side="left", padx=8)

    def _make_color_setting(self, parent: ttk.Frame, label: str, key: str) -> None:
        row = ttk.Frame(parent)
        row.pack(fill="x")
        ttk.Label(row, text=label).pack(side="left", padx=(0, 12))
        ttk.Entry(row, textvariable=self.setting_values[key], width=12).pack(side="left")
        ttk.Button(row, text="Выбрать…", command=lambda: self._choose_color(key)).pack(side="left", padx=8)

    def _choose_color(self, key: str) -> None:
        current = self.setting_values[key].get().strip()
        try:
            self.winfo_rgb(current)
        except tk.TclError:
            current = getattr(self.settings, key)
        _, color = colorchooser.askcolor(color=current, parent=self, title="Выбрать цвет")
        if color:
            self.setting_values[key].set(color)

    def show_settings(self) -> None:
        for key, variable in self.setting_values.items():
            variable.set(str(getattr(self.settings, key)))
        self.editor_frame.pack_forget()
        self.settings_frame.pack(fill="both", expand=True)

    def show_editor(self) -> None:
        self.settings_frame.pack_forget()
        self.editor_frame.pack(fill="both", expand=True)

    def save_settings(self) -> None:
        try:
            settings = EditorSettings(
                background_color=self.setting_values["background_color"].get().strip(),
                grid_width=int(self.setting_values["grid_width"].get()),
                grid_height=int(self.setting_values["grid_height"].get()),
                grid_color=self.setting_values["grid_color"].get().strip(),
            checkerboard_background=self.checkerboard_enabled.get(),
            )
        except ValueError:
            messagebox.showerror("Некорректные настройки",
                                 "Укажите цвета в формате #RGB или #RRGGBB и положительные целые размеры сетки.",
                                 parent=self)
            return
        try:
            self.settings_store.save(settings)
        except OSError as exc:
            messagebox.showerror("Ошибка сохранения настроек", str(exc), parent=self)
            return
        self.settings = settings
        for viewport in [self.empty_viewport, *(tab[1] for tab in self.tabs.values())]:
            viewport.set_background(settings.background_color)
            viewport.set_grid(settings.grid_width, settings.grid_height, settings.grid_color)
            viewport.set_checkerboard(settings.checkerboard_background)
        self.tool_panel.attach(self.viewport.canvas)
        self.show_editor()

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
        self.tool_panel.attach(self.viewport.canvas)
        document = self.document
        self.palette_panel.update_colors(document, self.current_color)
        if document is None:
            self.status.set("Откройте JSON через меню «Файл» · Колёсико — масштаб · Перетаскивание — перемещение")
            return
        self.status.set(f"[{document.width}x{document.height}] {document.source.name if document.source else document.name}")

    def close_tab(self, tab_id: str | None = None) -> None:
        selected = tab_id if tab_id is not None else self.notebook.select()
        tab = self.tabs.get(selected)
        if tab is not None:
            tab[1].finish()
            if not self._confirm_close(selected):
                return
        tab = self.tabs.pop(selected, None)
        if tab is None:
            return
        self.notebook.forget(selected)
        tab[1].destroy()
        if not self.tabs:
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
            title="Загрузить изображение из JSON", filetypes=[("JSON", "*.json"), ("Все файлы", "*.*")]
        )
        if not path:
            return
        self.open_file(path)

    def create_document(self) -> None:
        dialog = tk.Toplevel(self)
        dialog.title('Создать изображение')
        dialog.configure(bg=BG)
        dialog.resizable(False, False)
        dialog.transient(self)
        dialog.grab_set()
        dialog.geometry(f'+{self.winfo_rootx() + 80}+{self.winfo_rooty() + 80}')
        form = ttk.Frame(dialog, padding=18)
        form.pack(fill='both', expand=True)
        ttk.Label(form, text='Новое изображение', style='Section.TLabel').grid(
            row=0, column=0, columnspan=2, sticky='w', pady=(0, 14))
        width = tk.StringVar(value='16')
        height = tk.StringVar(value='16')
        ttk.Label(form, text='Ширина, px').grid(row=1, column=0, sticky='w', padx=(0, 10), pady=4)
        width_input = ttk.Spinbox(form, from_=1, to=4096, width=10, textvariable=width)
        width_input.grid(row=1, column=1, sticky='ew', pady=4)
        ttk.Label(form, text='Высота, px').grid(row=2, column=0, sticky='w', padx=(0, 10), pady=4)
        ttk.Spinbox(form, from_=1, to=4096, width=10, textvariable=height).grid(row=2, column=1, sticky='ew', pady=4)

        def submit():
            try:
                image_width, image_height = int(width.get()), int(height.get())
                if not (1 <= image_width <= 4096 and 1 <= image_height <= 4096 and image_width * image_height <= 2_000_000):
                    raise ValueError
            except ValueError:
                messagebox.showerror('Создать изображение',
                                     'Укажите размеры от 1 до 4096 пикселей и не более 2 000 000 пикселей всего.',
                                     parent=dialog)
                return
            dialog.destroy()
            self._create_document(image_width, image_height)

        buttons = ttk.Frame(form)
        buttons.grid(row=3, column=0, columnspan=2, sticky='e', pady=(14, 0))
        ttk.Button(buttons, text='Отмена', command=dialog.destroy).pack(side='right')
        ttk.Button(buttons, text='Создать', style='Accent.TButton', command=submit).pack(side='right', padx=(0, 8))
        dialog.bind('<Return>', lambda event: submit())
        dialog.bind('<Escape>', lambda event: dialog.destroy())
        width_input.focus_set()

    def _create_document(self, width: int, height: int) -> None:
        document = PixelDocument(width, height, {'.': (0, 0, 0, 0)},
                                 tuple('.' * width for _ in range(height)), 'Безымянное', None)
        self._show_document(document)

    def _open_dropped_files(self, paths: list[str]) -> None:
        for path in paths:
            if Path(path).suffix.lower() == ".json":
                self.open_file(path)

    def open_recent(self, path: str | Path) -> None:
        path = Path(path)
        if not path.is_file():
            messagebox.showerror('Файл не найден', f'Файл не найден:\n{path}', parent=self)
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
            for tab_id, (opened_document, _) in self.tabs.items():
                if opened_document.source and opened_document.source.resolve() == path:
                    self._add_recent_file(path)
                    self.notebook.select(tab_id)
                    self.show_editor()
                    self._tab_changed()
                    return
            document = load_document(path)
        except (PixelFormatError, OSError, ValueError) as exc:
            messagebox.showerror("Ошибка чтения JSON", str(exc), parent=self)
            return
        self._add_recent_file(path)
        self._show_document(document)

    def _show_document(self, document: PixelDocument) -> None:
        image = document.to_image()
        viewport = PixelViewport(self.notebook, self.settings.background_color)
        viewport.set_checkerboard(self.settings.checkerboard_background)
        viewport.editor = Editor(document)
        viewport.tool = self.active_tool
        viewport.color = self.current_color
        viewport.on_change = lambda: self._editor_changed(viewport)
        viewport.on_color = self.select_color
        viewport.set_grid(self.settings.grid_width, self.settings.grid_height, self.settings.grid_color)
        self.tabs[str(viewport)] = (document, viewport)
        self.notebook.add(viewport, text=document.source.name if document.source else document.name)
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
            messagebox.showinfo("Нет изображения", "Сначала загрузите JSON-файл.", parent=self)
            return
        destination = filedialog.asksaveasfilename(
            title="Сохранить PNG", defaultextension=".png",
            initialfile=f"{document.source.stem if document.source else document.name}.png",
            filetypes=[("PNG", "*.png")]
        )
        if not destination:
            return
        try:
            save_png(document, destination)
        except OSError as exc:
            messagebox.showerror("Ошибка сохранения", str(exc), parent=self)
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

    def select_color(self, color):
        self.current_color = color
        for _, viewport in self.tabs.values():
            viewport.color = color
        self.palette_panel.update_colors(self.document, color)

    def _editor_changed(self, viewport):
        key = str(viewport)
        if key not in self.tabs:
            return
        editor = viewport.editor
        document = editor.document
        self.tabs[key] = (document, viewport)
        name = document.source.name if document.source else document.name
        self.notebook.tab(key, text=name + (' *' if editor.dirty else ''))
        if self.viewport is viewport:
            self._tab_changed()

    def history_action(self, action):
        viewport = self.viewport
        if viewport.editor is not None:
            getattr(viewport.editor, action)()
            viewport.refresh()

    def save_file(self, save_as=False, tab_id=None):
        tab = self.tabs.get(tab_id or self.notebook.select())
        if tab is None:
            return False
        _, viewport = tab
        viewport.finish()
        document = viewport.editor.document
        path = document.source
        if save_as or path is None:
            destination = filedialog.asksaveasfilename(parent=self, title='Сохранить JSON',
                defaultextension='.json', initialfile=path.name if path else document.name + '.json',
                filetypes=[('JSON', '*.json')])
            if not destination:
                return False
            path = Path(destination).resolve()
            if any(key != str(viewport) and doc.source and doc.source.resolve() == path
                   for key, (doc, _) in self.tabs.items()):
                messagebox.showerror('Сохранение JSON', 'Этот файл открыт в другой вкладке.', parent=self)
                return False
        try:
            save_document(document, path)
        except (OSError, ValueError) as exc:
            messagebox.showerror('Ошибка сохранения JSON', str(exc), parent=self)
            return False
        # The path belongs to the tab, including when navigating history.
        editor = viewport.editor
        editor.document = replace(document, source=path)
        editor.undo_stack = [replace(doc, source=path) for doc in editor.undo_stack]
        editor.redo_stack = [replace(doc, source=path) for doc in editor.redo_stack]
        editor.saved = editor.document
        self._editor_changed(viewport)
        return True

    def _confirm_close(self, tab_id):
        document, viewport = self.tabs[tab_id]
        if not viewport.editor.dirty:
            return True
        answer = messagebox.askyesnocancel('Несохранённые изменения',
            f'Сохранить изменения в {document.source.name if document.source else document.name}?', parent=self)
        if answer is None:
            return False
        return not answer or self.save_file(tab_id=tab_id)

    def request_exit(self):
        for key, (_, viewport) in list(self.tabs.items()):
            viewport.finish()
            if not self._confirm_close(key):
                return
        self.destroy()
