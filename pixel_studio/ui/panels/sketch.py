"""Embedded project references and their read-only image viewer."""
import base64
import io
import math
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import ttk

from PIL import Image, ImageOps, ImageTk

from pixel_studio.core.localization import tr
from pixel_studio.ui.panels.palette import Tooltip
from pixel_studio.ui.theme import BG


SKETCH_KEY = 'reference_sketch'
MAX_FILE_SIZE = 24 * 1024 * 1024
MAX_PIXELS = 24_000_000


@dataclass(frozen=True)
class SketchImage:
    name: str
    data: bytes
    image: Image.Image

    @classmethod
    def open(cls, path: Path):
        with path.open('rb') as stream:
            data = stream.read(MAX_FILE_SIZE + 1)
        return cls._decode(path.name, data)

    @classmethod
    def from_project(cls, payload):
        if (not isinstance(payload, dict) or not isinstance(payload.get('name'), str)
                or not isinstance(payload.get('data'), str)):
            raise ValueError(tr('sketch.invalid'))
        data = payload['data']
        if len(data) > 4 * math.ceil(MAX_FILE_SIZE / 3):
            raise ValueError(tr('sketch.too_large'))
        try:
            decoded = base64.b64decode(data, validate=True)
        except ValueError as exc:
            raise ValueError(tr('sketch.invalid')) from exc
        return cls._decode(payload['name'], decoded)

    @classmethod
    def _decode(cls, name, data):
        if len(data) > MAX_FILE_SIZE:
            raise ValueError(tr('sketch.too_large'))
        try:
            with Image.open(io.BytesIO(data)) as source:
                if source.width * source.height > MAX_PIXELS:
                    raise ValueError(tr('sketch.too_large'))
                image = ImageOps.exif_transpose(source).convert('RGBA')
        except Image.DecompressionBombError as exc:
            raise ValueError(tr('sketch.too_large')) from exc
        except OSError as exc:
            raise ValueError(tr('sketch.invalid')) from exc
        return cls(name, data, image)

    def project_data(self):
        return {'name': self.name, 'data': base64.b64encode(self.data).decode('ascii')}


