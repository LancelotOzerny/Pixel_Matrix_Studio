"""Unified 2D/3D project creation dialog."""
import tkinter as tk
from tkinter import ttk, messagebox

from pixel_studio.localization import tr
from pixel_studio.projects.bounds import project_bounds


class NewProjectDialog(tk.Toplevel):
    def __init__(self, parent, create, kind='2D'):
        super().__init__(parent)
        self.withdraw()
        self.title(tr('new_project.title'))
        self.transient(parent)
        self.resizable(False, False)
        self.create = create
        self.kind = tk.StringVar(master=self, value=kind)
        self.mode = tk.StringVar(master=self, value='fixed' if kind == '2D' else 'dynamic')
        self.dimensions = [tk.StringVar(master=self, value=value) for value in ('16', '16', '16')]
        form = ttk.Frame(self, padding=20)
        form.pack(fill='both', expand=True)
        ttk.Label(form, text=tr('new_project.title'), style='Section.TLabel').pack(anchor='w', pady=(0, 16))
        ttk.Label(form, text=tr('new_project.kind')).pack(anchor='w')
        types = ttk.Frame(form)
        types.pack(fill='x', pady=(4, 12))
        for value in ('2D', '3D'):
            ttk.Radiobutton(types, text=value, value=value, variable=self.kind,
                            command=self._sync_dimensions).pack(side='left', padx=(0, 20))
        ttk.Label(form, text=tr('new_project.canvas')).pack(anchor='w')
        modes = ttk.Frame(form)
        modes.pack(fill='x', pady=(4, 12))
        for value in ('fixed', 'dynamic'):
            ttk.Radiobutton(modes, text=tr('new_project.' + value), value=value,
                            variable=self.mode).pack(side='left', padx=(0, 16))
        ttk.Label(form, text=tr('new_project.dimensions')).pack(anchor='w')
        axes = ttk.Frame(form)
        axes.pack(fill='x', pady=(4, 12))
        self.axis_fields = []
        self.inputs = []
        for axis, variable in zip('XYZ', self.dimensions):
            field = ttk.Frame(axes)
            ttk.Label(field, text=axis).pack(side='left', padx=(0, 4))
            entry = ttk.Spinbox(field, from_=1, to=4096, width=7, textvariable=variable)
            entry.pack(side='left')
            self.axis_fields.append(field)
            self.inputs.append(entry)
        ttk.Label(form, text=tr('new_project.note'), style='Muted.TLabel',
                  wraplength=350).pack(anchor='w', pady=(0, 16))
        buttons = ttk.Frame(form)
        buttons.pack(fill='x')
        ttk.Button(buttons, text=tr('new_document.cancel'), command=self.destroy).pack(side='right')
        ttk.Button(buttons, text=tr('new_document.create'), style='Accent.TButton',
                   command=self.submit).pack(side='right', padx=(0, 8))
        self._sync_dimensions()
        self.bind('<Return>', lambda event: self.submit())
        self.bind('<Escape>', lambda event: self.destroy())
        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_reqwidth()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_reqheight()) // 2
        self.geometry(f'+{max(0, x)}+{max(0, y)}')
        self.deiconify()
        self.grab_set()
        self.inputs[0].focus_set()

    def _sync_dimensions(self):
        count = 2 if self.kind.get() == '2D' else 3
        for field in self.axis_fields:
            field.pack_forget()
        for field, entry in zip(self.axis_fields[:count], self.inputs[:count]):
            field.pack(side='left', padx=(0, 12))
            entry.configure(to=4096 if count == 2 else 128)

    def submit(self):
        kind, mode = self.kind.get(), self.mode.get()
        count = 2 if kind == '2D' else 3
        try:
            size = tuple(int(value.get()) for value in self.dimensions[:count])
            project_bounds(kind, mode, size)
        except ValueError:
            messagebox.showerror(tr('new_project.title'), tr('new_project.invalid'), parent=self)
            return
        self.destroy()
        self.create(kind, mode, size)
