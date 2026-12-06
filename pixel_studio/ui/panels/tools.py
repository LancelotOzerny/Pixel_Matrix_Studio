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
        self.surface.pack(fill='both', expand=True)
        self.content = tk.Frame(self.surface, bg=PANEL)
        self._content_item = self.surface.create_window(5, 15, window=self.content, anchor='nw')
        self._visible = True
        self._target = None
        self._resize_binding = None
        self._map_binding = None
        self._position = (11, 16)
        self._anchor = 'free'
        self._grid_positions = {}
        self._columns = None
        self._layout_busy = False
        self._destroying = False
        self._drag_origin = None
        self.drag_handlers = None
        self.content.bind('<Configure>', self._layout)
        self.surface.bind('<Configure>', self._layout)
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
        self.configure(bg=PANEL)
        self.surface.configure(bg=PANEL)
        self.content.configure(bg=PANEL)
        self._layout()

    def _layout(self, event=None):
        if self._layout_busy or self._destroying:
            return
        self._layout_busy = True
        try:
            self.reflow()
            if self._anchor == 'free':
                width, height = self.preferred_size('free')
                self.surface.configure(width=width, height=height)
            width = max(1, self.surface.winfo_width())
            self.surface.delete('handle')
            self.surface.create_rectangle(0, 0, width, 15, fill=PANEL, outline='', tags='handle')
            self.surface.create_line(width/2-8, 8, width/2+8, 8, fill=MUTED, tags='handle')
            self._place()
        finally:
            self._layout_busy = False

    def _grid_buttons(self):
        buttons = self.content.grid_slaves()
        for button in buttons:
            if button not in self._grid_positions:
                info = button.grid_info()
                self._grid_positions[button] = (int(info['column']), int(info['row']))
        return sorted(buttons, key=lambda button: self._grid_positions[button])

    @staticmethod
    def column_count(width, count, cell=48):
        return max(1, min(max(1, count), (max(0, width-10))//cell))

    def reflow(self):
        buttons = self._grid_buttons()
        packed = list(self.content.pack_slaves())
        all_buttons = buttons or packed
        if not all_buttons:
            return
        width = self.surface.winfo_width()
        if self._anchor == 'free':
            width = self.preferred_size('free')[0]
        cell = max(48, max(button.winfo_reqwidth()+4 for button in all_buttons))
        cols = self.column_count(width, len(all_buttons), cell)
        # 3D controls use pack for their mode-specific visibility. Arrange
        # them with place inside a fixed-size content frame instead of
        # changing their geometry manager; mode switching retains pack.
        if buttons:
            for index, button in enumerate(buttons):
                row, col = divmod(index, cols)
                info = button.grid_info()
                if int(info['row']) != row or int(info['column']) != col:
                    button.grid_configure(row=row, column=col)
        elif packed:
            # 3D mode switching still owns visibility; its controller uses
            # the same grid helper for the currently visible buttons.
            for index, button in enumerate(packed):
                self._grid_positions[button] = (0, index)
                button.pack_forget()
                button.grid(row=index//cols, column=index%cols, padx=2, pady=3)
        self._columns = cols

    def preferred_size(self, anchor):
        buttons = self._grid_buttons() or self.content.pack_slaves()
        count = max(1, len(buttons))
        cell_w = max([48] + [b.winfo_reqwidth()+4 for b in buttons])
        cell_h = max([48] + [b.winfo_reqheight()+6 for b in buttons])
        cols = count if anchor in ('top', 'bottom') else min(count, 2 if anchor == 'free' else 1)
        return cols*cell_w+10, ((count+cols-1)//cols)*cell_h+21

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
        if event.y > 15:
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
