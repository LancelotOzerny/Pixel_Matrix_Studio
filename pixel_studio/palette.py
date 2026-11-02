"""Compact palette and tooltips using only Tk widgets."""
import tkinter as tk
from tkinter import ttk
from .theme import PANEL, TEXT, ACCENT_HOVER
from .editor import TRANSPARENT


def color_hex(color):
    return '#' + ''.join(f'{v:02X}' for v in color[:3 if color[3] == 255 else 4])


def swatch(canvas, x, y, color, size=26):
    r, g, b, alpha = color
    for yy in range(0, size, 5):
        for xx in range(0, size, 5):
            base = 95 if (xx // 5 + yy // 5) % 2 else 155
            rgb = tuple(round(c * alpha / 255 + base * (255 - alpha) / 255) for c in (r, g, b))
            canvas.create_rectangle(x + xx, y + yy, x + min(xx + 5, size), y + min(yy + 5, size),
                                    fill=color_hex((*rgb, 255)), outline='')


class PalettePanel(ttk.Frame):
    def __init__(self, master, on_select):
        super().__init__(master, width=160, style='Panel.TFrame')
        self.on_select = on_select
        self._state = None
        ttk.Label(self, text='Палитра', background=PANEL).pack(pady=10)
        self.current = tk.Canvas(self, width=140, height=62, bg=PANEL, highlightthickness=0)
        self.current.pack()
        body = ttk.Frame(self)
        body.pack(fill='both', expand=True)
        self.grid_canvas = tk.Canvas(body, width=140, bg=PANEL, highlightthickness=0)
        scroll = ttk.Scrollbar(body, orient='vertical', command=self.grid_canvas.yview)
        self.grid_canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.grid_canvas.pack(side='left', fill='both', expand=True)
        self.grid_canvas.bind('<Button-1>', self._choose)
        self.colors = []

    def update_colors(self, document, selected):
        colors = list(dict.fromkeys([TRANSPARENT] + ([document.palette[s] for row in document.pixels for s in row] if document else [])))
        state = (tuple(colors), selected)
        if state == self._state:
            return
        self._state = state
        self.colors = colors
        self.current.delete('all')
        swatch(self.current, 56, 0, selected)
        self.current.create_text(70, 46, text=color_hex(selected), fill=TEXT)
        canvas = self.grid_canvas
        canvas.delete('all')
        for index, color in enumerate(colors):
            x, y = 6 + (index % 4) * 33, 6 + (index // 4) * 33
            swatch(canvas, x, y, color)
            if color == selected:
                canvas.create_rectangle(x - 2, y - 2, x + 28, y + 28, outline=ACCENT_HOVER, width=2)
        canvas.configure(scrollregion=(0, 0, 140, ((len(colors) + 3) // 4) * 33 + 12))

    def _choose(self, event):
        x, y = event.x - 6, self.grid_canvas.canvasy(event.y) - 6
        if x < 0 or y < 0 or x % 33 > 26 or y % 33 > 26:
            return
        index = int(y // 33) * 4 + int(x // 33)
        if x // 33 < 4 and index < len(self.colors):
            self.on_select(self.colors[index])


class Tooltip:
    def __init__(self, widget, text):
        self.widget, self.text = widget, text
        self.window = None
        widget.bind('<Enter>', self.show)
        widget.bind('<Leave>', self.hide)
        widget.bind('<ButtonPress>', self.hide, add='+')
        widget.bind('<Destroy>', self.hide, add='+')

    def show(self, event):
        self.hide()
        self.window = tk.Toplevel(self.widget)
        self.window.overrideredirect(True)
        self.window.geometry(f'+{self.widget.winfo_rootx() + self.widget.winfo_width()}+{self.widget.winfo_rooty()}')
        tk.Label(self.window, text=self.text, bg=PANEL, fg=TEXT, padx=8, pady=5).pack()

    def hide(self, event=None):
        if self.window is not None:
            self.window.destroy()
            self.window = None
