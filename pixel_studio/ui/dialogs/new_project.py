"""Unified 2D/3D project creation dialog."""
import tkinter as tk
from tkinter import ttk, messagebox

from pixel_studio.localization import tr
from pixel_studio.projects.bounds import project_bounds
from pixel_studio.ui import theme


class NewProjectDialog(tk.Toplevel):
    def __init__(self, parent, create, kind='2D', *, bounds=None):
        super().__init__(parent)
        self.withdraw()
        self.title_key = 'canvas_bounds.title' if bounds else 'new_project.title'
        self.title(tr(self.title_key))
        self.transient(parent)
        self.overrideredirect(True)
        self.resizable(False, False)
        self.configure(background=theme.BORDER)
        self.parent = parent
        self.create = create
        self.kind = tk.StringVar(master=self, value=kind)
        self.editing = bounds is not None
        mode = bounds['mode'] if bounds else ('fixed' if kind == '2D' else 'dynamic')
        size = bounds['size'] if bounds else (16, 16, 16)
        self.mode = tk.StringVar(master=self, value=mode)
        self.dimensions = [tk.StringVar(master=self, value=str(value)) for value in size]
        form = ttk.Frame(self, padding=20)
        form.pack(fill='both', expand=True, padx=1, pady=1)
        heading = ttk.Frame(form)
        heading.pack(fill='x', pady=(0, 16))
        ttk.Label(heading, text=tr(self.title_key), style='Section.TLabel').pack(side='left')
        ttk.Button(heading, text='×', width=3, command=self.destroy).pack(side='right')
        if not self.editing:
            ttk.Label(form, text=tr('new_project.kind')).pack(anchor='w')
        types = ttk.Frame(form)
        if not self.editing:
            types.pack(fill='x', pady=(4, 14))
        self.kind_buttons = {}
        for index, (value, label) in enumerate((('2D', 'PixelArt 2D'), ('3D', 'VoxelArt 3D'))):
            types.columnconfigure(index, weight=1, uniform='project_kind')
            button = ttk.Button(types, text=label, command=lambda v=value: self.kind.set(v),
                                width=16)
            button.grid(row=0, column=index, sticky='ew')
            self.kind_buttons[value] = button
        ttk.Label(form, text=tr('new_project.canvas')).pack(anchor='w')
        modes = ttk.Frame(form)
        modes.pack(fill='x', pady=(4, 14))
        self.mode_buttons = {}
        for value in ('fixed', 'dynamic'):
            button = ttk.Button(modes, text=tr('new_project.' + value),
                                command=lambda v=value: self.mode.set(v))
            button.pack(side='left', fill='x', expand=True, padx=(0, 6 if value == 'fixed' else 0))
            self.mode_buttons[value] = button
        self.size_section = ttk.Frame(form)
        self.size_section.pack(fill='x')
        ttk.Label(self.size_section, text=tr('new_project.dimensions')).pack(anchor='w')
        axes = ttk.Frame(self.size_section)
        axes.pack(fill='x', pady=(4, 12))
        self.axis_fields = []
        self.axis_labels = []
        self.inputs = []
        for axis, variable in zip('XYZ', self.dimensions):
            field = ttk.Frame(axes)
            field.pack(side='left', padx=(0, 12))
            label = ttk.Label(field, text=axis)
            label.pack(side='left', padx=(0, 4))
            self.axis_labels.append(label)
            entry = ttk.Spinbox(field, from_=1, to=4096, width=7, textvariable=variable,
                                style='Project.TSpinbox')
            entry.pack(side='left')
            self.axis_fields.append(field)
            self.inputs.append(entry)
        self.buttons = ttk.Frame(form)
        buttons = self.buttons
        buttons.pack(fill='x', pady=(8, 0))
        ttk.Button(buttons, text=tr('new_document.cancel'), command=self.destroy).pack(side='right')
        ttk.Button(buttons, text=tr('image.apply' if self.editing else 'new_document.create'), style='Accent.TButton',
                   command=self.submit).pack(side='right', padx=(0, 8))
        self.kind.trace_add('write', self._sync_dimensions)
        self.mode.trace_add('write', self._sync_dimensions)
        self._sync_dimensions()
        self.bind('<Return>', lambda event: self.submit())
        self.bind('<Escape>', lambda event: self.destroy())
        self._center()
        self.deiconify()
        self.grab_set()
        self.focus_set()
        (self.inputs[0] if self.editing else self.kind_buttons[kind]).focus_set()

    def _center(self):
        self.update_idletasks()
        width, height = self.winfo_reqwidth(), self.winfo_reqheight()
        x = self.parent.winfo_rootx() + (self.parent.winfo_width() - width) // 2
        y = self.parent.winfo_rooty() + (self.parent.winfo_height() - height) // 2
        self.geometry(f'{width}x{height}+{x}+{y}')

    def _sync_dimensions(self, *_):
        for buttons, selected in ((self.kind_buttons, self.kind.get()),
                                  (self.mode_buttons, self.mode.get())):
            for value, button in buttons.items():
                button.configure(style='Selected.ProjectChoice.TButton' if value == selected
                                 else 'ProjectChoice.TButton')
        count = 2 if self.kind.get() == '2D' else 3
        editable = self.editing or self.mode.get() == 'fixed'
        for index, (entry, label) in enumerate(zip(self.inputs, self.axis_labels)):
            enabled = editable and index < count
            entry.configure(to=4096 if count == 2 else 128,
                            state='normal' if enabled else 'disabled')
            label.configure(style='TLabel' if enabled else 'Muted.TLabel')

    def submit(self):
        kind, mode = self.kind.get(), self.mode.get()
        count = 2 if kind == '2D' else 3
        try:
            size = ((16,) * count if mode == 'dynamic' and not self.editing else
                    tuple(int(value.get()) for value in self.dimensions[:count]))
            if self.editing:
                if self.create(kind, mode, size, self):
                    self.destroy()
                return
            project_bounds(kind, mode, size)
        except ValueError:
            messagebox.showerror(tr(self.title_key), tr('new_project.invalid'), parent=self)
            return
        self.destroy()
        self.create(kind, mode, size)
