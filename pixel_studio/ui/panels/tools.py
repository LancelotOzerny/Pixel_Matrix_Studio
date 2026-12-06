"""A compact tool palette placed over the active viewport."""
import tkinter as tk
from pathlib import Path

from PIL import Image, ImageTk
from pixel_studio.ui import theme

from pixel_studio.ui.theme import PANEL, RAISED, HOVER, ACCENT, ACCENT_HOVER, BORDER, MUTED


def load_tool_icon(path, size, *, active=False, master=None):
    with Image.open(path) as source:
        image = source.convert('RGBA').resize((size, size), Image.Resampling.LANCZOS)
    if theme.CURRENT == 'light' and not active:
        tone = image.convert('L').point(lambda value: round(25 + value * 65 / 255))
    else:
        tone = image.convert('L').point(lambda value: round(220 + value * 35 / 255) if active else round(150 + value * 100 / 255))
    return ImageTk.PhotoImage(Image.merge('RGBA', (tone, tone, tone, image.getchannel('A'))), master=master)


class ToolIconButton(tk.Canvas):
    """A larger image button whose artwork can be replaced in assets/icons."""

    SIZE = 42

    def __init__(self, master, icon_path: Path, command):
        super().__init__(master, width=self.SIZE, height=self.SIZE, bg=PANEL,
                         highlightthickness=0, borderwidth=0, cursor='hand2')
        # Source PNG files stay at their native size; only their on-panel presentation is scaled.
        self.icon_path = icon_path
        self.image = load_tool_icon(icon_path, 28, master=self)
        self.active_image = load_tool_icon(icon_path, 28, active=True, master=self)
        self.command = command
        self.active = False
        self._draw()
        self.bind('<ButtonRelease-1>', self._click)
        self.bind('<Enter>', lambda event: self._draw(hover=True))
        self.bind('<Leave>', lambda event: self._draw())

    def refresh_theme(self):
        self.image = load_tool_icon(self.icon_path, 28, master=self)
        self.active_image = load_tool_icon(self.icon_path, 28, active=True, master=self)
        self.configure(bg=PANEL)
        self._draw()

    def set_active(self, active):
        self.active = active
        self._draw()

    def _click(self, event):
        self.command()

    def _draw(self, hover=False):
        self.delete('all')
        fill = ACCENT if self.active else (HOVER if hover else RAISED)
        radius, edge = 5, self.SIZE - 2
        self.create_polygon(
            radius, 1, edge - radius, 1, edge, 1, edge, radius,
            edge, edge - radius, edge, edge, edge - radius, edge,
            radius, edge, 1, edge, 1, edge - radius, 1, radius, 1, 1,
            smooth=True, splinesteps=12, fill=fill,
            outline=ACCENT_HOVER if self.active else BORDER, width=1)
        self.create_image(self.SIZE // 2, self.SIZE // 2, image=self.active_image if self.active else self.image)


class FloatingToolPanel(tk.Canvas):
    def __init__(self, master):
        super().__init__(master, highlightthickness=0, borderwidth=0)
        self.content = tk.Frame(self, bg=PANEL)
        self._content_item = self.create_window(5, 15, window=self.content, anchor='nw')
        self._visible = True
        self._target = None
        self._resize_binding = None
        self._position = (11, 16)
        self._anchor = 'free'
        self.on_position_changed = None
        self._drag_origin = None
        self.content.bind('<Configure>', self._layout)
        self.tag_bind('handle', '<ButtonPress-1>', self._start_drag)
        self.tag_bind('handle', '<B1-Motion>', self._drag)
        self.tag_bind('handle', '<ButtonRelease-1>', self._end_drag)
        self.tag_bind('handle', '<Enter>', lambda event: self.configure(cursor='fleur'))
        self.tag_bind('handle', '<Leave>', lambda event: self.configure(cursor=''))

    def attach(self, canvas):
        if canvas is not self._target:
            if self._target is not None and self._target.winfo_exists():
                self._target.unbind('<Configure>', self._resize_binding)
            self._target = canvas
            self._resize_binding = canvas.bind('<Configure>', self._place, add='+')
        self.configure(bg=canvas.cget('bg'))
        self._place()
        # Canvas.lift raises drawing items, so explicitly raise the widget.
        tk.Misc.lift(self)

    def set_visible(self, visible):
        self._visible = bool(visible)
        if self._visible:
            self._place()
        else:
            self.place_forget()

    def detach(self):
        if self._target is not None and self._target.winfo_exists() and self._resize_binding:
            self._target.unbind('<Configure>', self._resize_binding)
        self._target=None
        self._resize_binding=None
        self.place_forget()

    def refresh_theme(self):
        self.content.configure(bg=PANEL)
        if self._target is not None and self._target.winfo_exists():
            self.configure(bg=self._target.cget('bg'))
        self._layout()

    def _layout(self, event=None):
        width = self.content.winfo_reqwidth() + 10
        height = self.content.winfo_reqheight() + 21
        self.configure(width=width, height=height)
        self.delete('chrome')
        # Keep the entire outline inside the Canvas; otherwise Tk clips right and bottom strokes.
        radius = 10
        x, y, right, bottom = 1.5, 1.5, width - 2.5, height - 2.5
        self.create_polygon(
            x + radius, y, right - radius, y, right, y, right, y + radius,
            right, bottom - radius, right, bottom, right - radius, bottom,
            x + radius, bottom, x, bottom, x, bottom - radius, x, y + radius, x, y,
            smooth=True, splinesteps=16, fill=PANEL, outline=BORDER, tags='chrome')
        self.tag_lower('chrome', self._content_item)
        self.delete('handle')
        self.create_rectangle(5, 4, width - 5, 14, fill=PANEL, outline='', tags='handle')
        self.create_line(width / 2 - 8, 9, width / 2 + 8, 9, fill=MUTED, tags='handle')
        self._place()

    @staticmethod
    def edge_at(x, y, width, height, margin=24):
        if not (0 <= x < width and 0 <= y < height):
            return 'free'
        distances = {'left': x, 'right': width-x, 'top': y, 'bottom': height-y}
        side = min(distances, key=distances.get)
        return side if distances[side] <= margin else 'free'

    def set_placement(self, anchor, xy):
        self._anchor = anchor
        self._position = tuple(xy)
        self._place()

    def _place(self, event=None):
        if self._target is None or not self._visible:
            return
        width, height = self.winfo_reqwidth(), self.winfo_reqheight()
        x, y = self._position
        x = max(0, min(x, max(0, self._target.winfo_width() - width)))
        y = max(0, min(y, max(0, self._target.winfo_height() - height)))
        # Wait for layout before constraining the initial position.
        if self._target.winfo_width() <= 1 or self._target.winfo_height() <= 1:
            return
        if self._anchor == 'left':
            x = 0
        elif self._anchor == 'right':
            x = max(0, self._target.winfo_width()-width)
        elif self._anchor == 'top':
            y = 0
        elif self._anchor == 'bottom':
            y = max(0, self._target.winfo_height()-height)
        self._position = (x, y)
        self.place(in_=self._target, x=x, y=y)
        tk.Misc.lift(self)

    def _start_drag(self, event):
        self._drag_origin = (event.x_root, event.y_root, *self._position)

    def _drag(self, event):
        if self._drag_origin is None:
            return
        x, y, panel_x, panel_y = self._drag_origin
        if abs(event.x_root-x)+abs(event.y_root-y) < 6:
            return
        self._anchor = 'free'
        self._position = (panel_x + event.x_root - x, panel_y + event.y_root - y)
        self._place()

    def _end_drag(self, event):
        origin = self._drag_origin
        self._drag_origin = None
        if origin is None or self._target is None or abs(event.x_root-origin[0])+abs(event.y_root-origin[1]) < 6:
            return
        self._anchor = self.edge_at(event.x_root-self._target.winfo_rootx(),
                                    event.y_root-self._target.winfo_rooty(),
                                    self._target.winfo_width(), self._target.winfo_height())
        self._place()
        if self.on_position_changed is not None:
            self.on_position_changed(self._anchor, self._position)
