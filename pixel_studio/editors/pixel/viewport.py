import tkinter as tk
import math
from itertools import groupby

from pixel_studio.editors.pixel.editor import BLACK, SHAPE_TOOLS, TRANSPARENT, shape_points
from pixel_studio.core.localization import tr
from pixel_studio.theme import BORDER

from PIL import Image, ImageColor, ImageTk


class PixelViewport(tk.Frame):
    MIN_ZOOM = 1
    MAX_ZOOM = 48
    CHECKER_LIGHT = "#464650"
    CHECKER_DARK = "#34343E"

    def __init__(self, master: tk.Misc, background_color: str = "#FFF") -> None:
        super().__init__(master, bg=background_color, highlightthickness=1,
                         highlightbackground=BORDER, highlightcolor=BORDER)
        self.canvas = tk.Canvas(self, bg=background_color, highlightthickness=0, cursor="fleur")
        self.canvas.pack(fill="both", expand=True)
        self.editor = None
        self.tool = "pencil"
        self.color = BLACK
        self.on_change = lambda: None
        self.on_color = lambda color: None
        self.on_palette_pick = lambda color: False
        self.on_selection_menu = lambda event: None
        self._gesture = None
        self._last_pixel = None
        self._shape_end = None
        self._original: Image.Image | None = None
        self._preview: ImageTk.PhotoImage | None = None
        self._selection_preview: ImageTk.PhotoImage | None = None
        self._checker_preview: ImageTk.PhotoImage | None = None
        self._rendered_document = None
        self._zoom = 12
        self._image_item: int | None = None
        self._rendered_origin = (0, 0)
        self._clipped_preview = False
        self._visible_box = (0, 0, 0, 0)
        self._needs_center = False
        self._view_centered = True
        self._canvas_size = (1, 1)
        self._drag_origin: tuple[int, int] | None = None
        self._grid_width = 32
        self._grid_height = 32
        self._grid_color = "#aaa"
        self._checkerboard = True
        self._has_transparency = False
        self._refresh_id: str | None = None
        self._bind_events()
        self.canvas.create_text(0, 0, text=tr("viewport.placeholder"), fill="#cdd4e2", font=("Arial", 16), tags="placeholder")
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

    def set_checkerboard(self, enabled: bool) -> None:
        self._checkerboard = enabled
        self._redraw()

    def _draw_grid(self) -> None:
        self.canvas.delete("grid")
        if self._original is None or self._image_item is None:
            return
        x0, y0 = self.canvas.coords(self._image_item)
        if self._free_grid:
            ox, oy = self._rendered_origin
            width, height = self._canvas_size
            self._draw_world_grid(x0 - ox * self._zoom, y0 - oy * self._zoom, width, height)
            return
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

    @property
    def _free_grid(self):
        return self._rendered_document is not None and self._rendered_document.canvas_mode == "dynamic"

    def _draw_world_grid(self, origin_x, origin_y, width, height):
        step_x = self._grid_width * self._zoom
        step_y = self._grid_height * self._zoom
        for index in range(math.ceil(-origin_x / step_x), math.floor((width - origin_x) / step_x) + 1):
            x = origin_x + index * step_x
            self.canvas.create_line(x, 0, x, height, fill=self._grid_color, tags="grid")
        for index in range(math.ceil(-origin_y / step_y), math.floor((height - origin_y) / step_y) + 1):
            y = origin_y + index * step_y
            self.canvas.create_line(0, y, width, y, fill=self._grid_color, tags="grid")
        for tag in ("selection", "shape_preview"):
            self.canvas.tag_raise(tag)

    def set_image(self, image: Image.Image) -> None:
        self._rendered_document = self.editor.document if self.editor is not None else None
        self._rendered_origin = self._rendered_document.canvas_origin if self._rendered_document else (0, 0)
        self._original = image.convert("RGBA")
        self._has_transparency = (any(color[3] < 255 for color in self._rendered_document.palette.values())
                                  if self._rendered_document is not None else
                                  self._original.getchannel("A").getextrema()[0] < 255)
        self._zoom = min(self.MAX_ZOOM, max(self.MIN_ZOOM, min(16, 600 // max(image.size))))
        self._needs_center = self.canvas.winfo_width() <= 1 or self.canvas.winfo_height() <= 1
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
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._motion)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.canvas.bind("<ButtonPress-3>", self._selection_context_menu)
        self.canvas.bind("<ButtonPress-2>", self._start_pan)
        self.canvas.bind("<B2-Motion>", self._pan)
        self.canvas.bind("<ButtonRelease-2>", self._end_pan)
        self.canvas.bind("<MouseWheel>", self._mouse_wheel)
        self.canvas.bind("<Button-4>", lambda event: self._change_zoom(1, (event.x, event.y)))
        self.canvas.bind("<Button-5>", lambda event: self._change_zoom(-1, (event.x, event.y)))

    def _on_resize(self, event: tk.Event) -> None:
        # Docking can produce several successive Configure events. Use the
        # actual canvas size, and preserve the camera's offset from its center.
        size = (self.canvas.winfo_width(), self.canvas.winfo_height())
        previous = self._canvas_size
        self._canvas_size = size
        if self._original is None:
            self.canvas.coords("placeholder", size[0] / 2, size[1] / 2)
        elif self._needs_center and min(size) > 1:
            self._needs_center = False
            self._redraw(center=True)
        elif self._image_item is not None and min(size) > 1:
            if self._view_centered:
                target = ((size[0] - self._original.width * self._zoom) / 2,
                          (size[1] - self._original.height * self._zoom) / 2)
                x, y = self.canvas.coords(self._image_item)
                self.canvas.move("artwork", target[0] - x, target[1] - y)
                self.canvas.coords(self._image_item, *target)
            elif min(previous) > 1 and size != previous:
                self.canvas.move("artwork", (size[0] - previous[0]) / 2,
                                 (size[1] - previous[1]) / 2)
            if self._clipped_preview:
                self._redraw()
            elif self._free_grid:
                self._draw_grid()

    def _redraw(self, center: bool = False, anchor: tuple[float, float] | None = None) -> None:
        if self._original is None:
            return
        old_item = self._image_item
        if anchor is None and old_item is not None and not center:
            xy = self.canvas.coords(old_item)
            anchor = (xy[0], xy[1])
        self.canvas.delete("all")
        w, h = self._original.size
        if center or anchor is None:
            self._view_centered = True
            self._canvas_size = (self.canvas.winfo_width(), self.canvas.winfo_height())
            anchor = ((self._canvas_size[0] - w * self._zoom) / 2,
                      (self._canvas_size[1] - h * self._zoom) / 2)
        self._clipped_preview = w * h * self._zoom ** 2 > 4_000_000 or w * h > 32_768
        self._draw_bitmap(self._original, anchor)
        self._draw_grid()
        self._draw_selection()
        self._draw_shape_preview()

    def _visible_pixels(self, image, anchor):
        if not self._clipped_preview and image.width * image.height * self._zoom ** 2 <= 4_000_000:
            return 0, 0, image.width, image.height
        x, y = anchor
        zoom = self._zoom
        return (max(0, math.floor(-x / zoom)), max(0, math.floor(-y / zoom)),
                min(image.width, math.ceil((self.canvas.winfo_width() - x) / zoom)),
                min(image.height, math.ceil((self.canvas.winfo_height() - y) / zoom)))

    def _scale_visible(self, image, anchor, box):
        x0, y0, x1, y1 = box
        if x1 <= x0 or y1 <= y0:
            return None, anchor
        tile = self._zoom_tile(image, box)
        return ImageTk.PhotoImage(tile, master=self.canvas), (anchor[0] + x0 * self._zoom, anchor[1] + y0 * self._zoom)

    def _zoom_tile(self, image, box):
        x0, y0, x1, y1 = box
        tile = image.crop(box)
        return tile.resize(((x1 - x0) * self._zoom, (y1 - y0) * self._zoom),
                           Image.Resampling.NEAREST)

    def _draw_bitmap(self, image, anchor):
        self._visible_box = self._visible_pixels(image, anchor)
        self._draw_checkerboard(anchor)
        self._preview, position = self._scale_visible(image, anchor, self._visible_box)
        if self._clipped_preview:
            # Keep a logical image anchor even when the visible bitmap is only a tile.
            self._image_item = self.canvas.create_image(*anchor, tags="artwork")
            if self._preview is not None:
                self.canvas.create_image(*position, image=self._preview, anchor="nw", tags="artwork")
        else:
            self._image_item = self.canvas.create_image(*anchor, image=self._preview,
                                                        anchor="nw", tags="artwork")

    def _update_preview_rows(self, span):
        if self._preview is None or span is None:
            return
        left, top, right, bottom = self._visible_box
        start, end = max(top, span[0]), min(bottom, span[1])
        if start >= end:
            return
        tile = self._zoom_tile(self._original, (left, start, right, end))
        if (start, end) == (top, bottom):
            self._preview.paste(tile)
        else:
            changed = ImageTk.PhotoImage(tile, master=self.canvas)
            self.tk.call(str(self._preview), "copy", str(changed), "-to", 0,
                         (start - top) * self._zoom, "-compositingrule", "set")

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
        self._view_centered = False
        self._redraw(anchor=anchor)

    def _mouse_wheel(self, event: tk.Event) -> None:
        self._change_zoom(1 if event.delta > 0 else -1, (event.x, event.y))

    def _draw_checkerboard(self, anchor):
        """Draw a single bitmap behind the visible part of the image."""
        self._checker_preview = None
        if not self._checkerboard or not self._has_transparency or self._zoom < 2:
            return
        left, top, right, bottom = self._visible_box
        if right <= left or bottom <= top:
            return
        step = math.ceil(8 / self._zoom)
        ox, oy = self._rendered_origin if self._free_grid else (0, 0)
        colors = tuple(bytes(ImageColor.getrgb(color)) for color in (self.CHECKER_LIGHT, self.CHECKER_DARK))
        rows = [b"".join(colors[((x + ox) // step + parity) % 2] for x in range(left, right))
                for parity in (0, 1)]
        checker = Image.frombytes("RGB", (right - left, bottom - top),
                                  b"".join(rows[((y + oy) // step) % 2] for y in range(top, bottom)))
        box = (0, 0, checker.width, checker.height)
        position = (anchor[0] + left * self._zoom, anchor[1] + top * self._zoom)
        self._checker_preview, position = self._scale_visible(checker, position, box)
        self.canvas.create_image(*position, image=self._checker_preview, anchor="nw", tags=("artwork", "checker"))

    def _start_pan(self, event: tk.Event) -> None:
        if self.editor is not None and self._gesture in ("pencil", "eraser"):
            self.editor.commit()
            self._gesture = None
            self.refresh()
        self._drag_origin = (event.x, event.y)

    def _pan(self, event: tk.Event) -> None:
        if self._drag_origin is None or self._image_item is None:
            return
        dx, dy = event.x - self._drag_origin[0], event.y - self._drag_origin[1]
        if dx or dy:
            self._view_centered = False
            self.canvas.move("artwork", dx, dy)
            if self._clipped_preview:
                self._redraw()
            elif self._free_grid:
                self._draw_grid()
        self._drag_origin = (event.x, event.y)

    def _end_pan(self, event: tk.Event) -> None:
        self._drag_origin = None


    def pixel_at(self, event):
        x0, y0 = self.canvas.coords(self._image_item)
        ox, oy = self.editor.document.canvas_origin if self.editor is not None else self._rendered_origin
        return (math.floor((event.x - x0) / self._zoom) + self._rendered_origin[0] - ox,
                math.floor((event.y - y0) / self._zoom) + self._rendered_origin[1] - oy)

    def destroy(self):
        if self._refresh_id is not None:
            self.after_cancel(self._refresh_id)
            self._refresh_id = None
        super().destroy()

    def refresh(self, deferred: bool = False):
        """Redraw mouse strokes at a stable cadence instead of for every raw event."""
        if self.editor is None:
            return
        if deferred:
            if self._refresh_id is None:
                self._refresh_id = self.after(16, self._flush_refresh)
            return
        if self._refresh_id is not None:
            self.after_cancel(self._refresh_id)
            self._refresh_id = None
        self._flush_refresh()

    def _flush_refresh(self):
        self._refresh_id = None
        if self.editor is not None:
            document = self.editor.document
            previous = self._rendered_document
            origin = document.canvas_origin
            geometry_changed = (previous is None or origin != self._rendered_origin
                                or (document.width, document.height) != (previous.width, previous.height))
            anchor = None
            if geometry_changed:
                self._view_centered = False
                if self._image_item is not None:
                    x, y = self.canvas.coords(self._image_item)
                    anchor = (x + (origin[0] - self._rendered_origin[0]) * self._zoom,
                              y + (origin[1] - self._rendered_origin[1]) * self._zoom)

            changed_rows = None
            if previous is None:
                self._original = document.to_image()
            elif document is not previous:
                self._original, changed_rows = document.update_image(self._original, previous)
            # A checkerboard under fully opaque pixels is invisible. Its need can be
            # determined from the palette without scanning the full alpha channel.
            transparency = any(color[3] < 255 for color in document.palette.values())
            redraw = (geometry_changed or transparency != self._has_transparency
                      or document.canvas_mode != previous.canvas_mode)
            self._rendered_origin = origin
            self._rendered_document = document
            self._has_transparency = transparency
            if redraw:
                self._redraw(anchor=anchor)
            else:
                self._update_preview_rows(changed_rows)
                self._draw_selection()
                self._draw_shape_preview()
            self.on_change()

    def _draw_selection(self):
        self.canvas.delete("selection")
        if self.editor is None or self.editor.selection is None:
            return
        x0, y0 = self.canvas.coords(self._image_item)
        dx, dy = self.editor.move_offset
        a, b, c, d = self.editor.selection
        if self.editor.floating_colors is not None or (dx, dy) != (0, 0):
            colors = self.editor.selection_colors()
            image = Image.new('RGBA', (c - a, d - b))
            image.putdata([color for row in colors for color in row])
            anchor = (x0 + (a + dx) * self._zoom, y0 + (b + dy) * self._zoom)
            self._selection_preview, position = self._scale_visible(
                image, anchor, self._visible_pixels(image, anchor))
            if self._selection_preview is not None:
                self.canvas.create_image(*position, image=self._selection_preview, anchor='nw',
                                         tags=('artwork', 'selection'))
        self.canvas.create_rectangle(x0 + (a + dx) * self._zoom, y0 + (b + dy) * self._zoom,
                                     x0 + (c + dx) * self._zoom, y0 + (d + dy) * self._zoom,
                                     outline="#ffffff", dash=(4, 4), width=2,
                                     tags=("artwork", "selection"))

    def _selection_context_menu(self, event):
        self.canvas.focus_set()
        if self.editor is not None:
            self.on_selection_menu(event)

    def _shape_endpoint(self, point):
        doc = self.editor.document
        if doc.canvas_mode == 'dynamic':
            start = self._last_pixel
            return tuple(max(s - 4095, min(p, s + 4095)) for p, s in zip(point, start))
        return max(0, min(point[0], doc.width - 1)), max(0, min(point[1], doc.height - 1))

    def _draw_shape_preview(self):
        self.canvas.delete("shape_preview")
        if self._shape_end is None:
            return
        x0, y0 = self.canvas.coords(self._image_item)
        fill = '#%02x%02x%02x' % self.color[:3]
        points = shape_points(self._gesture, self._last_pixel, self._shape_end)
        if self._gesture == 'circle':
            spans = []
            for y, pixels in groupby(points, key=lambda pixel: pixel[1]):
                row = list(pixels)
                spans.append((row[0][0], row[-1][0], y))
        else:
            spans = ((x, x, y) for x, y in points)
        for start, end, y in spans:
            left, top = x0 + start * self._zoom, y0 + y * self._zoom
            right = x0 + (end + 1) * self._zoom
            self.canvas.create_rectangle(left, top, right, top + self._zoom,
                                         fill=fill, outline='', tags=('artwork', 'shape_preview'))

    def _press(self, event):
        self.canvas.focus_set()
        if self.tool == "pan":
            self._start_pan(event)
            self._gesture = "pan"
            return
        if self.editor is None or self._image_item is None or self._drag_origin is not None:
            return
        point = self.pixel_at(event)
        x, y = point
        doc = self.editor.document
        inside = 0 <= x < doc.width and 0 <= y < doc.height
        selection = self.editor.selection
        dx, dy = self.editor.move_offset
        on_selection = (self.tool == "select" and selection is not None
                        and selection[0] + dx <= x < selection[2] + dx
                        and selection[1] + dy <= y < selection[3] + dy)
        if (not inside and not on_selection
                and (doc.canvas_mode != 'dynamic' or self.tool not in (*SHAPE_TOOLS, 'pencil'))):
            return
        if inside and self.on_palette_pick(doc.palette[doc.pixels[y][x]]):
            self.refresh()
            return
        if self.tool == "select":
            if on_selection:
                self._gesture = "move"
                self._move_start = self.editor.move_offset
            else:
                self.editor.finish_selection()
                point = self.pixel_at(event)
                self.editor.select(point, point)
                self._gesture = "select"
            self._last_pixel = point
        else:
            self.editor.finish_selection()
            point = self.pixel_at(event)
            x, y = point
            doc = self.editor.document
            if self.tool == "eyedropper":
                if 0 <= x < doc.width and 0 <= y < doc.height:
                    self.on_color(doc.palette[doc.pixels[y][x]])
            elif self.tool == "fill":
                self.editor.begin()
                self.editor.fill(x, y, self.color)
                self.editor.commit()
            elif self.tool in SHAPE_TOOLS:
                self._gesture = self.tool
                self._last_pixel = self._shape_end = point
            else:
                self.editor.begin()
                self._gesture = self.tool
                self._last_pixel = tuple(p + o for p, o in zip(point, doc.canvas_origin))
                self.editor.stroke(point, point, TRANSPARENT if self.tool == "eraser" else self.color)
        self.refresh()

    def _motion(self, event):
        if self._gesture == "pan":
            self._pan(event)
            return
        if self.editor is None or self._gesture is None or self._drag_origin is not None:
            return
        point = self.pixel_at(event)
        if self._gesture in SHAPE_TOOLS:
            endpoint = self._shape_endpoint(point)
            if endpoint != self._shape_end:
                self._shape_end = endpoint
                self._draw_shape_preview()
            return
        if self._gesture in ("pencil", "eraser"):
            origin = self.editor.document.canvas_origin
            start = tuple(p - o for p, o in zip(self._last_pixel, origin))
            self.editor.stroke(start, point, TRANSPARENT if self._gesture == "eraser" else self.color)
            self._last_pixel = tuple(p + o for p, o in zip(point, origin))
        elif self._gesture == "select":
            self.editor.select(self._last_pixel, point)
        elif self._gesture == "move":
            self.editor.preview_move(point[0] - self._last_pixel[0] + self._move_start[0],
                                     point[1] - self._last_pixel[1] + self._move_start[1])
        self.refresh(deferred=True)

    def _release(self, event):
        if self._gesture == "pan":
            self._end_pan(event)
        elif self._gesture in SHAPE_TOOLS:
            endpoint = self._shape_endpoint(self.pixel_at(event))
            self._shape_end = None
            self.editor.begin()
            self.editor.draw_shape(self._gesture, self._last_pixel, endpoint, self.color)
            self.editor.commit()
            self.refresh()
        elif self.editor is not None and self._gesture in ("pencil", "eraser"):
            self._motion(event)
            self.editor.commit()
            self.refresh()
        elif self._gesture in ("select", "move"):
            self._motion(event)
            self.refresh()
        self._gesture = None

    def finish(self, cancel=False):
        self._gesture = None
        self._shape_end = None
        if self.editor is not None:
            self.editor.finish_selection(cancel)
            self.refresh()
