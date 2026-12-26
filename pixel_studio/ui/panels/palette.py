"""Palette controls and tooltips for the editor."""
import re
import sys
import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, ttk

from pixel_studio.editors.pixel.editor import TRANSPARENT
from pixel_studio.core.localization import tr
from pixel_studio.ui.theme import ACCENT_HOVER, BORDER, PANEL, TEXT, VIEW_BG
from pixel_studio.ui.panels.tools import load_tool_icon


def color_hex(color):
    return '#' + ''.join(f'{value:02X}' for value in color[:3 if color[3] == 255 else 4])


def parse_hex_color(value):
    digits = value.strip().removeprefix('#')
    if not re.fullmatch(r'[0-9A-Fa-f]{3}(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{5})?', digits):
        return None
    if len(digits) == 3:
        digits = ''.join(component * 2 for component in digits)
    digits += 'FF' if len(digits) == 6 else ''
    return tuple(int(digits[index:index + 2], 16) for index in (0, 2, 4, 6))


def swatch(canvas, x, y, color, size=26, height=None):
    red, green, blue, alpha = color
    height = size if height is None else height
    if alpha == 255:
        canvas.create_polygon(x + 5, y, x + size - 5, y, x + size, y, x + size, y + 5,
                              x + size, y + height - 5, x + size, y + height,
                              x + size - 5, y + height, x + 5, y + height, x, y + height,
                              x, y + height - 5, x, y + 5, x, y,
                              smooth=True, fill=color_hex(color))
        return
    cell = min(8, max(4, size // 16))
    for yy in range(0, height, cell):
        for xx in range(0, size, cell):
            base = 95 if (xx // cell + yy // cell) % 2 else 155
            rgb = tuple(round(component * alpha / 255 + base * (255 - alpha) / 255)
                        for component in (red, green, blue))
            canvas.create_rectangle(x + xx, y + yy, x + min(xx + cell, size), y + min(yy + cell, height),
                                    fill=color_hex((*rgb, 255)), outline='')


class PalettePanel(ttk.Frame):
    """UI only: image data changes are delegated to application callbacks."""

    WIDTH = 200
    COLOR_SIZE = 40
    SWATCH_PADDING = 2
    MIN_GAP = 2
    ADD_COLOR = object()

    def __init__(self, master, on_select, on_add, on_delete, on_edit, on_eyedropper, on_color_dialog, include_transparent=True):
        super().__init__(master, width=self.WIDTH, style='Card.TFrame')
        self.include_transparent=include_transparent
        self.on_select, self.on_add, self.on_delete = on_select, on_add, on_delete
        self.on_edit, self.on_eyedropper, self.on_color_dialog = on_edit, on_eyedropper, on_color_dialog
        self.colors, self.selected, self._state, self._updating_hex = [], TRANSPARENT, None, False
        self._cells, self._columns, self._icons = [], 1, []
        self._add_hovered = self._add_pressed = False
        self._add_release_job = None

        self.current = tk.Canvas(self, height=104, bg=VIEW_BG, highlightthickness=0)
        self.current.pack(fill='x', padx=10, pady=(10, 0))
        self.current.bind('<Configure>', self._resize_current)
        controls = ttk.Frame(self, style='Card.TFrame', borderwidth=0)
        controls.pack(fill='x', padx=10, pady=(8, 0))
        self.hex_value = tk.StringVar(master=self)
        self.hex_entry = ttk.Entry(controls, textvariable=self.hex_value, width=9)
        self.hex_entry.pack(side='left', fill='x', expand=True)
        self.hex_entry.bind('<Return>', self._commit_hex)
        self.hex_entry.bind('<FocusOut>', self._commit_hex)
        self.hex_entry.bind('<<Copy>>', self._copy_entry_hex)
        self.hex_entry.bind('<<Paste>>', self._paste_entry_hex)
        self.hex_entry.bind('<Control-KeyPress>', self._hex_shortcut)
        self.hex_entry.bind('<Button-3>', self._hex_menu)
        ttk.Button(controls, text='⌖', width=2, cursor='hand2', command=lambda:self.on_eyedropper()).pack(side='left', padx=(6, 0))
        self.color_button = ttk.Button(controls, text='◉', width=2, cursor='hand2', command=lambda:self.on_color_dialog())
        self.color_button.pack(side='left', padx=(4, 0))
        eyedropper_icon = self._load_icon('eyedropper.png')
        picker_icon = self._load_icon('color-picker.png')
        self._icons.extend((eyedropper_icon, picker_icon))
        self.eyedropper_button = controls.winfo_children()[-2]
        self.eyedropper_button.configure(image=eyedropper_icon, text='')
        self.color_button.configure(image=picker_icon, text='')
        self._separator().pack(fill='x', padx=10, pady=(5, 10))

        colors_body = ttk.Frame(self, style='Card.TFrame', borderwidth=0)
        colors_body.pack(fill='both', expand=True, padx=10, pady=(0, 8))
        self.grid_canvas = tk.Canvas(colors_body, height=96, width=1, bg=VIEW_BG, highlightthickness=0)
        scroll = ttk.Scrollbar(colors_body, orient='vertical', command=self.grid_canvas.yview)
        self.scrollbar = scroll
        self.grid_canvas.configure(yscrollcommand=scroll.set)
        self.grid_canvas.pack(side='left', fill='both', expand=True)
        self.grid_canvas.bind('<Button-1>', self._choose)
        self.grid_canvas.bind('<Button-3>', self._context_menu)
        self.grid_canvas.bind('<Motion>', self._palette_motion)
        self.grid_canvas.bind('<Leave>', self._palette_leave)
        self.grid_canvas.bind('<Configure>', self._resize_grid)
        for widget in (self.grid_canvas, self.scrollbar):
            widget.bind('<MouseWheel>', self._scroll_colors)
            widget.bind('<Button-4>', self._scroll_colors)
            widget.bind('<Button-5>', self._scroll_colors)
    def _load_icon(self, filename):
        root = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[3]))
        return load_tool_icon(root / 'assets' / 'icons' / filename, 18, master=self)

    def refresh_theme(self):
        self._icons = [self._load_icon('eyedropper.png'), self._load_icon('color-picker.png')]
        self.eyedropper_button.configure(image=self._icons[0])
        self.color_button.configure(image=self._icons[1])
        self._draw_current()
        self._draw_colors()

    def destroy(self):
        if self._add_release_job is not None:
            self.after_cancel(self._add_release_job)
            self._add_release_job = None
        super().destroy()

    def _separator(self):
        return tk.Frame(self, background=BORDER, height=1)

    def update_colors(self, document, selected):
        self.colors = list(dict.fromkeys(([TRANSPARENT] if self.include_transparent else []) + (list(document.palette.values()) if document else [])))
        self.selected = selected
        state = (tuple(self.colors), selected)
        if state != self._state:
            self._state = state
            self._draw_current()
            self._draw_colors()
        self._set_hex(selected)

    def _resize_current(self, event):
        self._draw_current()

    def _resize_grid(self, event):
        self._draw_colors()

    def _draw_current(self):
        self.current.delete('all')
        width, height = self.current.winfo_width(), self.current.winfo_height()
        if width < 12 or height < 12:
            return
        swatch(self.current, 1, 1, self.selected, width - 2, height - 2)

    def _draw_colors(self):
        canvas = self.grid_canvas
        canvas.delete('all')
        width = max(1, canvas.winfo_width())
        cell_size = self.COLOR_SIZE + self.SWATCH_PADDING * 2
        pitch = cell_size + self.MIN_GAP
        full_width = canvas.master.winfo_width()
        full_columns = max(1, (full_width + self.MIN_GAP) // pitch)
        total_colors = len(self.colors) + 1
        rows_without_scrollbar = (total_colors + full_columns - 1) // full_columns
        if rows_without_scrollbar * pitch > canvas.winfo_height():
            self.scrollbar.pack(side='right', fill='y', before=canvas)
        else:
            self.scrollbar.pack_forget()
            canvas.yview_moveto(0)
        self._columns = max(1, (width + self.MIN_GAP) // (cell_size + self.MIN_GAP))
        gap = max(self.MIN_GAP, (width - self._columns * cell_size) / (self._columns + 1))
        self._cells = []
        for index, color in enumerate([*self.colors, self.ADD_COLOR]):
            column, row = index % self._columns, index // self._columns
            x = round(gap + column * (cell_size + gap)) + self.SWATCH_PADDING
            y = row * pitch + self.SWATCH_PADDING
            self._cells.append((x, y, color))
            if color is self.ADD_COLOR:
                canvas.create_rectangle(x, y, x + self.COLOR_SIZE, y + self.COLOR_SIZE,
                                        fill=ACCENT_HOVER if self._add_pressed else VIEW_BG,
                                        outline=ACCENT_HOVER if self._add_hovered else BORDER, width=1)
                canvas.create_text(x + self.COLOR_SIZE / 2, y + self.COLOR_SIZE / 2,
                                   text='+', fill='#ffffff' if self._add_pressed else
                                   ACCENT_HOVER if self._add_hovered else TEXT,
                                   font=('Segoe UI', 16, 'bold'))
                continue
            swatch(canvas, x, y, color, self.COLOR_SIZE)
            if color == self.selected:
                canvas.create_rectangle(x - 2, y - 2, x + self.COLOR_SIZE + 2, y + self.COLOR_SIZE + 2,
                                        outline=ACCENT_HOVER, width=2)
        rows = max(1, (len(self.colors) + self._columns) // self._columns)
        canvas.configure(scrollregion=(0, 0, width, rows * pitch))

    def _scroll_colors(self, event):
        if getattr(event, 'delta', 0):
            direction = -1 if event.delta > 0 else 1
        else:
            direction = -1 if event.num == 4 else 1
        self.grid_canvas.yview_scroll(direction * 3, 'units')
        if self.grid_canvas.yview()[0] <= 0:
            self.grid_canvas.yview_moveto(0)
        return 'break'

    def _set_hex(self, color):
        self._updating_hex = True
        self.hex_value.set(color_hex(color))
        disabled = color == TRANSPARENT
        self.color_button.state(['disabled'] if disabled else ['!disabled'])
        self._updating_hex = False

    def _commit_hex(self, event=None):
        if self._updating_hex:
            return
        color = parse_hex_color(self.hex_value.get())
        if color is None or color == self.selected:
            self._set_hex(self.selected)
        elif self.selected == TRANSPARENT:
            self.on_select(color)
        else:
            self.on_edit(self.selected, color)
        if event is not None and event.keysym == 'Return':
            return 'break'

    def _copy_entry_hex(self, event=None):
        value = self.hex_value.get()
        if self.hex_entry.selection_present():
            start = self.hex_entry.index('sel.first')
            end = self.hex_entry.index('sel.last')
            value = value[start:end]
        self.clipboard_clear()
        self.clipboard_append(value)
        return 'break'

    def _paste_entry_hex(self, event=None):
        try:
            color = parse_hex_color(self.clipboard_get())
        except tk.TclError:
            return 'break'
        if color is not None:
            self.hex_value.set(color_hex(color))
            self._commit_hex()
        return 'break'

    def _hex_shortcut(self, event):
        # Windows reports the same virtual key codes under the Russian layout.
        key = event.keysym.lower()
        if sys.platform == 'win32' and 65 <= event.keycode <= 90:
            key = chr(event.keycode).lower()
        if key == 'c':
            return self._copy_entry_hex()
        if key == 'v':
            return self._paste_entry_hex()

    def _hex_menu(self, event):
        menu = tk.Menu(self.hex_entry, tearoff=False)
        menu.add_command(label=tr('palette.copy_hex'), command=self._copy_entry_hex)
        menu.add_command(label=tr('palette.paste_hex'), command=self._paste_entry_hex)
        menu.tk_popup(event.x_root, event.y_root)

    def _color_at(self, event):
        x, y = event.x, self.grid_canvas.canvasy(event.y)
        for cell_x, cell_y, color in self._cells:
            if cell_x <= x < cell_x + self.COLOR_SIZE and cell_y <= y < cell_y + self.COLOR_SIZE:
                return color
        return None

    def _palette_motion(self, event):
        is_add = self._color_at(event) is self.ADD_COLOR
        self.grid_canvas.configure(cursor='hand2' if is_add else '')
        if is_add != self._add_hovered:
            self._add_hovered = is_add
            self._draw_colors()

    def _palette_leave(self, event=None):
        self.grid_canvas.configure(cursor='')
        if self._add_hovered:
            self._add_hovered = False
            self._draw_colors()

    def _release_add(self):
        self._add_release_job = None
        self._add_pressed = False
        if self.winfo_exists():
            self._draw_colors()

    def _choose(self, event):
        color = self._color_at(event)
        if color is self.ADD_COLOR:
            self._add_pressed = True
            self._draw_colors()
            self.on_add()
            if self._add_release_job is not None:
                self.after_cancel(self._add_release_job)
            self._add_release_job = self.after(100, self._release_add)
        elif color is not None:
            self.on_select(color)

    def _context_menu(self, event):
        color = self._color_at(event)
        if color is None or color is self.ADD_COLOR:
            return
        menu = tk.Menu(self, tearoff=False, bg=PANEL, fg=TEXT, activebackground=ACCENT_HOVER,
                       activeforeground='#ffffff', bd=1, relief='flat')
        menu.add_command(label=tr('palette.edit'), state='disabled' if color == TRANSPARENT else 'normal',
                         command=lambda: self._edit_swatch(color))
        menu.add_command(label=tr('palette.delete'), state='disabled' if color == TRANSPARENT else 'normal',
                         command=lambda: self.on_delete(color))
        menu.add_command(label=tr('palette.copy_hex'), command=lambda: self._copy_hex(color))
        menu.tk_popup(event.x_root, event.y_root)

    def _edit_swatch(self, color):
        if color == TRANSPARENT:
            return
        _, value = colorchooser.askcolor(color=color_hex(color)[:7], parent=self,
                                         title=tr('dialogs.choose_color'))
        if value:
            target = parse_hex_color(value)
            if target is not None:
                self.on_edit(color, target)

    def _copy_hex(self, color):
        root = self.winfo_toplevel()
        root.clipboard_clear()
        root.clipboard_append(color_hex(color))


class Tooltip:
    def __init__(self, widget, text):
        self.widget, self.text, self.window = widget, text, None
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
