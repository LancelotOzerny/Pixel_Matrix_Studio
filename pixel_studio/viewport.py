import tkinter as tk

from PIL import Image, ImageTk


class PixelViewport(tk.Frame):
    MIN_ZOOM = 1
    MAX_ZOOM = 48

    def __init__(self, master: tk.Misc, background_color: str = "#FFF") -> None:
        super().__init__(master, bg=background_color)
        self.canvas = tk.Canvas(self, bg=background_color, highlightthickness=0, cursor="fleur")
        self.canvas.pack(fill="both", expand=True)
        self._original: Image.Image | None = None
        self._preview: ImageTk.PhotoImage | None = None
        self._zoom = 12
        self._image_item: int | None = None
        self._drag_origin: tuple[int, int] | None = None
        self._grid_width = 32
        self._grid_height = 32
        self._grid_color = "#aaa"
        self._bind_events()
        self.canvas.create_text(0, 0, text="Файл → Загрузить JSON", fill="#cdd4e2", font=("Arial", 16), tags="placeholder")
        self.canvas.bind("<Configure>", self._on_resize)
        self.set_background(background_color)

    def set_background(self, color: str) -> None:
        self.configure(bg=color)
        self.canvas.configure(bg=color)
        red, green, blue = self.winfo_rgb(color)
        foreground = "#222222" if (299 * red + 587 * green + 114 * blue) / 1000 > 32767 else "#eeeeee"
        self.canvas.itemconfigure("placeholder", fill=foreground)

    @property
    def zoom(self) -> int:
        return self._zoom

    def set_grid(self, width: int, height: int, color: str) -> None:
        self._grid_width = width
        self._grid_height = height
        self._grid_color = color
        self._draw_grid()

    def _draw_grid(self) -> None:
        self.canvas.delete("grid")
        if self._original is None or self._image_item is None:
            return
        x0, y0 = self.canvas.coords(self._image_item)
        width, height = self._original.size
        x1, y1 = x0 + width * self._zoom, y0 + height * self._zoom
        for x in range(self._grid_width, width, self._grid_width):
            position = x0 + x * self._zoom
            self.canvas.create_line(position, y0, position, y1,
                                    fill=self._grid_color, width=1, tags=("artwork", "grid"))
        for y in range(self._grid_height, height, self._grid_height):
            position = y0 + y * self._zoom
            self.canvas.create_line(x0, position, x1, position,
                                    fill=self._grid_color, width=1, tags=("artwork", "grid"))
        self.canvas.create_rectangle(x0, y0, x1, y1, outline=self._grid_color,
                                     width=1, tags=("artwork", "grid"))

    def set_image(self, image: Image.Image) -> None:
        self._original = image.convert("RGBA")
        self._zoom = min(self.MAX_ZOOM, max(self.MIN_ZOOM, min(16, 600 // max(image.size))))
        self._redraw(center=True)

    def zoom_in(self) -> None:
        self._change_zoom(1)

    def zoom_out(self) -> None:
        self._change_zoom(-1)

    def reset_view(self) -> None:
        if self._original is None:
            return
        self._redraw(center=True)

    def fit_image(self) -> None:
        if self._original is None:
            return
        w = max(self.canvas.winfo_width() - 60, 1)
        h = max(self.canvas.winfo_height() - 60, 1)
        self._zoom = max(self.MIN_ZOOM, min(self.MAX_ZOOM, w // self._original.width, h // self._original.height))
        self._redraw(center=True)

    def _bind_events(self) -> None:
        self.canvas.bind("<ButtonPress-1>", self._start_pan)
        self.canvas.bind("<B1-Motion>", self._pan)
        self.canvas.bind("<ButtonRelease-1>", self._end_pan)
        self.canvas.bind("<ButtonPress-2>", self._start_pan)
        self.canvas.bind("<B2-Motion>", self._pan)
        self.canvas.bind("<ButtonRelease-2>", self._end_pan)
        self.canvas.bind("<MouseWheel>", self._mouse_wheel)
        self.canvas.bind("<Button-4>", lambda event: self._change_zoom(1, (event.x, event.y)))
        self.canvas.bind("<Button-5>", lambda event: self._change_zoom(-1, (event.x, event.y)))

    def _on_resize(self, event: tk.Event) -> None:
        if self._original is None:
            self.canvas.coords("placeholder", event.width / 2, event.height / 2)

    def _redraw(self, center: bool = False, anchor: tuple[float, float] | None = None) -> None:
        if self._original is None:
            return
        old_item = self._image_item
        if anchor is None and old_item is not None and not center:
            xy = self.canvas.coords(old_item)
            anchor = (xy[0], xy[1])
        self.canvas.delete("all")
        w, h = self._original.size
        scaled = self._original.resize((w * self._zoom, h * self._zoom), Image.Resampling.NEAREST)
        self._preview = ImageTk.PhotoImage(scaled)
        if center or anchor is None:
            anchor = ((self.canvas.winfo_width() - scaled.width) / 2,
                      (self.canvas.winfo_height() - scaled.height) / 2)
        self._image_item = self.canvas.create_image(*anchor, image=self._preview, anchor="nw", tags="artwork")
        self._draw_grid()

    def _change_zoom(self, delta: int, focal: tuple[int, int] | None = None) -> None:
        if self._original is None:
            return
        old_zoom = self._zoom
        self._zoom = max(self.MIN_ZOOM, min(self.MAX_ZOOM, self._zoom + delta))
        if self._zoom == old_zoom:
            return
        if focal is None:
            focal = (self.canvas.winfo_width() // 2, self.canvas.winfo_height() // 2)
        if self._image_item is None:
            self._redraw(center=True)
            return
        x0, y0 = self.canvas.coords(self._image_item)
        image_x, image_y = (focal[0] - x0) / old_zoom, (focal[1] - y0) / old_zoom
        anchor = (focal[0] - image_x * self._zoom, focal[1] - image_y * self._zoom)
        self._redraw(anchor=anchor)

    def _mouse_wheel(self, event: tk.Event) -> None:
        self._change_zoom(1 if event.delta > 0 else -1, (event.x, event.y))

    def _start_pan(self, event: tk.Event) -> None:
        self._drag_origin = (event.x, event.y)

    def _pan(self, event: tk.Event) -> None:
        if self._drag_origin is None or self._image_item is None:
            return
        self.canvas.move("artwork", event.x - self._drag_origin[0], event.y - self._drag_origin[1])
        self._drag_origin = (event.x, event.y)

    def _end_pan(self, event: tk.Event) -> None:
        self._drag_origin = None
