"""Dock controls for the existing live editor panels.

Panels retain their Tk parent and state; the paned window changes orientation
and ordering rather than recreating widgets.
"""
import tkinter as tk
from tkinter import simpledialog, messagebox
from .store import WorkspaceStore, POSITIONS

OPPOSITE = {'left': 'right', 'right': 'left', 'top': 'bottom', 'bottom': 'top', 'tab': 'tab'}

LABELS = {'left': 'Слева', 'right': 'Справа', 'top': 'Сверху',
          'bottom': 'Снизу', 'hidden': 'Скрыть', 'floating': 'Отдельное окно'}

def dock_pair(panes, center, panel, position, size=220, minimum=None):
    for child in panes.panes():
        panes.forget(child)
    # A managed frame must be returned to ordinary widget management first.
    if panel.winfo_toplevel() == panel:
        panel.wm_forget() if hasattr(panel, 'wm_forget') else panel.tk.call('wm', 'forget', panel._w)
    horizontal = position in ('left', 'right', 'hidden', 'floating')
    panes.configure(orient='horizontal' if horizontal else 'vertical')
    opts = {'minsize': minimum if minimum is not None else (180 if horizontal else 100), 'stretch': 'never',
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
        self._dock_drag = None
        self._dock_preview_job = None
        self._bind_dock_handle(self.sidebar_drag_handle, 'sidebar', self.editor_panes)
        self._bind_dock_handle(self.palette_local_handle, 'sidebar', self.editor_panes)
        self._bind_dock_handle(self.grouped_sketch_handle, 'sketch', self.reference_panes)
        self._bind_dock_handle(self.grouped_hierarchy_handle, 'hierarchy', self.editor_panes)
        self._bind_dock_handle(self.grouped_history_handle, 'history', self.history_panes)
        self._bind_dock_handle(self.grouped_tools_handle, 'tools', self.tool_panes)
        self._bind_dock_handle(self.sketch_drag_handle, 'sketch', self.reference_panes)
        self._bind_dock_handle(self.external_sketch_handle, 'sketch', self.reference_panes)
        self.reference_panes.bind('<ButtonRelease-1>', self._remember_sketch_size, add='+')
        self.history_panes.bind('<ButtonRelease-1>', self._remember_history_size, add='+')
        self._apply_workspace()

    def _bind_dock_handle(self, handle, panel, container):
        handle.bind('<ButtonPress-1>', lambda e: self._start_dock_drag(e, panel, container), add='+')
        handle.bind('<B1-Motion>', self._move_dock_drag, add='+')
        handle.bind('<ButtonRelease-1>', self._finish_dock_drag, add='+')
        handle.bind('<Button-3>', lambda e: self._dock_context(e, panel), add='+')

    def _dock_context(self, event, panel):
        menu = self._popup_menu()
        menu.add_command(label='Скрыть панель', command=lambda: self.set_panel_position(panel, 'hidden'))
        menu.tk_popup(event.x_root, event.y_root)

    def _start_dock_drag(self, event, panel, container):
        self._clear_dock_preview()
        if panel == 'tools':
            widget = self._shown_tool_panel
        elif panel == 'sketch':
            widget = self._sketch_host()
        elif panel == 'history':
            widget = self.history_window
        elif panel == 'sidebar':
            widget = self.palette_sidebar
        else:
            widget = self.active_voxel.hierarchy_panel
        if panel == 'tools':
            width, height = widget.preferred_size('free')
        else:
            width = max(220, min(600, widget.winfo_width()))
            height = max(180, min(700, widget.winfo_height()))
        offset_x = max(12, min(width-12, event.x_root-widget.winfo_rootx()))
        self._dock_drag = (panel, container, event.x_root, event.y_root,
                           width, height, offset_x)

    @staticmethod
    def _drop_position(container, x, y):
        left, top = container.winfo_rootx(), container.winfo_rooty()
        width, height = container.winfo_width(), container.winfo_height()
        x, y = x-left, y-top
        if not (0 <= x < width and 0 <= y < height):
            return 'floating'
        # Only the outer edge bands are docking targets, not the entire editor.
        edge_x = min(110, width * .19)
        edge_y = min(85, height * .19)
        distances = {'left': x/max(edge_x, 1),
                     'right': (width-x)/max(edge_x, 1),
                     'top': y/max(edge_y, 1),
                     'bottom': (height-y)/max(edge_y, 1)}
        position = min(distances, key=distances.get)
        return position if distances[position] <= 1 else 'floating'

    def _preview_geometry(self, drag, x, y, position):
        panel, container, _, _, width, height, offset_x = drag
        left, top = container.winfo_rootx(), container.winfo_rooty()
        cw, ch = container.winfo_width(), container.winfo_height()
        layout = self._workspace_layout
        mode = '3D' if self.active_voxel else '2D'
        if panel == 'tools':
            dock_width, dock_height = self._shown_tool_panel.preferred_size(position)
        elif panel == 'sidebar':
            dock_width, dock_height = layout['widths'][mode], layout['height']
        elif panel == 'sketch':
            dock_width, dock_height = layout['sketch_width'], layout['sketch_height']
        elif panel == 'history':
            dock_width, dock_height = layout['history_width'], layout['history_height']
        else:
            dock_width, dock_height = layout['hierarchy_width'], layout['hierarchy_height']
        minimum_center = (330 if mode == '3D' else 300) if panel == 'sidebar' else 160
        dock_width = max(1, min(dock_width, cw-minimum_center-int(container.cget('sashwidth'))))
        dock_height = max(1, min(dock_height, ch-160-int(container.cget('sashwidth'))))
        if position == 'left':
            return left, top, dock_width, ch
        if position == 'right':
            return left+cw-dock_width, top, dock_width, ch
        if position == 'top':
            return left, top, cw, dock_height
        if position == 'bottom':
            return left, top+ch-dock_height, cw, dock_height
        return x-offset_x, y-14, width, height

    @staticmethod
    def _geometry_string(rect):
        x, y, width, height = rect
        # Explicit plus signs select absolute desktop coordinates, including
        # negative coordinates on monitors left of or above the primary one.
        return f'{max(1,width)}x{max(1,height)}+{x}+{y}'

    def _show_dock_preview(self, rect, position):
        preview = getattr(self, '_dock_preview', None)
        if preview is None:
            preview = tk.Toplevel(self)
            preview.withdraw()
            preview.overrideredirect(True)
            preview.transient(self)
            preview.tk.call('wm', 'positionfrom', preview._w, 'user')
            preview.configure(bg='#5599e8', highlightbackground='#b5d8ff',
                              highlightthickness=2)
            try:
                preview.attributes('-alpha', .12)
                preview.attributes('-topmost', True)
            except tk.TclError:
                pass
            self._dock_preview = preview
            self._animate_dock_preview(preview, 0)
        preview.configure(bg='#5599e8' if position not in ('floating', 'free') else '#8492a8')
        preview.geometry(self._geometry_string(rect))
        preview.deiconify()
        preview.geometry(self._geometry_string(rect))
        preview.lift()

    def _animate_dock_preview(self, preview, step):
        self._dock_preview_job = None
        if self._dock_preview is not preview or not preview.winfo_exists():
            return
        try:
            preview.attributes('-alpha', .12 + .24 * (1-(1-step/5)**2))
        except tk.TclError:
            return
        if step < 5:
            self._dock_preview_job = self.after(16, lambda: self._animate_dock_preview(preview, step+1))

    def _clear_dock_preview(self):
        if self._dock_preview_job is not None:
            self.after_cancel(self._dock_preview_job)
            self._dock_preview_job = None
        preview = getattr(self, '_dock_preview', None)
        if preview is not None:
            preview.destroy()
            self._dock_preview = None

    @staticmethod
    def _inside(widget, x, y):
        if not widget.winfo_ismapped():
            return False
        return (widget.winfo_rootx() <= x < widget.winfo_rootx()+widget.winfo_width()
                and widget.winfo_rooty() <= y < widget.winfo_rooty()+widget.winfo_height())

    def _relative_target(self, drag, x, y):
        panel = drag[0]
        history = self.history_window
        if panel == 'sidebar' and self.active_voxel is not None:
            hierarchy = self.active_voxel.hierarchy_panel
            if self._inside(self.grouped_hierarchy_handle, x, y):
                widget = self.palette_sidebar
                return 'tab', 'hierarchy', (widget.winfo_rootx(), widget.winfo_rooty(), widget.winfo_width(), widget.winfo_height())
            if self._inside(hierarchy, x, y):
                return self._panel_drop_target(hierarchy, 'hierarchy', x, y)
        if panel == 'sidebar' and history is not None and history.winfo_exists():
            if self._inside(self.grouped_history_handle, x, y):
                widget = self.palette_sidebar
                return 'tab', 'history', (widget.winfo_rootx(), widget.winfo_rooty(), widget.winfo_width(), widget.winfo_height())
            if self._inside(history, x, y):
                return self._panel_drop_target(history, 'history', x, y)
        if panel == 'history' and self._inside(self.palette_sidebar, x, y):
            widget, target = self.palette_sidebar, 'history_sidebar'
        elif panel == 'hierarchy' and self._inside(self.palette_sidebar, x, y):
            widget, target = self.palette_sidebar, 'hierarchy_sidebar'
        elif panel == 'sketch' and self._inside(self.palette_sidebar, x, y):
            widget, target = self.palette_sidebar, 'sidebar'
        elif (panel == 'sidebar' and self._workspace_layout['sketch_target'] == 'editor'
              and self._shown_sketch is not None and self._inside(self.sketch_external, x, y)):
            widget, target = self.sketch_external, 'sketch'
        else:
            return None
        return self._panel_drop_target(widget, target, x, y)

    @staticmethod
    def _panel_drop_target(widget, target, x, y):
        left, top = widget.winfo_rootx(), widget.winfo_rooty()
        width, height = widget.winfo_width(), widget.winfo_height()
        local_x, local_y = x-left, y-top
        if 0 <= local_y < min(30, height//4):
            return 'tab', target, (left, top, width, height)
        distances = {'left': local_x/max(width,1), 'right': (width-local_x)/max(width,1),
                     'top': local_y/max(height,1), 'bottom': (height-local_y)/max(height,1)}
        position = min(distances, key=distances.get)
        if distances[position] > .27:
            return None
        half_w, half_h = max(1, width//2), max(1, height//2)
        rects = {'left': (left, top, half_w, height),
                 'right': (left+half_w, top, width-half_w, height),
                 'top': (left, top, width, half_h),
                 'bottom': (left, top+half_h, width, height-half_h)}
        return position, target, rects[position]

    def _resolve_dock_drop(self, drag, x, y):
        if drag[0] == 'tools':
            if self._inside(self.palette_sidebar, x, y):
                relative = self._panel_drop_target(self.palette_sidebar, 'tools_sidebar', x, y)
                if relative is not None:
                    return relative
            position = self._drop_position(self.tool_panes, x, y)
            canvas = self._shown_tool_panel._target
            if position == 'floating' and canvas is not None and self._inside(canvas, x, y):
                position = self._shown_tool_panel.edge_at(x-canvas.winfo_rootx(), y-canvas.winfo_rooty(),
                                                         canvas.winfo_width(), canvas.winfo_height(), margin=40)
            return position, None, self._preview_geometry(drag, x, y, position)
        relative = self._relative_target(drag, x, y)
        if relative is not None:
            return relative
        position = self._drop_position(drag[1], x, y)
        return position, None, self._preview_geometry(drag, x, y, position)

    def _move_dock_drag(self, event):
        drag = self._dock_drag
        if drag is None:
            return
        _, container, x, y, *_ = drag
        if abs(event.x_root-x)+abs(event.y_root-y) < 12:
            self._clear_dock_preview()
            return
        position, _, rect = self._resolve_dock_drop(drag, event.x_root, event.y_root)
        self._show_dock_preview(rect, position)

    def _finish_dock_drag(self, event):
        drag = self._dock_drag
        self._dock_drag = None
        self._clear_dock_preview()
        if drag is None:
            return
        panel, container, x, y, *_ = drag
        if abs(event.x_root-x)+abs(event.y_root-y) < 12:
            if event.widget in (self.sidebar_drag_handle, self.palette_local_handle):
                self._select_panel_tab('sidebar')
            elif event.widget is self.grouped_sketch_handle:
                self._select_panel_tab('sketch')
            elif event.widget is self.grouped_hierarchy_handle:
                self._select_panel_tab('hierarchy')
            elif event.widget is self.grouped_history_handle:
                self._select_panel_tab('history')
            elif event.widget is self.grouped_tools_handle:
                self._select_panel_tab('tools')
            return
        position, target, rect = self._resolve_dock_drop(drag, event.x_root, event.y_root)
        if panel == 'tools':
            if target == 'tools_sidebar':
                self._workspace_layout['tool_target'] = 'sidebar'
                self._workspace_layout['tool_anchor'] = position
                self._workspace_layout['tools'] = True
                self._tool_dock_signature = None
                self._apply_tools()
                if position == 'tab':
                    self._select_panel_tab('tools')
                self._sync_hierarchy_group()
                self._persist_workspace()
                return
            if position == 'free':
                canvas = self._shown_tool_panel._target
                mode = '3D' if self.active_voxel else '2D'
                self._workspace_layout['tool_xy'][mode] = [max(0, rect[0]-canvas.winfo_rootx()),
                                                             max(0, rect[1]-canvas.winfo_rooty())]
            self.set_panel_position('tools', position, geometry=self._geometry_string(rect) if position == 'floating' else None)
        elif target == 'hierarchy':
            self._join_sidebar_to_hierarchy(position)
        elif target == 'history':
            self._join_sidebar_to_history(position)
        elif target == 'history_sidebar':
            self.set_history_group(position)
        elif target == 'hierarchy_sidebar':
            self.set_hierarchy_group(position)
        elif target == 'sidebar':
            self.set_sketch_position('sidebar', position)
        elif target == 'sketch':
            self._join_sidebar_to_sketch(position)
        else:
            geometry = self._geometry_string(rect) if position == 'floating' else None
            if panel == 'sidebar':
                self._detach_sidebar_members()
            self.set_panel_position(panel, position, geometry=geometry)

    def _detach_sidebar_members(self):
        # The sidebar is the physical host, not the logical group being dragged.
        # Move its other members to independent hosts at the old location.
        self._capture_floating_geometry()
        layout = self._workspace_layout
        old_position = layout['sidebar']
        old_geometry = layout['geometry'].get('sidebar', '320x440+80+80')
        if layout['sketch_target'] == 'sidebar' and layout['sketch_position'] != 'hidden':
            layout['sketch_target'] = 'editor'
            layout['sketch_position'] = old_position
            layout['sketch_tabbed'] = False
            if old_position == 'floating':
                layout['geometry']['sketch'] = old_geometry
            self._sketch_external_signature = None
        if layout['hierarchy_target'] == 'sidebar':
            layout['hierarchy_target'] = 'editor'
            layout['hierarchy'] = old_position
            if old_position == 'floating':
                layout['geometry']['hierarchy'] = old_geometry
            self._hierarchy_group_signature = None
        if layout['history_target'] == 'sidebar':
            layout['history_target'] = 'editor'
            layout['history'] = old_position
            if old_position == 'floating':
                layout['geometry']['history'] = old_geometry
            self._history_group_signature = None
        if layout['tool_target'] == 'sidebar':
            layout['tool_target'] = 'editor'
            layout['tool_anchor'] = old_position
            self._tool_dock_signature = None
        self._selected_panel_tab = 'sidebar'

    def _float_panel(self, widget, key, title):
        # wm manage supports Tk Frame, not ttk.Frame. The live widget is
        # retained, including all children, bindings and document state.
        widget.tk.call('wm', 'manage', widget._w)
        widget.tk.call('wm', 'title', widget._w, title)
        widget.tk.call('wm', 'transient', widget._w, self._w)
        geometry = self._workspace_layout['geometry'].get(key) or self._geometry_string((self.winfo_rootx()+80, self.winfo_rooty()+80, 320, 440))
        widget.tk.call('wm', 'positionfrom', widget._w, 'user')
        widget.tk.call('wm', 'geometry', widget._w, geometry)
        command = widget.register(lambda: self.set_panel_position(key, 'hidden' if key in ('history', 'tools') else 'right'))
        previous = getattr(widget, '_dock_close_command', None)
        widget.tk.call('wm', 'protocol', widget._w, 'WM_DELETE_WINDOW', command)
        if previous:
            widget.deletecommand(previous)
        widget._dock_close_command = command
        if not (self.tabs or self.voxel_tabs):
            widget.tk.call('wm', 'withdraw', widget._w)

    def _capture_floating_geometry(self):
        pairs = [('sidebar', self.palette_sidebar), ('sketch', self.sketch_external)]
        if self._shown_tool_panel is not None and self._shown_tool_panel.winfo_exists():
            pairs.append(('tools', self._shown_tool_panel))
        if self.history_window is not None and self.history_window.winfo_exists():
            pairs.append(('history', self.history_window))
        voxel = self.active_voxel
        if voxel is not None:
            pairs.append(('hierarchy', voxel.hierarchy_panel))
        for key, widget in pairs:
            position = self._workspace_layout[{'sketch': 'sketch_position', 'tools': 'tool_anchor'}.get(key, key)]
            if position == 'floating' and widget.winfo_toplevel() == widget:
                if widget.winfo_ismapped() and widget.winfo_width() > 1 and widget.winfo_height() > 1:
                    self._workspace_layout['geometry'][key] = self._geometry_string((
                        widget.winfo_x(), widget.winfo_y(), widget.winfo_width(), widget.winfo_height()))

    def _apply_workspace(self):
        self._tool_dock_signature = None
        layout = self._workspace_layout
        self._palette_widths = dict(layout['widths'])
        position = layout['sidebar']
        mode = '3D' if self.active_voxel else '2D'
        dock_pair(self.editor_panes, self.workspace, self.palette_sidebar, position,
                  layout['widths'][mode] if position in ('left', 'right') else layout['height'])
        if position == 'floating':
            self._float_panel(self.palette_sidebar, 'sidebar', 'Палитра / свойства / эскиз')
        for voxel in self.voxel_tabs.values():
            self._apply_hierarchy(voxel)
        self._apply_tools()
        self._apply_history_panel()
        self._sync_sketch()
        self._sync_hierarchy_group()
        self._sync_history_group()
        self._schedule_palette_width_limit()

    def _ensure_history_host(self, host):
        from pixel_studio.ui.panels.history import HistoryPanel
        panel = self.history_window
        if panel is not None and panel.winfo_exists():
            if panel.master is host:
                return panel
            if panel.winfo_toplevel() == panel:
                panel.tk.call('wm', 'forget', panel._w)
            panel.destroy()
        self.history_window = panel = HistoryPanel(self, host)
        self._bind_dock_handle(panel.drag_handle, 'history', self.history_panes)
        return panel

    def _apply_history_panel(self):
        layout = self._workspace_layout
        position = layout['history']
        panel = self.history_window
        if panel is not None and not panel.winfo_exists():
            self.history_window = panel = None
        grouped = layout['history_target'] == 'sidebar' and position != 'hidden'
        if position == 'hidden' or grouped:
            if panel is not None and panel.master is self.history_panes:
                dock_pair(self.history_panes, self.reference_panes, panel, 'hidden')
            if position == 'hidden':
                if panel is not None:
                    panel.destroy()
                self.history_window = None
            else:
                self._ensure_history_host(self.history_group)
        else:
            panel = self._ensure_history_host(self.history_panes)
            size = layout['history_width' if position in ('left', 'right') else 'history_height']
            dock_pair(self.history_panes, self.reference_panes, panel, position, size)
            if position == 'floating':
                self._float_panel(panel, 'history', 'История')
        self._history_group_signature = None
        self._sync_history_group()

    def set_history_group(self, position):
        if position not in ('left', 'right', 'top', 'bottom', 'tab'):
            raise ValueError('Unknown history group position')
        self._capture_floating_geometry()
        layout = self._workspace_layout
        layout['history_target'] = 'sidebar'
        layout['history_relative'] = position
        if layout['history'] == 'hidden':
            layout['history'] = 'right'
        if layout['sidebar'] == 'hidden':
            layout['sidebar'] = 'right'
        self._apply_workspace()
        if position == 'tab':
            self._select_panel_tab('history')
        self._persist_workspace()

    def _join_sidebar_to_history(self, position):
        # The stationary history window supplies the group's location.
        # Reverse the relative direction because the sidebar is its Tk host.
        self._capture_floating_geometry()
        layout = self._workspace_layout
        if layout['history_target'] == 'editor':
            self._detach_sidebar_members()
            old_position = layout['history']
            layout['sidebar'] = old_position
            if old_position == 'floating':
                layout['geometry']['sidebar'] = layout['geometry'].get('history',
                    self._geometry_string((self.winfo_rootx()+80, self.winfo_rooty()+80, 320, 440)))
            elif old_position in ('left', 'right'):
                mode = '3D' if self.active_voxel else '2D'
                layout['widths'][mode] = layout['history_width']
            elif old_position in ('top', 'bottom'):
                layout['height'] = layout['history_height']
        layout['history_target'] = 'sidebar'
        layout['history_relative'] = OPPOSITE[position]
        self._history_group_signature = None
        self._apply_workspace()
        self._select_panel_tab('sidebar')
        self._persist_workspace()

    def _sync_history_group(self):
        layout = self._workspace_layout
        grouped = layout['history_target'] == 'sidebar' and layout['history'] != 'hidden'
        position = layout['history_relative'] if grouped else 'hidden'
        tabbed = grouped and position == 'tab'
        if not tabbed and self._selected_panel_tab == 'history':
            self._selected_panel_tab = 'sidebar'
        selected = self._selected_panel_tab
        panel = self.history_window
        signature = (position, selected if tabbed else None, str(panel) if grouped else None)
        if signature != self._history_group_signature:
            self._history_group_signature = signature
            for child in self.history_group.panes():
                self.history_group.forget(child)
            if grouped:
                panel = self._ensure_history_host(self.history_group)
                if tabbed:
                    panel.drag_handle.pack_forget()
                    self.history_group.add(panel if selected == 'history' else self.hierarchy_group,
                                           stretch='always', minsize=0)
                else:
                    if not panel.drag_handle.winfo_manager():
                        panel.drag_handle.pack(fill='x', before=panel.summary)
                    horizontal = position in ('left', 'right')
                    self.history_group.configure(orient='horizontal' if horizontal else 'vertical')
                    dimension = 'width' if horizontal else 'height'
                    total = self.history_group.winfo_width() if horizontal else self.history_group.winfo_height()
                    opts = {'minsize': 56, 'stretch': 'always', dimension: max(80, total//2)}
                    if position in ('left', 'top'):
                        self.history_group.add(panel, **opts)
                    self.history_group.add(self.hierarchy_group, **opts)
                    if position in ('right', 'bottom'):
                        self.history_group.add(panel, **opts)
            else:
                self.history_group.add(self.hierarchy_group, stretch='always', minsize=0)
        if tabbed:
            self.grouped_history_handle.configure(style='CardTitle.TLabel' if selected == 'history' else 'Muted.TLabel')
            if not self.grouped_history_handle.winfo_manager():
                self.grouped_history_handle.pack(side='left', padx=(3, 0))
        else:
            self.grouped_history_handle.pack_forget()

    def _remember_history_size(self, event):
        position = self._workspace_layout['history']
        if self._workspace_layout['history_target'] != 'editor' or position not in ('left', 'right', 'top', 'bottom') or not self.history_panes.identify(event.x, event.y):
            return
        panel = self.history_window
        if panel is not None and panel.winfo_exists():
            horizontal = position in ('left', 'right')
            self._workspace_layout['history_width' if horizontal else 'history_height'] = (
                panel.winfo_width() if horizontal else panel.winfo_height())
            self._persist_workspace()

    def _ensure_hierarchy_host(self, voxel, host):
        panel = voxel.hierarchy_panel
        if panel.master is host:
            return panel
        if panel.winfo_toplevel() == panel:
            panel.tk.call('wm', 'forget', panel._w)
        panel.destroy()
        voxel.hierarchy_panel = voxel.build_hierarchy_panel(host)
        self._bind_dock_handle(voxel.hierarchy_drag_handle, 'hierarchy', self.editor_panes if host is self.hierarchy_group else voxel.scene_panes)
        voxel.hierarchy_tree.bind('<Tab>', lambda event: voxel.toggle_scene_mode())
        return voxel.hierarchy_panel

    def set_hierarchy_group(self, position):
        if position not in ('left', 'right', 'top', 'bottom', 'tab'):
            raise ValueError('Unknown hierarchy group position')
        self._capture_floating_geometry()
        layout = self._workspace_layout
        layout['hierarchy_target'] = 'sidebar'
        layout['hierarchy_relative'] = position
        if layout['sidebar'] == 'hidden':
            layout['sidebar'] = 'right'
        if layout['hierarchy'] == 'hidden':
            layout['hierarchy'] = 'right'
        self._hierarchy_group_signature = None
        self._apply_workspace()
        if position == 'tab':
            self._select_panel_tab('hierarchy')
        self._persist_workspace()

    def _join_sidebar_to_hierarchy(self, position):
        self._capture_floating_geometry()
        layout = self._workspace_layout
        if layout['hierarchy_target'] == 'editor':
            self._detach_sidebar_members()
            old_position = layout['hierarchy']
            layout['sidebar'] = old_position
            if old_position == 'floating':
                layout['geometry']['sidebar'] = layout['geometry'].get('hierarchy',
                    self._geometry_string((self.winfo_rootx()+80, self.winfo_rooty()+80, 320, 440)))
            elif old_position in ('left', 'right'):
                layout['widths']['3D'] = layout['hierarchy_width']
            elif old_position in ('top', 'bottom'):
                layout['height'] = layout['hierarchy_height']
        layout['hierarchy_target'] = 'sidebar'
        layout['hierarchy_relative'] = OPPOSITE[position]
        self._hierarchy_group_signature = None
        self._apply_workspace()
        self._select_panel_tab('sidebar')
        self._persist_workspace()

    def _sync_hierarchy_group(self):
        layout = self._workspace_layout
        voxel = self.active_voxel
        grouped = layout['hierarchy_target'] == 'sidebar' and voxel is not None
        position = layout['hierarchy_relative'] if grouped else 'hidden'
        tabbed = grouped and position == 'tab'
        if not tabbed and self._selected_panel_tab == 'hierarchy':
            self._selected_panel_tab = 'sidebar'
        selected = self._selected_panel_tab
        signature = (str(voxel) if grouped else None, position, selected if tabbed else None)
        if signature != self._hierarchy_group_signature:
            self._hierarchy_group_signature = signature
            for child in self.hierarchy_group.panes():
                self.hierarchy_group.forget(child)
            if grouped:
                panel = self._ensure_hierarchy_host(voxel, self.hierarchy_group)
                if tabbed:
                    voxel.hierarchy_drag_handle.pack_forget()
                    self.hierarchy_group.add(panel if selected == 'hierarchy' else self.sketch_split,
                                             stretch='always', minsize=0)
                else:
                    if not voxel.hierarchy_drag_handle.winfo_manager():
                        voxel.hierarchy_drag_handle.pack(fill='x', pady=(0, 4), before=voxel.hierarchy_tree)
                    self.hierarchy_group.configure(orient='horizontal' if position in ('left', 'right') else 'vertical')
                    horizontal = position in ('left', 'right')
                    dimension = 'width' if horizontal else 'height'
                    total = self.hierarchy_group.winfo_width() if horizontal else self.hierarchy_group.winfo_height()
                    size = max(80, (total - int(self.hierarchy_group.cget('sashwidth'))) // 2)
                    opts = {'minsize': 56, 'stretch': 'always', dimension: size}
                    if position in ('left', 'top'):
                        self.hierarchy_group.add(panel, **opts)
                    self.hierarchy_group.add(self.sketch_split, **opts)
                    if position in ('right', 'bottom'):
                        self.hierarchy_group.add(panel, **opts)
            else:
                self.hierarchy_group.add(self.sketch_split, stretch='always', minsize=80)
        if tabbed:
            self.grouped_hierarchy_handle.configure(style='CardTitle.TLabel' if selected == 'hierarchy' else 'Muted.TLabel')
            if not self.grouped_hierarchy_handle.winfo_manager():
                self.grouped_hierarchy_handle.pack(side='left', padx=(3, 0))
        else:
            self.grouped_hierarchy_handle.pack_forget()
        # A local title belongs to its content. A shared row is only needed
        # for actual tabs; it must not sit above unrelated split panels.
        history_tabbed = (layout['history_target'] == 'sidebar' and layout['history'] != 'hidden'
                          and layout['history_relative'] == 'tab')
        tools_tabbed = layout['tools'] and layout['tool_target'] == 'sidebar' and layout['tool_anchor'] == 'tab'
        shared = tabbed or self._sketch_tabbed_active or history_tabbed or tools_tabbed
        if shared:
            if not self.panel_tab_bar.winfo_manager():
                self.panel_tab_bar.pack(fill='x', padx=4, pady=3, before=self.tools_group)
            self.palette_local_handle.pack_forget()
        else:
            self.panel_tab_bar.pack_forget()
            if not self.palette_local_handle.winfo_manager():
                children = self.palette_controls.pack_slaves()
                opts = {'before': children[0]} if children else {}
                self.palette_local_handle.pack(fill='x', pady=(0, 3), **opts)
        if voxel is not None:
            if not self.inspector_bar.winfo_manager():
                children = [w for w in self.palette_controls.pack_slaves()
                            if w is not self.palette_local_handle]
                opts = {'before': children[0]} if children else {}
                self.inspector_bar.pack(fill='x', pady=(4, 7), **opts)
        else:
            self.inspector_bar.pack_forget()

    def _apply_hierarchy(self, voxel):
        layout = self._workspace_layout
        if layout['hierarchy_target'] == 'sidebar':
            dock_pair(voxel.scene_panes, voxel.viewport_frame, voxel.hierarchy_panel, 'hidden')
            if voxel is self.active_voxel:
                self._ensure_hierarchy_host(voxel, self.hierarchy_group)
            return
        self._ensure_hierarchy_host(voxel, voxel.scene_panes)
        position = layout['hierarchy']
        size = self._workspace_layout['hierarchy_width' if position in ('left', 'right') else 'hierarchy_height']
        dock_pair(voxel.scene_panes, voxel.viewport_frame, voxel.hierarchy_panel, position, size)
        if position == 'floating' and voxel is self.active_voxel:
            self._float_panel(voxel.hierarchy_panel, 'hierarchy', 'Иерархия 3D')

    def _remember_hierarchy_size(self, voxel):
        if voxel is not self.active_voxel or self._workspace_layout['hierarchy_target'] == 'sidebar':
            return
        position = self._workspace_layout['hierarchy']
        if position in ('left', 'right'):
            self._workspace_layout['hierarchy_width'] = voxel.hierarchy_panel.winfo_width()
        elif position in ('top', 'bottom'):
            self._workspace_layout['hierarchy_height'] = voxel.hierarchy_panel.winfo_height()
        else:
            return
        self._persist_workspace()

    def _sync_floating_hierarchy(self):
        if self._workspace_layout['hierarchy_target'] == 'sidebar':
            self._sync_hierarchy_group()
            return
        self._sync_hierarchy_group()
        if self._workspace_layout['hierarchy'] != 'floating':
            return
        for voxel in self.voxel_tabs.values():
            if voxel is not self.active_voxel and voxel.hierarchy_panel.winfo_toplevel() == voxel.hierarchy_panel:
                voxel.hierarchy_panel.tk.call('wm', 'forget', voxel.hierarchy_panel._w)
        voxel = self.active_voxel
        if voxel is not None and voxel.hierarchy_panel.winfo_toplevel() != voxel.hierarchy_panel:
            self._apply_hierarchy(voxel)

    def _apply_tools(self):
        layout = self._workspace_layout
        voxel = self.active_voxel
        panel = voxel.floating_tools if voxel is not None else self.tool_panel
        canvas = voxel.canvas if voxel is not None else self.viewport.canvas
        mode = '3D' if voxel is not None else '2D'
        anchor = layout['tool_anchor']
        visible = layout['tools']
        grouped = visible and layout['tool_target'] == 'sidebar' and layout['sidebar'] != 'hidden'
        signature = (str(panel), anchor, visible, grouped, self._selected_panel_tab if grouped and anchor == 'tab' else None)
        if signature == self._tool_dock_signature:
            panel.attach(canvas)
            return
        old = self._shown_tool_panel
        self._tool_dock_signature = signature
        if old is not None and old.winfo_exists():
            old.set_visible(False)
            for host in (self.tool_panes, self.tools_group):
                if str(old) in tuple(map(str, host.panes())):
                    host.forget(old)
            if old.winfo_toplevel() == old:
                old.tk.call('wm', 'forget', old._w)
            if old is not panel:
                old.detach()
        self._shown_tool_panel = panel
        panel.set_visible(False)
        panel.attach(canvas)
        panel.set_placement(anchor, layout['tool_xy'][mode])
        panel.drag_handlers = (
            lambda event: self._start_dock_drag(event, 'tools', self.tool_panes),
            self._move_dock_drag, self._finish_dock_drag)
        panel.surface.bind('<Button-3>', lambda event: self._dock_context(event, 'tools'))
        position = anchor if visible and anchor != 'free' and not grouped else 'hidden'
        width, height = panel.preferred_size(anchor)
        size = width if anchor in ('left', 'right') else height
        dock_pair(self.tool_panes, self.history_panes, panel, position, size, minimum=min(size, 48))
        for child in self.tools_group.panes():
            self.tools_group.forget(child)
        if grouped and anchor == 'tab':
            self.tools_group.add(panel if self._selected_panel_tab == 'tools' else self.history_group, stretch='always', minsize=0)
            self.grouped_tools_handle.pack(side='left', padx=(3, 0))
            self.grouped_tools_handle.configure(style='CardTitle.TLabel' if self._selected_panel_tab == 'tools' else 'Muted.TLabel')
        else:
            self.grouped_tools_handle.pack_forget()
            if grouped:
                self.tools_group.configure(orient='horizontal' if anchor in ('left', 'right') else 'vertical')
                if anchor in ('left', 'top'):
                    self.tools_group.add(panel, minsize=48, stretch='never', **{'width' if anchor == 'left' else 'height': size})
            self.tools_group.add(self.history_group, stretch='always', minsize=0)
            if grouped and anchor in ('right', 'bottom'):
                self.tools_group.add(panel, minsize=48, stretch='never', **{'width' if anchor == 'right' else 'height': size})
        panel.set_visible(visible)
        if visible and anchor == 'floating' and not grouped:
            if 'tools' not in layout['geometry']:
                layout['geometry']['tools'] = self._geometry_string((self.winfo_rootx()+80,
                    self.winfo_rooty()+80, width, height))
            self._float_panel(panel, 'tools', 'Инструменты')

    def _persist_workspace(self):
        self._capture_floating_geometry()
        self._workspace_layout['widths'] = dict(self._palette_widths)
        try:
            self.workspace_store.update(self._workspace_layout)
        except OSError as exc:
            messagebox.showerror('Рабочее пространство', str(exc), parent=self)

    def set_panel_position(self, panel, position, *, geometry=None):
        if panel == 'tools':
            if position not in ('free', *POSITIONS):
                raise ValueError('Unknown tool position')
            self._capture_floating_geometry()
            self._workspace_layout['tools'] = position != 'hidden'
            if position != 'hidden':
                self._workspace_layout['tool_target'] = 'editor'
                self._workspace_layout['tool_anchor'] = position
            if geometry is not None:
                self._workspace_layout['geometry']['tools'] = geometry
            self._tool_dock_signature = None
            self._apply_tools()
            self._sync_hierarchy_group()
            self._persist_workspace()
            return
        if panel == 'sketch':
            self.set_sketch_position('editor', position, geometry=geometry)
            return
        if panel == 'history':
            if position not in POSITIONS:
                raise ValueError('Unknown history position')
            self._capture_floating_geometry()
            self._workspace_layout['history'] = position
            self._workspace_layout['history_target'] = 'editor'
            if geometry is not None:
                self._workspace_layout['geometry']['history'] = geometry
            self._apply_history_panel()
            self._update_panel_tab_headers()
            self._sync_hierarchy_group()
            self._persist_workspace()
            return
        if panel not in ('sidebar', 'hierarchy') or position not in POSITIONS:
            raise ValueError('Unknown panel or position')
        self._capture_floating_geometry()
        if panel == 'sidebar' and position == 'hidden':
            self._detach_sidebar_members()
        self._workspace_layout[panel] = position
        if panel == 'hierarchy':
            self._workspace_layout['hierarchy_target'] = 'editor'
            self._hierarchy_group_signature = None
        if geometry is not None and position == 'floating':
            self._workspace_layout['geometry'][panel] = geometry
        if panel == 'sidebar':
            self._apply_workspace()
        else:
            for voxel in self.voxel_tabs.values():
                self._apply_hierarchy(voxel)
            self._sync_hierarchy_group()
        self._persist_workspace()

    def set_sketch_position(self, target, position, *, geometry=None):
        if target not in ('sidebar', 'editor') or position not in (*POSITIONS, 'tab'):
            raise ValueError('Unknown sketch position')
        if position in ('floating', 'hidden'):
            target = 'editor'
        elif position == 'tab':
            target = 'sidebar'
        self._capture_floating_geometry()
        layout = self._workspace_layout
        layout['sketch_target'], layout['sketch_position'] = target, position
        layout['sketch_tabbed'] = position == 'tab'
        if geometry is not None:
            layout['geometry']['sketch'] = geometry
            self._sketch_external_signature = None
            self._sketch_layout_signature = None
        self._sync_sketch()
        if position == 'tab':
            self._select_panel_tab('sketch')
        self._persist_workspace()

    def _join_sidebar_to_sketch(self, position):
        self._detach_sidebar_members()
        # Use the reference window as the new common host, then place the
        # reference relative to the palette (the inverse of the drag).
        self._capture_floating_geometry()
        layout = self._workspace_layout
        old_position = layout['sketch_position']
        if old_position == 'floating':
            layout['geometry']['sidebar'] = layout['geometry'].get('sketch', '320x440+80+80')
        layout['sidebar'] = old_position
        layout['sketch_target'] = 'sidebar'
        layout['sketch_position'] = {'left': 'right', 'right': 'left', 'top': 'bottom',
                                     'bottom': 'top', 'tab': 'tab'}[position]
        layout['sketch_tabbed'] = position == 'tab'
        self._apply_workspace()
        if position == 'tab':
            self._select_panel_tab('sidebar')
        self._persist_workspace()

    def _remember_sketch_size(self, event):
        position = self._workspace_layout['sketch_position']
        if (self._workspace_layout['sketch_target'] == 'editor'
                and position in ('left', 'right', 'top', 'bottom')
                and self.reference_panes.identify(event.x, event.y)):
            key = 'sketch_width' if position in ('left', 'right') else 'sketch_height'
            self._workspace_layout[key] = (self.sketch_external.winfo_width() if key == 'sketch_width'
                                          else self.sketch_external.winfo_height())
            self._sketch_external_signature = (position, self._workspace_layout['sketch_width'],
                                               self._workspace_layout['sketch_height'])
            self._persist_workspace()

    def toggle_sketch_tab(self):
        self.set_sketch_position('sidebar', 'bottom' if self._workspace_layout['sketch_tabbed'] else 'tab')

    def toggle_tools(self):
        self._workspace_layout['tools'] = not self._workspace_layout['tools']
        self._apply_tools()
        self._persist_workspace()

    def select_workspace(self, name):
        self._persist_workspace()
        self._workspace_layout = self.workspace_store.select(name)
        self._apply_workspace()

    def save_workspace_as(self):
        name = simpledialog.askstring('Рабочее пространство', 'Название:', parent=self)
        if name is None:
            return
        try:
            self._capture_floating_geometry()
            self.workspace_store.save_as(name, self._workspace_layout)
        except (ValueError, OSError) as exc:
            messagebox.showerror('Рабочее пространство', str(exc), parent=self)

    def reset_workspace(self):
        self._workspace_layout = self.workspace_store.reset()
        self._apply_workspace()

    def delete_workspace(self, name=None):
        name = name or self.workspace_store.active
        if name != 'Default' and messagebox.askyesno('Рабочее пространство',
                f'Удалить «{name}»?', parent=self):
            self._persist_workspace()
            was_active = self.workspace_store.active == name
            self._workspace_layout = self.workspace_store.delete(name)
            if was_active:
                self._apply_workspace()

    def add_workspace_menu(self, menu):
        panels = self._popup_menu(menu)
        for panel, title in (('sidebar', 'Палитра / свойства'),
                             ('hierarchy', 'Иерархия 3D')):
            if panel == 'hierarchy' and self.active_voxel is None:
                continue
            visible = self._workspace_layout[panel] != 'hidden'
            panels.add_command(label=('Скрыть ' if visible else 'Показать ') + title,
                command=lambda p=panel, v=visible: self.set_panel_position(p, 'hidden' if v else 'right'))
        panels.add_command(label=('Скрыть' if self._workspace_layout['tools'] else 'Показать') + ' инструменты',
                           command=self.toggle_tools)
        sketch = self.sketch_panels.get(self.notebook.select())
        if sketch is not None and sketch.sketch is not None:
            visible = self._workspace_layout['sketch_position'] != 'hidden'
            panels.add_command(label=('Скрыть ' if visible else 'Показать ') + 'эскиз',
                               command=lambda: self.set_sketch_position('editor' if visible else 'sidebar', 'hidden' if visible else 'bottom'))
        history_visible = self._workspace_layout['history'] != 'hidden' and self.history_window is not None and self.history_window.winfo_exists()
        panels.add_command(label=('Скрыть ' if history_visible else 'Показать ') + 'историю',
                           command=lambda: self.set_panel_position('history', 'hidden' if history_visible else 'floating'))
        menu.add_cascade(label='Панели', menu=panels)
        spaces = self._popup_menu(menu)
        for name in sorted(self.workspace_store.layouts):
            spaces.add_command(label=('✓ ' if name == self.workspace_store.active else '') + name,
                               command=lambda n=name: self.select_workspace(n))
        spaces.add_separator()
        spaces.add_command(label='Сохранить как…', command=self.save_workspace_as)
        spaces.add_command(label='Восстановить Default', command=self.reset_workspace)
        custom = sorted(name for name in self.workspace_store.layouts if name != 'Default')
        delete_menu = self._popup_menu(spaces)
        for name in custom:
            delete_menu.add_command(label=name, command=lambda n=name: self.delete_workspace(n))
        spaces.add_cascade(label='Удалить рабочее пространство', menu=delete_menu,
                           state='normal' if custom else 'disabled')
        menu.add_cascade(label='Рабочее пространство', menu=spaces)
