import math
import tkinter as tk
import json
import random
from dataclasses import replace
from pixel_studio.editor import Editor, BLACK, SHAPE_TOOLS, TRANSPARENT
from pixel_studio.localization import localization, tr
from pixel_studio.palette import PalettePanel, Tooltip, color_hex
from pixel_studio.tool_panel import FloatingToolPanel, ToolIconButton
from pathlib import Path
import sys
from tkinter import colorchooser, filedialog, messagebox, ttk

from pixel_studio.exporter import save_png
from pixel_studio.file_drop import FileDropTarget
from pixel_studio.model import PixelDocument
from pixel_studio.notebook import ClosableNotebook
from pixel_studio.parser import PixelFormatError, load_document, save_document
from pixel_studio.project_format import project_type
from pixel_studio.library import ResourceLibrary
from pixel_studio.history_panel import HistoryPanel
from pixel_studio.shortcuts import canonical, event_binding, event_key, accepts_editor_shortcuts
from pixel_studio.settings import DEFAULT_HOTKEYS, EditorSettings, SettingsStore
from pixel_studio.settings_form import SettingsFormRenderer
from pixel_studio.settings_schema import FieldType, all_fields, categories
from pixel_studio.sketch import SKETCH_KEY, SketchImage, SketchPanel
from pixel_studio.viewport import PixelViewport
from pixel_studio.theme import apply_theme, BG, PANEL, RAISED, TEXT, MUTED, ACCENT, ACCENT_HOVER, BORDER
from .start_page import StartPage
from pixel_studio.ui.panels.ai_agent import AgentPanel


