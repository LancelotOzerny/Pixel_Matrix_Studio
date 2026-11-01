import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, ttk

from .exporter import save_png
from .model import PixelDocument
from .parser import PixelFormatError, load_document
from .settings import EditorSettings, SettingsStore
from .viewport import PixelViewport


class PixelStudioApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Pixel Matrix Studio")
        self.geometry("1050x720")
        self.minsize(650, 400)
        self.document: PixelDocument | None = None
        self.settings_store = SettingsStore()
        self.settings = self.settings_store.load()
        self._make_menu()
        self._make_ui()
        self._make_settings_ui()

    def _make_menu(self) -> None:
        menu = tk.Menu(self)
        file_menu = tk.Menu(menu, tearoff=False)
        file_menu.add_command(label="Загрузить JSON…", command=self.load_file, accelerator="Ctrl+O")
        save_menu = tk.Menu(file_menu, tearoff=False)
        save_menu.add_command(label="PNG…", command=self.export_png)
        file_menu.add_cascade(label="Сохранить", menu=save_menu)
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

    def _make_ui(self) -> None:
        container = ttk.Frame(self, padding=10)
        self.editor_frame = container
        container.pack(fill="both", expand=True)
        header = ttk.Frame(container)
        header.pack(fill="x", pady=(0, 8))
        ttk.Label(header, text="Рабочая область", font=("Arial", 12, "bold")).pack(side="left")
        ttk.Button(header, text="−", width=3, command=lambda: self.viewport.zoom_out()).pack(side="right", padx=2)
        ttk.Button(header, text="+", width=3, command=lambda: self.viewport.zoom_in()).pack(side="right", padx=2)
        ttk.Button(header, text="По центру", command=lambda: self._view_action("center")).pack(side="right", padx=4)
        ttk.Button(header, text="Вписать", command=lambda: self._view_action("fit")).pack(side="right", padx=4)

        self.viewport = PixelViewport(container, self.settings.background_color)
        self.viewport.set_grid(self.settings.grid_width, self.settings.grid_height, self.settings.grid_color)
        self.viewport.pack(fill="both", expand=True)

        attributes = ttk.LabelFrame(container, text="Атрибуты изображения", padding=10)
        attributes.pack(fill="x", pady=(10, 0))
        self.values = {key: tk.StringVar(value="—") for key in ("width", "height", "colors", "name")}
        for col, (key, label) in enumerate((
            ("width", "Ширина"), ("height", "Высота"),
            ("colors", "Использовано цветов"), ("name", "Название файла")
        )):
            frame = ttk.Frame(attributes)
            frame.grid(row=0, column=col, sticky="ew", padx=10)
            ttk.Label(frame, text=label).pack(anchor="w")
            ttk.Label(frame, textvariable=self.values[key], font=("Arial", 11, "bold")).pack(anchor="w")
            attributes.grid_columnconfigure(col, weight=1 if key == "name" else 0)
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
        self.viewport.set_background(settings.background_color)
        self.viewport.set_grid(settings.grid_width, settings.grid_height, settings.grid_color)
        self.show_editor()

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
        try:
            document = load_document(path)
            image = document.to_image()
        except (PixelFormatError, OSError, ValueError) as exc:
            messagebox.showerror("Ошибка чтения JSON", str(exc), parent=self)
            return
        self.document = document
        self.viewport.set_image(image)
        self.values["width"].set(str(document.width) + " px")
        self.values["height"].set(str(document.height) + " px")
        self.values["colors"].set(str(document.used_color_count))
        self.values["name"].set(document.name)
        self.status.set(f"Загружен: {Path(path).name} · Масштаб: {self.viewport.zoom}×")

    def export_png(self) -> None:
        if self.document is None:
            messagebox.showinfo("Нет изображения", "Сначала загрузите JSON-файл.", parent=self)
            return
        destination = filedialog.asksaveasfilename(
            title="Сохранить PNG", defaultextension=".png",
            initialfile=f"{self.document.source.stem}.png",
            filetypes=[("PNG", "*.png")]
        )
        if not destination:
            return
        try:
            save_png(self.document, destination)
        except OSError as exc:
            messagebox.showerror("Ошибка сохранения", str(exc), parent=self)
            return
        self.status.set(f"Сохранено: {destination} · {self.document.width}×{self.document.height} px")
