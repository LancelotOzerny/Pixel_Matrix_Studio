"""Shared history window for the active 2D document or 3D scene."""
import tkinter as tk
from tkinter import ttk


class HistoryPanel(tk.Frame):
    def __init__(self, parent, host=None):
        super().__init__(host if host is not None else parent.history_panes)
        self.app = parent
        self.drag_handle = ttk.Label(self, text='⠿  История', cursor='fleur', style='CardTitle.TLabel', padding=(5, 5))
        self.drag_handle.pack(fill='x')
        self.listbox = tk.Listbox(self, exportselection=False)
        self.listbox.pack(fill='both', expand=True, padx=8, pady=8)
        self.listbox.bind('<Double-Button-1>', self.jump)
        self.listbox.bind('<Return>', self.jump)
        ttk.Button(self, text='Перейти к выбранному состоянию', command=self.jump).pack(fill='x', padx=8, pady=(0,8))
        self._signature = None
        self._refresh_job = None
        self.refresh()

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
                for index in range(undo + redo + 1):
                    prefix = '● ' if index == undo else '  '
                    self.listbox.insert(tk.END, prefix + ('Начальное состояние' if index == 0 else f'Действие {index}'))
                self.listbox.selection_set(undo)
                self.listbox.see(undo)
            else:
                self.listbox.insert(tk.END, 'Нет доступной истории')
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
