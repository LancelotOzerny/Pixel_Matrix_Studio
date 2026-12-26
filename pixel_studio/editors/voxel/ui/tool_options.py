"""Always-visible options for the active voxel tool."""

import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk

from pixel_studio.core.localization import tr
from pixel_studio.ui import theme
from pixel_studio.ui.panels.palette import Tooltip


HEIGHTS = ('1', '0.75', '0.5', '0.25')
PENCIL_TOOLS = frozenset(HEIGHTS)


def _slab_icon(master, axis, thickness):
    """Small original isometric pictogram, matching the editor's voxel geometry."""
    factor = 3
    image = Image.new('RGBA', (28 * factor, 28 * factor))
    draw = ImageDraw.Draw(image)
    top = [1.0, 1.0, 1.0]
    top[axis] = float(thickness)

    def project(p):
        x, y, z = p
        return ((14 + (x - y) * 10) * factor, (16 + (x + y) * 5 - z * 12) * factor)

    x, y, z = top
    faces = (
        ([(x, 0, 0), (x, y, 0), (x, y, z), (x, 0, z)], '#8795a9'),
        ([(0, y, 0), (0, y, z), (x, y, z), (x, y, 0)], '#5c6e86'),
        ([(0, 0, z), (x, 0, z), (x, y, z), (0, y, z)], '#c5d0df'),
    )
    for corners, color in faces:
        points = [project(p) for p in corners]
        draw.polygon(points, fill=color)
        draw.line([*points, points[0]], fill=theme.TEXT, width=factor)
    return ImageTk.PhotoImage(image.resize((28, 28), Image.Resampling.LANCZOS), master=master)