class WorkspaceMixin:
    def _make_ui(self) -> None:
        container = ttk.Frame(self)
        self.editor_frame = container
        resource_root = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[3]))
        assets = resource_root / 'assets' / 'icons'
        self.start_page = StartPage(self, self.project_catalog, self.create_document,
                                    self.load_file, self.open_recent, assets)

        body = ttk.Frame(container)
        body.pack(fill='both', expand=True)
        self._editor_body = body
        self.tool_panes = tk.PanedWindow(body, orient='horizontal', bg=BG, bd=0,
                                         sashwidth=7, sashrelief='flat', opaqueresize=True)
        self.tool_panes.pack(fill='both', expand=True, padx=10, pady=(3, 7))
        self.history_panes = tk.PanedWindow(self.tool_panes, orient='horizontal', bg=BG, bd=0,
                                            sashwidth=9, sashrelief='flat', opaqueresize=True)
        self.tool_panes.add(self.history_panes, minsize=160, stretch='always')
        self._shown_tool_panel = None
        self._tool_dock_signature = None
        self.reference_panes = tk.PanedWindow(self.history_panes, orient='horizontal', bg=BG, bd=0,
                                              sashwidth=9, sashrelief='flat', opaqueresize=True)
        self.history_panes.add(self.reference_panes, minsize=160, stretch='always')
        panes = tk.PanedWindow(self.reference_panes, orient='horizontal', bg=BG, bd=0, sashwidth=9,
                               sashrelief='flat', showhandle=False, opaqueresize=True)
        self.reference_panes.add(panes, minsize=160, stretch='always')
        self.sketch_external = tk.Frame(self.reference_panes, bg=BG)
        self.external_sketch_handle = ttk.Label(self.sketch_external, text='⠿  Эскиз',
                                                cursor='fleur', style='Muted.TLabel')
        self.external_sketch_handle.pack(fill='x', padx=4, pady=3)
        self._sketch_external_signature = None
        self._sketch_layout_signature = None
        self.editor_panes = panes
        self._palette_mode = None
        self._palette_widths = {'2D': 200, '3D': 320}
        self._palette_width_adjustment = None
        self._palette_dragging = False
        self.workspace = ttk.Frame(panes)
        self.palette_sidebar = tk.Frame(panes, bg=BG)
        self.sketch_panels: dict[str, SketchPanel] = {}
        self._shown_sketch = None
        self._sketch_height_adjustment = None
        self.panel_tab_bar = ttk.Frame(self.palette_sidebar)
        # Shared tab row is shown only when panels are grouped as tabs.
        self.sidebar_drag_handle = ttk.Label(self.panel_tab_bar, text='⠿  Палитра', cursor='fleur', padding=(5, 5), style='Muted.TLabel')
        self.sidebar_drag_handle.pack(side='left')
        self.grouped_sketch_handle = ttk.Label(self.panel_tab_bar, text='⠿  Эскиз', cursor='fleur', padding=(5, 5), style='Muted.TLabel')
        self.grouped_hierarchy_handle = ttk.Label(self.panel_tab_bar, text='⠿  Иерархия', cursor='fleur', padding=(5, 5), style='Muted.TLabel')
        self.grouped_history_handle = ttk.Label(self.panel_tab_bar, text='⠿  История', cursor='fleur', padding=(5, 5), style='Muted.TLabel')
        self.grouped_tools_handle = ttk.Label(self.panel_tab_bar, text='⠿  Инструменты', cursor='fleur', padding=(5, 5), style='Muted.TLabel')
        self.tools_group = tk.PanedWindow(self.palette_sidebar, orient='vertical', bg=BG, bd=0, sashwidth=7, sashrelief='flat')
        self.tools_group.pack(fill='both', expand=True)
        self.history_group = tk.PanedWindow(self.tools_group, orient='vertical', bg=BG, bd=0,
                                            sashwidth=7, sashrelief='flat', opaqueresize=True)
        self.tools_group.add(self.history_group, stretch='always', minsize=0)
        self._history_group_signature = None
        self.hierarchy_group = tk.PanedWindow(self.history_group, orient='vertical', bg=BG, bd=0,
                                              sashwidth=7, sashrelief='flat', opaqueresize=True)
        self.history_group.add(self.hierarchy_group, stretch='always', minsize=0)
        self._hierarchy_group_signature = None
        self.sketch_split = tk.PanedWindow(self.hierarchy_group, orient='vertical', bg=BG, bd=0,
                                          sashwidth=9, sashrelief='flat', opaqueresize=True)
        self.hierarchy_group.add(self.sketch_split, stretch='always', minsize=80)
        self.palette_controls = ttk.Frame(self.sketch_split)
        self.palette_local_handle = ttk.Label(self.palette_controls, text='⠿  ' + tr('palette.title'), cursor='fleur', padding=(5, 5), style='CardTitle.TLabel')
        self.palette_local_handle.pack(fill='x', pady=(0, 3))
        self.inspector_bar = ttk.Frame(self.palette_controls)
        self.sketch_area = ttk.Frame(self.sketch_split)
        self.sketch_drag_handle = ttk.Label(self.sketch_area, text='⠿  Эскиз', cursor='fleur', style='Muted.TLabel')
        self.sketch_drag_handle.pack(fill='x', padx=4, pady=3)
        self.sketch_split.add(self.palette_controls, stretch='always')
        self._selected_panel_tab = 'sidebar'
        self._sketch_tabbed_active = False
        self.palette_title = ttk.Button(self.inspector_bar, text=tr('palette.title'),
                                        style='Selected.Inspector.TButton', command=self._show_palette)
        # The draggable palette header replaces the redundant palette button.
        self.palette_title.pack_forget()
        self.templates_button = ttk.Button(self.inspector_bar, text='Шаблоны', style='Inspector.TButton',
                                           command=lambda: self.active_voxel.show_templates(self.templates_button))
        self.properties_button = ttk.Button(self.inspector_bar, text='Свойства', style='Inspector.TButton',
                                            command=self._show_inspector_properties)
        self._shown_voxel = None
        self.palette_panel = PalettePanel(self.palette_controls, self.select_color, self.add_palette_color,
                                          self.delete_palette_color, self.edit_palette_color,
                                          self.activate_eyedropper, self.choose_palette_color)
        self.palette_panel.pack(fill='both', expand=True)
        panes.add(self.workspace, minsize=300, stretch='always')
        panes.add(self.palette_sidebar, minsize=180, width=200, stretch='never')
        panes.bind('<Configure>', self._schedule_palette_width_limit, add='+')
        panes.bind('<ButtonPress-1>', self._begin_palette_resize, add='+')
        panes.bind('<ButtonRelease-1>', self._end_palette_resize, add='+')
        self.notebook = ClosableNotebook(self.workspace, on_close=self.close_tab)
        self.notebook.bind('<<NotebookTabChanged>>', self._tab_changed)
        self.empty_viewport = PixelViewport(self.workspace, self.settings.background_color)
        self.empty_viewport.set_checkerboard(self.settings.checkerboard_background)
        self.tool_panel = FloatingToolPanel(self.tool_panes)
        tools = self.tool_panel.content
        self.tool_buttons = {}
        for index, tool in enumerate(('select', 'pencil', 'eraser', 'fill', 'eyedropper', 'pan') + SHAPE_TOOLS):
            title = tr(f'tools.{tool}')
            button = ToolIconButton(tools, assets / f'{tool}.png',
                                    command=lambda tool=tool: self.select_tool(tool))
            button.grid(row=index % 6, column=index // 6, padx=2, pady=3)
            self.tool_buttons[tool] = button
            self.tool_titles[tool] = title
            self.tool_tooltips[tool] = Tooltip(button, title)
        self.tool_panel.attach(self.empty_viewport.canvas)

        self.select_tool(self.active_tool)
        self._update_tooltips()
        self.palette_panel.update_colors(None, self.current_color)
        self.status = tk.StringVar(value=tr('status.empty'))
        status_bar = ttk.Frame(container, style='Panel.TFrame')
        status_bar.pack(fill='x')
        self.status_label = ttk.Label(status_bar, textvariable=self.status, style='Status.TLabel')
        self.status_label.pack(side='left', fill='x', expand=True)
        self.zoom_controls = ttk.Frame(status_bar, style='Panel.TFrame')
        self.zoom_label = ttk.Label(self.zoom_controls, style='Status.TLabel', width=6, anchor='center')
        self.zoom_label.pack(side='left')
        ttk.Button(self.zoom_controls, text='−', width=2, style='Toolbar.TButton',
                   command=lambda: self.active_voxel.scale(1 / 1.12)).pack(side='left')
        self.zoom_scale = ttk.Scale(self.zoom_controls, from_=-1.9, to=2.1, length=100)
        self.zoom_scale.pack(side='left', padx=4)
        ttk.Button(self.zoom_controls, text='+', width=2, style='Toolbar.TButton',
                   command=lambda: self.active_voxel.scale(1.12)).pack(side='left')

    def toggle_ai_agent(self):
        if not hasattr(self, 'ai_panel'):
            self._ai_base_minimum = self.minsize()
            self.ai_panel = AgentPanel(self._editor_body, self, self.toggle_ai_agent)
        if self.ai_panel.winfo_manager():
            self.ai_panel.pack_forget()
            self.minsize(*self._ai_base_minimum)
        else:
            self.ai_panel.pack(side='right', fill='y', padx=(0, 10), pady=(3, 7),
                               before=self.tool_panes)
            self.minsize(min(900, self.winfo_screenwidth()), min(500, self.winfo_screenheight()))
            self.ai_panel.refresh()

    def _begin_palette_resize(self, event):
        if len(self.editor_panes.panes()) == 2 and self.editor_panes.identify(event.x, event.y):
            self._palette_dragging = True
            if self._palette_width_adjustment is not None:
                self.after_cancel(self._palette_width_adjustment)
                self._palette_width_adjustment = None

    def _end_palette_resize(self, event):
        if self._palette_dragging:
            self._palette_dragging = False
            self.after_idle(self._remember_palette_width)

    def _remember_palette_width(self):
        mode = '3D' if self.active_voxel else '2D'
        position = getattr(self, '_workspace_layout', {}).get('sidebar', 'right')
        if position in ('top', 'bottom'):
            self._workspace_layout['height'] = self.palette_sidebar.winfo_height()
        elif position in ('left', 'right'):
            self._palette_widths[mode] = self.palette_sidebar.winfo_width()
        if hasattr(self, 'workspace_store'):
            self._persist_workspace()
        self._palette_mode = mode
        self._schedule_palette_width_limit()

    def _schedule_palette_width_limit(self, event=None):
        if not self._palette_dragging and self._palette_width_adjustment is None:
            self._palette_width_adjustment = self.after_idle(self._limit_palette_width)

    def _limit_palette_width(self):
        self._palette_width_adjustment = None
        panes = self.editor_panes
        position = getattr(self, '_workspace_layout', {}).get('sidebar', 'right')
        if position not in ('left', 'right') or len(panes.panes()) != 2:
            return
        if self._palette_dragging or panes.winfo_width() <= 1 or not self.palette_sidebar.winfo_exists():
            return
        mode = '3D' if self.active_voxel else '2D'
        sash = int(panes.cget('sashwidth'))
        minimum_workspace = 330 if mode == '3D' else 300
        maximum = max(180, panes.winfo_width() - minimum_workspace - sash)
        self._palette_mode = mode
        target = min(max(self._palette_widths[mode], 180), maximum)
        x = target if position == 'left' else panes.winfo_width() - target - sash
        if abs(panes.sash_coord(0)[0] - x) > 1:
            panes.sash_place(0, x, 0)

    def _show_palette(self):
        voxel = self._shown_voxel
        if voxel is None:
            self.palette_panel.pack(fill='both', expand=True)
        else:
            voxel.layer_card.pack_forget()
            self.palette_panel.pack(fill='both', expand=True, before=voxel.inspector)
        self.palette_title.configure(style='Selected.Inspector.TButton')
        self.properties_button.configure(style='Inspector.TButton')
        self._schedule_sketch_height_limit()

    def _show_inspector_properties(self):
        voxel = self.active_voxel
        if voxel is None:
            return
        self.palette_panel.pack_forget()
        voxel.layer_card.pack(fill='x', before=voxel.inspector)
        self.palette_title.configure(style='Inspector.TButton')
        self.properties_button.configure(style='Selected.Inspector.TButton')
        self._schedule_sketch_height_limit()

    def _tab_changed(self, event: tk.Event | None = None) -> None:
        self._sync_start_page()
        if hasattr(self, "ai_panel"):
            self.ai_panel.refresh()
        panel=self.palette_panel
        voxel=self.active_voxel
        if voxel is not self._shown_voxel:
            self.palette_panel.pack_forget()
            previous = self._shown_voxel
            if previous is not None and previous.inspector.winfo_exists():
                previous.inspector.pack_forget()
                previous.layer_card.pack_forget()
            self._shown_voxel = voxel
            if voxel is not None:
                self.inspector_bar.pack(fill='x', pady=(4, 7), after=self.palette_local_handle)
                self.templates_button.pack(side='left', padx=(0, 3))
                self.properties_button.pack(side='left')
                voxel.inspector.pack(fill='x')
                self.zoom_controls.pack(side='right', padx=(0, 10), before=self.status_label)
                self.zoom_label.configure(textvariable=voxel.zoom_percent)
                self._sync_voxel_zoom_range(voxel)
                self.zoom_scale.configure(variable=voxel.zoom_slider, command=voxel.set_zoom)
            else:
                self.inspector_bar.pack_forget()
                self.templates_button.pack_forget()
                self.properties_button.pack_forget()
                self.zoom_controls.pack_forget()
                self.zoom_scale.configure(command='', variable='')
                self.zoom_label.configure(textvariable='', text='')
            self._show_palette()
            self._schedule_palette_width_limit()
        self.status_label.configure(textvariable=voxel.status if voxel else self.status)
        self._sync_sketch()
        if hasattr(self, '_workspace_layout'):
            self._sync_floating_hierarchy()
        if voxel:
            self.tool_panel.detach()
            panel.include_transparent=False
            panel.on_select=voxel.palette_select
            panel.on_add=voxel.choose_edit_color
            panel.on_delete=voxel.palette_delete
            panel.on_edit=voxel.palette_edit
            panel.on_eyedropper=lambda:voxel.select_edit_tool('eyedropper')
            panel.on_color_dialog=voxel.choose_edit_color
            voxel.refresh_palette()
            voxel.floating_tools.attach(voxel.canvas)
            self._apply_tools()
            voxel.canvas.focus_set()
            return
        panel.include_transparent=True
        panel.on_select=self.select_color
        panel.on_add=self.add_palette_color
        panel.on_delete=self.delete_palette_color
        panel.on_edit=self.edit_palette_color
        panel.on_eyedropper=self.activate_eyedropper
        panel.on_color_dialog=self.choose_palette_color
        self.tool_panel.attach(self.viewport.canvas)
        self._apply_tools()
        self._update_pixel_palette_and_status()

    def _sync_voxel_zoom_range(self, voxel):
        if self.active_voxel is voxel:
            lower = math.log(min(voxel.minimum_zoom, voxel.zoom))
            upper = math.log(voxel.MAX_ZOOM)
            if (float(self.zoom_scale.cget('from')) != lower or
                    float(self.zoom_scale.cget('to')) != upper):
                self.zoom_scale.configure(from_=lower, to=upper)

    def _update_pixel_palette_and_status(self):
        document = self.document
        self.palette_panel.update_colors(document, self.current_color)
        if document is None:
            self.status.set(tr('status.empty_menu'))
            return
        self.status.set(tr('status.document', width=document.width, height=document.height,
                           name=document.source.name if document.source else document.name))

    def show_editor(self) -> None:
        self._sync_start_page()
        self.deiconify()
        self.lift()

    def _sync_start_page(self):
        show_home = not (self.tabs or self.voxel_tabs)
        visible = self.start_page.winfo_manager() == 'pack'
        if show_home == visible:
            return
        if show_home:
            if hasattr(self, 'ai_panel') and self.ai_panel.winfo_manager():
                self.minsize(*self._ai_base_minimum)
            if visible is False and self._home_window_size is not None:
                self._save_editor_window_size()
                self._restore_home_window_size()
            self.header.pack_forget()
            self.editor_frame.pack_forget()
            self.start_page.pack(fill='both', expand=True)
            self.start_page.refresh_projects()
            self.start_page.focus_set()
        else:
            if hasattr(self, 'ai_panel') and self.ai_panel.winfo_manager():
                self.minsize(min(900, self.winfo_screenwidth()), min(500, self.winfo_screenheight()))
            self._restore_editor_window_size()
            self.start_page.pack_forget()
            self.header.pack(side='top', fill='x')
            self.editor_frame.pack(fill='both', expand=True)
        for panel in (self.palette_sidebar, self.sketch_external, self.history_window,
                      self._shown_tool_panel):
            if panel is not None and panel.winfo_exists() and panel.winfo_toplevel() == panel:
                panel.tk.call('wm', 'withdraw' if show_home else 'deiconify', panel._w)

    def _view_action(self, action: str) -> None:
        if action == "fit":
            self.viewport.fit_image()
        else:
            self.viewport.reset_view()

