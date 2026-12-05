import tkinter as tk

from pixel_studio.ui.theme import PANEL


class ViewGizmo(tk.Canvas):
    SIZE = 94
    AXES = (('X', '#ef5268'), ('Y', '#8abc37'), ('Z', '#55a5ff'))

    def __init__(self, master, select_axis):
        super().__init__(master, width=self.SIZE, height=self.SIZE, background=PANEL,
                         highlightthickness=0, borderwidth=0, cursor='hand2')
        self.orientation = None
        self.select_axis = select_axis
        self.bind('<Button-1>', self._click)

    def _click(self, event):
        for tag in self.gettags('current'):
            if tag.startswith('axis:'):
                _, axis, sign = tag.split(':')
                self.select_axis(int(axis), int(sign))
                return 'break'

    def draw(self, right, down, view):
        orientation = right, down, view
        if self.orientation == orientation:
            return
        self.orientation = orientation
        self.delete('all')
        center = self.SIZE / 2
        ends = []
        for axis, (label, color) in enumerate(self.AXES):
            for sign in (-1, 1):
                x = center + sign * right[axis] * 33
                y = center + sign * down[axis] * 33
                ends.append((sign * view[axis], axis, sign, label, color, x, y))
                if sign > 0:
                    self.create_line(center, center, x, y, fill=color, width=2)
        for _, axis, sign, label, color, x, y in sorted(ends):
            tag = f'axis:{axis}:{sign}'
            self.create_oval(x-8, y-8, x+8, y+8, outline=color, width=2,
                             fill=color if sign > 0 else PANEL, tags=tag)
            if sign > 0:
                self.create_text(x, y, text=label, fill='#16202b',
                                 font=('Segoe UI Semibold', 9), tags=tag)