class VoxelToolOptions(ttk.Frame):
    """Controls are reused on tool changes; compact groups wrap on narrow windows."""

    def __init__(self, master, editor):
        super().__init__(master, style='Card.TFrame', padding=(7, 4))
        self.editor = editor
        self._groups = []
        self._layout_signature = None
        self._layout_job = None
        self._syncing = False
        self.title = ttk.Label(self, style='CardTitle.TLabel')
        self.brush_groups = []
        self.brush_values = []
        self.brush_inputs = []
        validation = (self.register(self._valid_brush_input), '%P')
        for axis, label in enumerate('XYZ'):
            group = ttk.Frame(self, style='Card.TFrame', borderwidth=0)
            if axis == 0:
                ttk.Label(group, text=tr('voxel_tools.brush_size'),
                          style='Card.TLabel').pack(side='left', padx=(0, 4))
            ttk.Label(group, text=label, style='Card.TLabel').pack(side='left', padx=(0, 3))
            value = tk.StringVar(master=self, value='1')
            field = ttk.Spinbox(group, from_=1, to=50, width=3, textvariable=value,
                                validate='key', validatecommand=validation)
            field.pack(side='left')
            field.bind('<Return>', lambda e, a=axis: self._finish_brush(a, e))
            field.bind('<FocusOut>', lambda e, a=axis: self._finish_brush(a, e))
            self.brush_groups.append(group)
            self.brush_values.append(value)
            self.brush_inputs.append(field)
            value.trace_add('write', lambda *_args, a=axis: self._brush_changed(a))
        self.brush_shape_group = ttk.Frame(self, style='Card.TFrame', borderwidth=0)
        self.brush_shape_buttons = {}
        for shape, label in (('box', '□'), ('sphere', '○')):
            button = ttk.Button(self.brush_shape_group, text=label, width=2,
                                style='ToolOption.TButton',
                                command=lambda form=shape: editor.choose_brush_shape(form))
            button.pack(side='left', padx=(0, 3))
            self.brush_shape_buttons[shape] = button
            Tooltip(button, tr('voxel_tools.brush_' + shape))

        self.orientation_group = ttk.Frame(self, style='Card.TFrame', borderwidth=0)
        ttk.Label(self.orientation_group, text=tr('voxel_tools.slab_orientation'),
                  style='Card.TLabel').pack(side='left', padx=(0, 5))
        self.axis_buttons = {}
        for axis, key in ((2, 'z'), (0, 'x'), (1, 'y')):
            button = ttk.Button(self.orientation_group, style='ToolOption.TButton',
                                text=tr('voxel_tools.axis_' + key), width=2,
                                command=lambda a=axis: editor.choose_pencil_axis(a))
            button.pack(side='left', padx=(0, 2))
            self.axis_buttons[axis] = button
            Tooltip(button, tr('voxel_tools.axis_hint_' + key))

        self.shape_group = ttk.Frame(self, style='Card.TFrame', borderwidth=0)
        self.shape_buttons = {}
        for height in HEIGHTS:
            button = ttk.Button(self.shape_group, style='ToolOption.TButton',
                                text=height.removeprefix('0'), compound='left', width=3,
                                command=lambda h=height: editor.choose_height(h))
            button.pack(side='left', padx=(0, 2))
            self.shape_buttons[height] = button
            Tooltip(button, tr('voxel_tools.thickness', value=height))
        self._icons = {}
        self._icon_axis = None

        self.selection_group = ttk.Frame(self, style='Card.TFrame', borderwidth=0)
        self.selection_buttons = {}
        for mode in ('brush', 'area'):
            button = ttk.Button(self.selection_group, text=tr('voxel_tools.' + mode), width=7,
                                style='ToolOption.TButton',
                                command=lambda m=mode: editor.set_selection_mode(m))
            button.pack(side='left', padx=(0, 3))
            self.selection_buttons[mode] = button
        self.rotate_groups = []
        for axis, label in enumerate('XYZ'):
            group = ttk.Frame(self, style='Card.TFrame', borderwidth=0)
            for sign in (-1, 1):
                ttk.Button(group, text=f'{label} {"−" if sign < 0 else "+"}90°',
                           style='ToolOption.TButton', width=6,
                           command=lambda a=axis, d=sign: editor.rotate_scene_selection(a, d)).pack(side='left', padx=(0, 3))
            self.rotate_groups.append(group)
        self.scale_group = ttk.Frame(self, style='Card.TFrame', borderwidth=0)
        self.scale_axis = tk.StringVar(master=self, value='XYZ')
        self.scale_value = tk.StringVar(master=self, value='100')
        ttk.Label(self.scale_group, text=tr('voxel_tools.scale_axis'), style='Card.TLabel').pack(side='left', padx=(0, 4))
        ttk.Combobox(self.scale_group, textvariable=self.scale_axis, values=('XYZ', 'X', 'Y', 'Z'),
                     width=4, state='readonly').pack(side='left', padx=(0, 5))
        scale_input = ttk.Spinbox(self.scale_group, from_=1, to=1000, increment=25, width=5, textvariable=self.scale_value)
        scale_input.pack(side='left')
        scale_input.bind('<Return>', self._apply_scale)
        Tooltip(scale_input, tr('voxel_tools.scale_relative'))
        ttk.Label(self.scale_group, text='%', style='Card.TLabel').pack(side='left', padx=(3, 5))
        ttk.Button(self.scale_group, style='ToolOption.TButton', text=tr('voxel_tools.apply_scale'),
                   command=self._apply_scale).pack(side='left')
        self.hint = ttk.Label(self, style='Card.TLabel')
        self.template_button = ttk.Button(self, text=tr('voxel_tools.choose_template'),
                                          command=lambda: editor.show_templates(self.template_button),
                                          style='ToolOption.TButton')
        self.bind('<Configure>', lambda event: self._layout(event.width), add='+')

    def _apply_scale(self, event=None):
        try:
            factor = float(self.scale_value.get().replace(',', '.')) / 100
            if not 0.01 <= factor <= 10:
                raise ValueError
        except ValueError:
            self.editor.status.set(tr('voxel_tools.scale_invalid'))
            return 'break'
        axis = self.scale_axis.get()
        if self.editor.scale_scene_selection(tuple(factor if label in axis else 1 for label in 'XYZ')):
            self.scale_value.set('100')
        self.editor.canvas.focus_set()
        return 'break'

    @staticmethod
    def _valid_brush_input(value):
        return value == '' or value.isascii() and value.isdigit() and len(value) <= 2 and int(value) <= 50

    def _brush_changed(self, axis):
        if self._syncing:
            return
        raw = self.brush_values[axis].get()
        if raw.isascii() and raw.isdigit() and 1 <= int(raw) <= 50:
            size = list(self.editor.current_brush_size())
            size[axis] = int(raw)
            self.editor.set_brush_size(size)

    def _finish_brush(self, axis, event=None):
        self.brush_values[axis].set(str(self.editor.current_brush_size()[axis]))
        if event is not None and event.keysym == 'Return':
            self.editor.canvas.focus_set()
            return 'break'

    @staticmethod
    def _selected(button, selected):
        button.configure(style='Selected.ToolOption.TButton' if selected else 'ToolOption.TButton')

    def refresh_theme(self):
        self._icon_axis = None
        self._refresh_icons()

    def _refresh_icons(self):
        axis = self.editor.pencil_axis
        if self._icon_axis == axis:
            return
        self._icons = {height: _slab_icon(self, axis, height) for height in HEIGHTS}
        for height, button in self.shape_buttons.items():
            button.configure(image=self._icons[height])
        self._icon_axis = axis

    def refresh(self):
        tool = self.editor.edit_tool.get()
        active = 'pencil' if tool in PENCIL_TOOLS else tool
        if not self.editor.is_edit_mode():
            active = {'move': 'object', 'rotate': 'object_rotate', 'scale': 'object_scale'}[self.editor.object_tool]
        self.title.configure(text=tr('voxel_tools.' + active))
        groups = [self.title]

        if active in ('pencil', 'erase', 'paint'):
            self._syncing = True
            size = self.editor.current_brush_size(tool)
            for value, dimension in zip(self.brush_values, size):
                value.set(str(dimension))
            self._syncing = False
            for shape, button in self.brush_shape_buttons.items():
                self._selected(button, shape == self.editor.current_brush_shape(tool))
            groups.extend((*self.brush_groups, self.brush_shape_group))
            if active == 'pencil':
                self._refresh_icons()
                for axis, button in self.axis_buttons.items():
                    self._selected(button, axis == self.editor.pencil_axis)
                for height, button in self.shape_buttons.items():
                    self._selected(button, height == self.editor.pencil_height)
                groups.extend((self.orientation_group, self.shape_group))
        elif active == 'select':
            for mode, button in self.selection_buttons.items():
                self._selected(button, mode == self.editor.selection_mode)
            groups.append(self.selection_group)
        elif active == 'extrude':
            self.hint.configure(text=tr('voxel_tools.extrude_hint'))
            groups.append(self.hint)
        elif active == 'template':
            groups.append(self.template_button)
        elif active == 'object_rotate':
            groups.extend(self.rotate_groups)
        elif active == 'object_scale':
            groups.append(self.scale_group)
        elif active == 'object':
            self.hint.configure(text=tr('voxel_tools.object_hint'))
            groups.append(self.hint)

        if groups != self._groups:
            for group in self._groups:
                group.place_forget()
            self._groups = groups
            self._layout_signature = None
        self._layout(max(1, self.winfo_width()))
        if self._layout_job is None:
            self._layout_job = self.after_idle(self._layout_idle)

    def _layout_idle(self):
        self._layout_job = None
        self._layout(self.winfo_width())

    def destroy(self):
        if self._layout_job is not None:
            self.after_cancel(self._layout_job)
            self._layout_job = None
        super().destroy()

    def _layout(self, width):
        # Wrap intact groups, not individual buttons; the row remains accessible
        # while the user resizes or docks another panel.
        if not self._groups:
            return
        available = max(1, width - 18)
        rows = [[]]
        used = 0
        for group in self._groups:
            w = group.winfo_reqwidth()
            h = group.winfo_reqheight()
            if rows[-1] and used + w > available:
                rows.append([])
                used = 0
            rows[-1].append((group, w, h))
            used += w + 8
        placements = []
        y = 0
        for row in rows:
            height = max(h for _, _, h in row)
            x = 0
            for group, w, h in row:
                placements.append((group, x, y + (height - h) // 2, w, h))
                x += w + 8
            y += height + 3
        signature = tuple(placements)
        if signature != self._layout_signature:
            self._layout_signature = signature
            self.configure(height=y + 9)
            for group, x, y, w, h in placements:
                group.place(x=x, y=y, width=w, height=h)
