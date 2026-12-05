"""Dock controls for the existing live editor panels.

Panels retain their Tk parent and state; the paned window changes orientation
and ordering rather than recreating widgets.
"""
import tkinter as tk
from tkinter import simpledialog, messagebox
from .store import WorkspaceStore, POSITIONS

LABELS = {'left': 'Слева', 'right': 'Справа', 'top': 'Сверху',
          'bottom': 'Снизу', 'hidden': 'Скрыть'}

def dock_pair(panes, center, panel, position, size=220):
    for child in panes.panes():
        panes.forget(child)
    horizontal = position in ('left', 'right', 'hidden')
    panes.configure(orient='horizontal' if horizontal else 'vertical')
    opts = {'minsize': 180 if horizontal else 100, 'stretch': 'never',
            'width' if horizontal else 'height': size}
    if position in ('left', 'top'):
        panes.add(panel, **opts)
    panes.add(center, minsize=160, stretch='always')
    if position in ('right', 'bottom'):
        panes.add(panel, **opts)

class DockingMixin:
    def _init_workspace(self):
        self.workspace_store = WorkspaceStore(self.settings_store.path.with_name('workspaces.json'))
        self._workspace_layout = self.workspace_store.current()
        self._apply_workspace()

    def _apply_workspace(self):
        layout = self._workspace_layout
        self._palette_widths = dict(layout['widths'])
        position = layout['sidebar']
        mode = '3D' if self.active_voxel else '2D'
        dock_pair(self.editor_panes, self.workspace, self.palette_sidebar, position,
                  layout['widths'][mode] if position in ('left', 'right') else layout['height'])
        for voxel in self.voxel_tabs.values():
            self._apply_hierarchy(voxel)
        self._apply_tools()
        self._schedule_palette_width_limit()

    def _apply_hierarchy(self, voxel):
        position = self._workspace_layout['hierarchy']
        dock_pair(voxel.scene_panes, voxel.viewport_frame, voxel.hierarchy_panel, position)

    def _apply_tools(self):
        visible = self._workspace_layout['tools']
        self.tool_panel.set_visible(visible)
        for voxel in self.voxel_tabs.values():
            voxel.floating_tools.set_visible(visible)

    def _persist_workspace(self):
        self._workspace_layout['widths'] = dict(self._palette_widths)
        try:
            self.workspace_store.update(self._workspace_layout)
        except OSError as exc:
            messagebox.showerror('Рабочее пространство', str(exc), parent=self)

    def set_panel_position(self, panel, position):
        if panel not in ('sidebar', 'hierarchy') or position not in POSITIONS:
            raise ValueError('Unknown panel or position')
        self._workspace_layout[panel] = position
        if panel == 'sidebar':
            self._apply_workspace()
        else:
            for voxel in self.voxel_tabs.values():
                self._apply_hierarchy(voxel)
        self._persist_workspace()

    def toggle_tools(self):
        self._workspace_layout['tools'] = not self._workspace_layout['tools']
        self._apply_tools()
        self._persist_workspace()

    def select_workspace(self, name):
        self._workspace_layout = self.workspace_store.select(name)
        self._apply_workspace()

    def save_workspace_as(self):
        name = simpledialog.askstring('Рабочее пространство', 'Название:', parent=self)
        if name is None:
            return
        try:
            self.workspace_store.save_as(name, self._workspace_layout)
        except (ValueError, OSError) as exc:
            messagebox.showerror('Рабочее пространство', str(exc), parent=self)

    def reset_workspace(self):
        self._workspace_layout = self.workspace_store.reset()
        self._apply_workspace()

    def delete_workspace(self):
        name = self.workspace_store.active
        if name != 'Default' and messagebox.askyesno('Рабочее пространство',
                f'Удалить «{name}»?', parent=self):
            self._workspace_layout = self.workspace_store.delete(name)
            self._apply_workspace()

    def add_workspace_menu(self, menu):
        panels = self._popup_menu(menu)
        for panel, title in (('sidebar', 'Палитра / свойства / эскиз'),
                             ('hierarchy', 'Иерархия 3D')):
            submenu = self._popup_menu(panels)
            for position in POSITIONS:
                label = ('✓ ' if self._workspace_layout[panel] == position else '') + LABELS[position]
                submenu.add_command(label=label,
                    command=lambda p=panel, d=position: self.set_panel_position(p, d))
            panels.add_cascade(label=title, menu=submenu)
        panels.add_command(label=('Скрыть' if self._workspace_layout['tools'] else 'Показать') + ' инструменты',
                           command=self.toggle_tools)
        panels.add_command(label='История (отдельное окно)', command=self.show_history)
        menu.add_cascade(label='Панели', menu=panels)
        spaces = self._popup_menu(menu)
        for name in sorted(self.workspace_store.layouts):
            spaces.add_command(label=('✓ ' if name == self.workspace_store.active else '') + name,
                               command=lambda n=name: self.select_workspace(n))
        spaces.add_separator()
        spaces.add_command(label='Сохранить как…', command=self.save_workspace_as)
        spaces.add_command(label='Восстановить Default', command=self.reset_workspace)
        if self.workspace_store.active != 'Default':
            spaces.add_command(label='Удалить текущий', command=self.delete_workspace)
        menu.add_cascade(label='Рабочее пространство', menu=spaces)