class SketchPanel(ttk.Frame):
    MAX_ZOOM = 32

    def __init__(self, master, eyedropper_active, on_color, on_replace, on_remove):
        super().__init__(master, style='Card.TFrame', padding=1)
        self.sketch = None
        self.dirty = False
        self.zoom = 1.0
        self.center = (0, 0)
        self._drag = None
        self._preview = None
        self.eyedropper_active = eyedropper_active
        self.on_color = on_color

        bar = ttk.Frame(self, style='Panel.TFrame')
        bar.pack(fill='x')
        self.zoom_out = ttk.Button(bar, text='−', width=2, style='Toolbar.TButton',
                                   command=lambda: self.scale(1 / 1.25))
        self.zoom_in = ttk.Button(bar, text='+', width=2, style='Toolbar.TButton',
                                  command=lambda: self.scale(1.25))
        self.zoom_out.pack(side='left')
        self.zoom_in.pack(side='left')
        self.replace_button = ttk.Button(bar, style='Toolbar.TButton', command=on_replace)
        self.replace_button.pack(side='left')
        remove_button = ttk.Button(bar, text='×', width=2, style='Toolbar.TButton', command=on_remove)
        remove_button.pack(side='right')
        self.remove_tip = Tooltip(remove_button, '')
        self.zoom_in_tip = Tooltip(self.zoom_in, '')
        self.zoom_out_tip = Tooltip(self.zoom_out, '')
        self.name_tip = Tooltip(self.replace_button, '')
        self.refresh_text()

        self.canvas = tk.Canvas(self, width=1, height=64, bg=BG, bd=0, highlightthickness=0)
        self.canvas.pack(fill='both', expand=True)
        self._item = self.canvas.create_image(0, 0, anchor='nw')
        self.canvas.bind('<Configure>', lambda event: self.draw())
        self.canvas.bind('<MouseWheel>', lambda event: self._wheel(event, event.delta > 0))
        self.canvas.bind('<Button-4>', lambda event: self._wheel(event, True))
        self.canvas.bind('<Button-5>', lambda event: self._wheel(event, False))
        self.canvas.bind('<ButtonPress-1>', self._left_press)
        self.canvas.bind('<ButtonPress-2>', self._start_pan)
        for button in (1, 2):
            self.canvas.bind(f'<B{button}-Motion>', self._pan)
            self.canvas.bind(f'<ButtonRelease-{button}>', self._end_pan)

    def refresh_text(self):
        self.replace_button.configure(text=tr('sketch.replace'))
        self.remove_tip.text = tr('sketch.remove')
        self.zoom_in_tip.text = tr('menu.zoom_in')
        self.zoom_out_tip.text = tr('menu.zoom_out')

    def set_sketch(self, sketch, *, dirty=False):
        self.sketch = sketch
        self.dirty = dirty
        self.zoom = 1.0
        self._drag = None
        self.name_tip.text = sketch.name if sketch else ''
        if sketch is None:
            self.canvas.itemconfigure(self._item, image='')
            self._preview = None
        else:
            self.center = tuple(length / 2 for length in sketch.image.size)
            self.draw()

    def refresh_tool(self):
        self.canvas.configure(cursor='crosshair' if self.eyedropper_active() else 'fleur')

    def _dimensions(self):
        cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
        width, height = self.sketch.image.size
        fit = min(cw / width, ch / height)
        return (cw, ch), (width, height), fit

    def _layout(self):
        view, source, fit = self._dimensions()
        displayed = tuple(max(1, round(length * fit * self.zoom)) for length in source)
        scale = tuple(length / original for length, original in zip(displayed, source))
        origin = tuple(round((area - length) / 2 if length <= area
                             else max(area - length, min(0, area / 2 - center * factor)))
                       for area, length, center, factor in zip(view, displayed, self.center, scale))
        return view, displayed, scale, origin

    def scale(self, factor, point=None):
        if self.sketch is None:
            return
        view, _, scale, origin = self._layout()
        point = point or tuple(length / 2 for length in view)
        self.zoom = min(self.MAX_ZOOM, max(1.0, self.zoom * factor))
        _, _, new_scale, _ = self._layout()
        self.center = tuple((value - start) / old + (area / 2 - value) / new
                            for value, start, old, area, new in zip(point, origin, scale, view, new_scale))
        self.draw()

    def _wheel(self, event, zoom_in):
        self.scale(1.25 if zoom_in else 1 / 1.25, (event.x, event.y))
        return 'break'

    def _left_press(self, event):
        if not self.eyedropper_active():
            return self._start_pan(event)
        if self.sketch:
            _, size, scale, origin = self._layout()
            x, y = event.x - origin[0], event.y - origin[1]
            if 0 <= x < size[0] and 0 <= y < size[1]:
                self.on_color(self.sketch.image.getpixel((int(x / scale[0]), int(y / scale[1]))))
        return 'break'

    def _start_pan(self, event):
        self._drag = (event.x, event.y)
        return 'break'

    def _pan(self, event):
        if self._drag is not None and self.sketch:
            _, _, scale, _ = self._layout()
            point = (event.x, event.y)
            self.center = tuple(center - (now - old) / factor
                                for center, now, old, factor in zip(self.center, point, self._drag, scale))
            self._drag = point
            self.draw()
        return 'break'

    def _end_pan(self, event):
        self._drag = None
        return 'break'

    def draw(self):
        if self.sketch is None or min(self.canvas.winfo_width(), self.canvas.winfo_height()) < 2:
            return
        (cw, ch), (dw, dh), (sx, sy), (left, top) = self._layout()
        self.center = ((cw / 2 - left) / sx, (ch / 2 - top) / sy)
        x0, y0 = max(0, left), max(0, top)
        x1, y1 = min(cw, left + dw), min(ch, top + dh)
        width, height = self.sketch.image.size
        region = ((x0 - left) / sx, (y0 - top) / sy,
                  min(width, (x1 - left) / sx), min(height, (y1 - top) / sy))
        preview = self.sketch.image.resize((x1 - x0, y1 - y0), Image.Resampling.BILINEAR, box=region)
        self._preview = ImageTk.PhotoImage(preview, master=self.canvas)
        self.canvas.coords(self._item, x0, y0)
        self.canvas.itemconfigure(self._item, image=self._preview)
        self.zoom_out.state(['disabled' if self.zoom <= 1 else '!disabled'])
        self.zoom_in.state(['disabled' if self.zoom >= self.MAX_ZOOM else '!disabled'])
