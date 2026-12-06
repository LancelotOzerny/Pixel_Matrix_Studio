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


class FloatingToolPanel(tk.Frame):
    """Live tool buttons in a movable frame, with an overlay or native dock."""
    def __init__(self, master):
        super().__init__(master, bg=theme.BG, bd=0, highlightthickness=0)
        self.surface = tk.Canvas(self, highlightthickness=0, borderwidth=0, bg=theme.BG)
        self.surface.pack(anchor='nw')
        self.content = tk.Frame(self.surface, bg=PANEL)
        self._content_item = self.surface.create_window(5, 15, window=self.content, anchor='nw')
        self._visible = True
        self._target = None
        self._resize_binding = None
        self._map_binding = None
        self._position = (11, 16)
        self._anchor = 'free'
        self._grid_positions = {}
        self._destroying = False
        self._drag_origin = None
        self.drag_handlers = None
        self.content.bind('<Configure>', self._layout)
        self.surface.bind('<ButtonPress-1>', self._start_drag)
        self.surface.bind('<B1-Motion>', self._drag)
        self.surface.bind('<ButtonRelease-1>', self._end_drag)
        self.surface.tag_bind('handle', '<Enter>', lambda event: self.surface.configure(cursor='fleur'))
        self.surface.tag_bind('handle', '<Leave>', lambda event: self.surface.configure(cursor=''))

    def attach(self, canvas):
        if canvas is not self._target:
            self.detach()
            self._target = canvas
            self._resize_binding = canvas.bind('<Configure>', self._place, add='+')
            self._map_binding = canvas.bind('<Map>', self._place, add='+')
        self.refresh_theme()
        self._place()

    def set_visible(self, visible):
        self._visible = bool(visible)
        if self._visible:
            self._place()
        elif self.winfo_manager() == 'place':
            self.place_forget()

    def detach(self):
        if self._target is not None and self._target.winfo_exists():
            if self._resize_binding:
                self._target.unbind('<Configure>', self._resize_binding)
            if self._map_binding:
                self._target.unbind('<Map>', self._map_binding)
        self._target = None
        self._resize_binding = None
        self._map_binding = None
        if self.winfo_manager() == 'place':
            self.place_forget()

    def destroy(self):
        # The panel is owned by tool_panes, but its voxel document also
        # disposes it. Tk may already have taken a snapshot of its children.
        if self._destroying:
            return
        self._destroying = True
        if not self.winfo_exists():
            return
        self.detach()
        super().destroy()

    def refresh_theme(self):
        self.content.configure(bg=PANEL)
        background = theme.BG
        if self._anchor == 'free' and self._target is not None and self._target.winfo_exists():
            background = self._target.cget('bg')
        self.configure(bg=background)
        self.surface.configure(bg=background)
        self._layout()

    def _layout(self, event=None):
        width = self.content.winfo_reqwidth() + 10
        height = self.content.winfo_reqheight() + 21
        self.surface.configure(width=width, height=height)
        self.surface.delete('chrome')
        radius = 10
        x, y, right, bottom = 1.5, 1.5, width - 2.5, height - 2.5
        self.surface.create_polygon(
            x + radius, y, right - radius, y, right, y, right, y + radius,
            right, bottom - radius, right, bottom, right - radius, bottom,
            x + radius, bottom, x, bottom, x, bottom - radius, x, y + radius, x, y,
            smooth=True, splinesteps=16, fill=PANEL, outline=BORDER, tags='chrome')
        self.surface.tag_lower('chrome', self._content_item)
        self.surface.delete('handle')
        self.surface.create_rectangle(5, 4, width - 5, 14, fill=PANEL, outline='', tags='handle')
        self.surface.create_line(width / 2 - 8, 9, width / 2 + 8, 9, fill=MUTED, tags='handle')
        self._place()

    def _grid_buttons(self):
        buttons = self.content.grid_slaves()
        for button in buttons:
            if button not in self._grid_positions:
                info = button.grid_info()
                self._grid_positions[button] = (int(info['column']), int(info['row']))
        return sorted(buttons, key=lambda button: self._grid_positions[button])

    def reflow(self):
        horizontal = self._anchor in ('top', 'bottom')
        for index, button in enumerate(self._grid_buttons()):
            column, row = self._grid_positions[button]
            button.grid_configure(column=index if horizontal else column,
                                  row=0 if horizontal else row)
        for button in self.content.pack_slaves():
            button.pack_configure(side='left' if horizontal else 'top',
                                  fill='none' if horizontal else 'x', padx=1, pady=1)

    def preferred_size(self, anchor):
        horizontal = anchor in ('top', 'bottom')
        buttons = self._grid_buttons()
        if buttons:
            cells = [(button.winfo_reqwidth()+4, button.winfo_reqheight()+6) for button in buttons]
            if horizontal:
                return sum(w for w,h in cells)+10, max(h for w,h in cells)+21
            cols, rows = {}, {}
            for button, (width,height) in zip(buttons, cells):
                col,row = self._grid_positions[button]
                cols[col] = max(cols.get(col,0), width)
                rows[row] = max(rows.get(row,0), height)
            return sum(cols.values())+10, sum(rows.values())+21
        cells = [(button.winfo_reqwidth()+2, button.winfo_reqheight()+2)
                 for button in self.content.pack_slaves()]
        if not cells:
            return 60, 60
        if horizontal:
            return sum(w for w,h in cells)+10, max(h for w,h in cells)+21
        return max(w for w,h in cells)+10, sum(h for w,h in cells)+21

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
        if anchor != 'free' and self.winfo_manager() == 'place':
            self.place_forget()
        self.reflow()
        self.refresh_theme()

    def _place(self, event=None):
        if self._target is None or not self._visible or self._anchor != 'free':
            return
        # place can register its geometry before the target is mapped.
        # Requiring a mapped canvas loses the overlay when the dock tree
        # is temporarily unmapped and then restored with the same size.
        if not self._target.winfo_exists():
            return
        width, height = self.preferred_size('free')
        tw, th = self._target.winfo_width(), self._target.winfo_height()
        if min(tw, th) <= 1:
            return
        x, y = self._position
        x = max(0, min(x, max(0, tw-width)))
        y = max(0, min(y, max(0, th-height)))
        self._position = (x, y)
        self.place(in_=self._target, x=x, y=y)
        tk.Misc.lift(self)

    def _start_drag(self, event):
        if event.y > 15 or 'handle' not in self.surface.gettags('current'):
            return
        self._drag_origin = (event.x_root, event.y_root, *self._position)
        if self.drag_handlers:
            self.drag_handlers[0](event)

    def _drag(self, event):
        if self._drag_origin is None:
            return
        if self.drag_handlers:
            self.drag_handlers[1](event)
            return
        x, y, panel_x, panel_y = self._drag_origin
        self._position = (panel_x + event.x_root - x, panel_y + event.y_root - y)
        self._place()

    def _end_drag(self, event):
        if self._drag_origin is None:
            return
        self._drag_origin = None
        if self.drag_handlers:
            self.drag_handlers[2](event)
