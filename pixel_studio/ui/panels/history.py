"""Shared history window for the active 2D document or 3D scene."""
import tkinter as tk
from tkinter import ttk
from pixel_studio.ui import theme


class HistoryPanel(tk.Frame):
    def __init__(self, parent, host=None):
        super().__init__(host if host is not None else parent.history_panes)
        self.app = parent
        self.drag_handle = ttk.Label(self, text='⠿  История', cursor='fleur', style='CardTitle.TLabel', padding=(5, 5))
        self.drag_handle.pack(fill='x')
        self.summary = ttk.Label(self, text='Нет действий', style='Muted.TLabel', padding=(8, 3))
        self.summary.pack(fill='x')
        self.body = ttk.Frame(self, style='Card.TFrame', padding=1)
        self.body.pack(fill='both', expand=True, padx=6, pady=(2, 6))
        self.listbox = tk.Listbox(self.body, exportselection=False, relief='flat', bd=0,
                                  highlightthickness=0, font=('Segoe UI', 10),
                                  activestyle='none', selectborderwidth=3)
        scrollbar = ttk.Scrollbar(self.body, orient='vertical', command=self.listbox.yview)
        scrollbar.pack(side='right', fill='y')
        self.listbox.configure(yscrollcommand=scrollbar.set)
        self.listbox.pack(side='left', fill='both', expand=True, padx=2, pady=2)
        self.listbox.bind('<Double-Button-1>', self.jump)
        self.listbox.bind('<Return>', self.jump)
        ttk.Button(self, text='Перейти к состоянию', style='Accent.TButton', command=self.jump).pack(fill='x', padx=6, pady=(0,6))
        self._signature = None
        self._refresh_job = None
        self.refresh_theme()
        self.refresh()

    def refresh_theme(self):
        self.configure(bg=theme.BG)
        self.listbox.configure(bg=theme.VIEW_BG, fg=theme.TEXT,
                               selectbackground=theme.ACCENT, selectforeground='#ffffff')
        if self._signature is not None:
            self._color_rows(self._signature[1])

    def _color_rows(self, current):
        for index in range(self.listbox.size()):
            self.listbox.itemconfigure(index, foreground=(theme.ACCENT_HOVER if index == current
                else theme.MUTED if index > current else theme.TEXT))

    def target(self):
        voxel = self.app.active_voxel
        if voxel is not None:
            return voxel
        return self.app.viewport.editor

    def refresh(self):
        if self._refresh_job is not None:
            self.after_cancel(self._refresh_job)
            self._refresh_job = None
        target = self.target()
        undo, redo = (len(target.undo_stack), len(target.redo_stack)) if target is not None else (0,0)
        signature = (id(target), undo, redo)
        if signature != self._signature:
            self._signature = signature
            self.listbox.delete(0, tk.END)
            if target is not None:
                self.summary.configure(text=f'Состояние {undo} из {undo + redo}')
                for index in range(undo + redo + 1):
                    prefix = '● ' if index == undo else '  '
                    self.listbox.insert(tk.END, prefix + ('Начальное состояние' if index == 0 else f'Действие {index}'))
                self.listbox.selection_set(undo)
                self.listbox.see(undo)
                self._color_rows(undo)
            else:
                self.summary.configure(text='Нет действий')
                self.listbox.insert(tk.END, 'Нет доступной истории')
                self.listbox.itemconfigure(0, foreground=theme.MUTED)
        self._refresh_job = self.after(250, self.refresh)

    def destroy(self):
        if self._refresh_job is not None:
            self.after_cancel(self._refresh_job)
            self._refresh_job = None
        super().destroy()

    def jump(self, event=None):
        target = self.target()
        selected = self.listbox.curselection()
        if target is None or not selected:
            return 'break'
        if self._signature != (id(target), len(target.undo_stack), len(target.redo_stack)):
            return 'break'
        delta = selected[0] - len(target.undo_stack)
        for _ in range(abs(delta)):
            self.app.history_action('redo' if delta > 0 else 'undo')
        return 'break'
