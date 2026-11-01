import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, ttk

from .exporter import save_png
from .file_drop import FileDropTarget
from .model import PixelDocument
from .notebook import ClosableNotebook
from .parser import PixelFormatError, load_document
from .settings import EditorSettings, SettingsStore
from .viewport import PixelViewport


class PixelStudioApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Pixel Matrix Studio")
        self.geometry("1050x720")
        self.minsize(650, 400)
        self.tabs: dict[str, tuple[PixelDocument, PixelViewport]] = {}
        self.settings_store = SettingsStore()
        self.settings = self.settings_store.load()
        self._make_menu()
        self._make_ui()
        self._make_settings_ui()
        self.file_drop_target = FileDropTarget(self.workspace, self._open_dropped_files)

    @property
    def document(self) -> PixelDocument | None:
        tab = self.tabs.get(self.notebook.select())
        return tab[0] if tab else None

    @property
    def viewport(self) -> PixelViewport:
        tab = self.tabs.get(self.notebook.select())
        return tab[1] if tab else self.empty_viewport

    def _make_menu(self) -> None:
        menu = tk.Menu(self)
        file_menu = tk.Menu(menu, tearoff=False)
        file_menu.add_command(label="Загрузить JSON…", command=self.load_file, accelerator="Ctrl+O")
        save_menu = tk.Menu(file_menu, tearoff=False)
        save_menu.add_command(label="PNG…", command=self.export_png)
        file_menu.add_cascade(label="Сохранить", menu=save_menu)
        file_menu.add_command(label="Закрыть вкладку", command=self.close_tab, accelerator="Ctrl+W")
        file_menu.add_separator()
        file_menu.add_command(label="Выход", command=self.destroy)
        menu.add_cascade(label="Файл", menu=file_menu)

        editor_menu = tk.Menu(menu, tearoff=False)
        editor_menu.add_command(label="Настройки", command=self.show_settings)
        menu.add_cascade(label="Редактор", menu=editor_menu)

        view_menu = tk.Menu(menu, tearoff=False)
        view_menu.add_command(label="Увеличить", command=lambda: self.viewport.zoom_in())
        view_menu.add_command(label="Уменьшить", command=lambda: self.viewport.zoom_out())
        view_menu.add_command(label="Вписать в окно", command=lambda: self._view_action("fit"))
        view_menu.add_command(label="По центру", command=lambda: self._view_action("center"))
        menu.add_cascade(label="Вид", menu=view_menu)
        self.config(menu=menu)
        self.bind_all("<Control-o>", lambda event: self.load_file())
        self.bind_all("<Control-w>", lambda event: self.close_tab())

    def _make_ui(self) -> None:
        container = ttk.Frame(self, padding=10)
        self.editor_frame = container
        container.pack(fill="both", expand=True)
        self.workspace = ttk.Frame(container)
        self.workspace.pack(fill="both", expand=True)
        self.notebook = ClosableNotebook(self.workspace, on_close=self.close_tab)
        self.notebook.bind("<<NotebookTabChanged>>", self._tab_changed)
        self.empty_viewport = PixelViewport(self.workspace, self.settings.background_color)
        self.empty_viewport.pack(fill="both", expand=True)

        self.status = tk.StringVar(value="Откройте JSON через меню «Файл» · Колёсико — масштаб · Перетаскивание — перемещение")
        ttk.Label(container, textvariable=self.status, foreground="#555555").pack(fill="x", pady=(7, 0))

    def _make_settings_ui(self) -> None:
        self.settings_frame = ttk.Frame(self, padding=20)
        ttk.Label(self.settings_frame, text="Настройки", font=("Arial", 16, "bold")).pack(anchor="w", pady=(0, 16))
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
        self.show_editor()

    def _tab_changed(self, event: tk.Event | None = None) -> None:
        document = self.document
        if document is None:
            self.status.set("Откройте JSON через меню «Файл» · Колёсико — масштаб · Перетаскивание — перемещение")
            return
        self.status.set(f"[{document.width}x{document.height}] {document.source.name}")

    def close_tab(self, tab_id: str | None = None) -> None:
        selected = tab_id if tab_id is not None else self.notebook.select()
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

    def _open_dropped_files(self, paths: list[str]) -> None:
        for path in paths:
            if Path(path).suffix.lower() == ".json":
                self.open_file(path)

    def open_file(self, path: str | Path) -> None:
        try:
            path = Path(path).resolve()
            for tab_id, (opened_document, _) in self.tabs.items():
                if opened_document.source.resolve() == path:
                    self.notebook.select(tab_id)
                    self.show_editor()
                    self._tab_changed()
                    return
            document = load_document(path)
            image = document.to_image()
        except (PixelFormatError, OSError, ValueError) as exc:
            messagebox.showerror("Ошибка чтения JSON", str(exc), parent=self)
            return
        viewport = PixelViewport(self.notebook, self.settings.background_color)
        viewport.set_grid(self.settings.grid_width, self.settings.grid_height, self.settings.grid_color)
        self.tabs[str(viewport)] = (document, viewport)
        self.notebook.add(viewport, text=Path(path).name)
        self.empty_viewport.pack_forget()
        self.notebook.pack(fill="both", expand=True)
        self.notebook.select(viewport)
        self.show_editor()
        self.update_idletasks()
        viewport.set_image(image)
        self._tab_changed()

    def export_png(self) -> None:
        document = self.document
        if document is None:
            messagebox.showinfo("Нет изображения", "Сначала загрузите JSON-файл.", parent=self)
            return
        destination = filedialog.asksaveasfilename(
            title="Сохранить PNG", defaultextension=".png",
            initialfile=f"{document.source.stem}.png",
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
