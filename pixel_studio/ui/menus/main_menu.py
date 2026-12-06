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


class MenuMixin:
    def _make_menu(self) -> None:
        # Styled application menu bar. Native Windows menubars cannot be themed reliably.
        self.header = ttk.Frame(self, style='Header.TFrame')
        pack_options = {'side': 'top', 'fill': 'x'}
        if hasattr(self, 'editor_frame'):
            pack_options['before'] = (self.start_page if self.start_page.winfo_manager()
                                      else self.editor_frame)
        self.header.pack(**pack_options)
        brand = ttk.Frame(self.header, style='Header.TFrame')
        brand.pack(side='left', padx=(16, 22), pady=9)
        ttk.Label(brand, text='◆', foreground=ACCENT_HOVER,
                  background=PANEL, font=('Segoe UI', 16)).pack(side='left', padx=(0, 8))
        ttk.Label(brand, text=tr('app.name'), style='Title.TLabel').pack(side='left')
        self.file_menu = self._popup_menu()
        self.recent_menu = self._popup_menu(self.file_menu)
        self.export_menu = self._popup_menu(self.file_menu)
        self.export_menu.add_command(label='PNG', command=self.export_png)
        self.file_menu_button = ttk.Button(self.header, text=tr('menu.file') + '  ▾', style='Toolbar.TButton',
                                           command=self._show_file_menu)
        self.file_menu_button.pack(side='left', padx=2, pady=9)
        self.mode_buttons=[]
        self.mode_menus=[]

        groups = [
            (tr('menu.editor'), [(tr('menu.undo'), lambda: self.history_action('undo')),
                           (tr('menu.redo'), lambda: self.history_action('redo')),
                           (tr('menu.settings'), self.show_settings)]),
            (tr('menu.image'), [(tr('image.resize'), self.show_resize_dialog),
                                 (tr('image.duplicate'), self.duplicate_document)]),
            (tr('menu.view'), [(tr('menu.checkerboard'), self.toggle_checkerboard, 'check'),
                     (tr('sketch.open'), self.open_sketch),
                      ('История', self.show_history),
                     (None, None),
                     (tr('menu.zoom_in'), lambda: self.viewport.zoom_in()),
                     (tr('menu.zoom_out'), lambda: self.viewport.zoom_out()),
                     (tr('menu.fit'), lambda: self._view_action('fit')),
                     (tr('menu.center'), lambda: self._view_action('center'))]),
        ]
        for title, items in groups:
            button = ttk.Button(self.header, text=title + '  ▾', style='Toolbar.TButton')
            button.pack(side='left', padx=2, pady=9)
            self.mode_buttons.append(button)
            menu = self._popup_menu()
            for item in items:
                label, action = item[:2]
                if label is None:
                    menu.add_separator()
                elif len(item) == 3 and item[2] == 'check':
                    menu.add_checkbutton(label=label, variable=self.checkerboard_enabled, command=action)
                else:
                    menu.add_command(label=label, command=action)
            if title == tr('menu.view'):
                language_menu = self._popup_menu(menu)
                self.language_code = tk.StringVar(value=localization.language_code)
                for code, name in localization.available_languages().items():
                    language_menu.add_radiobutton(label=name, value=code, variable=self.language_code,
                                                   command=lambda code=code: self.change_language(code))
                menu.add_separator()
                menu.add_cascade(label=tr('menu.language'), menu=language_menu)
            self.mode_menus.append(menu)
            button.configure(command=lambda b=button, m=menu, idx=len(self.mode_menus)-1: self.show_mode_menu(b,m,idx))
        new_menu = self._popup_menu()
        new_menu.add_command(label='2D', command=self.create_document)
        new_menu.add_command(label='3D', command=self.open_voxel_mode)
        new_button = ttk.Button(self.header, text='+', width=3, style='Toolbar.TButton')
        new_button.configure(command=lambda: new_menu.tk_popup(
            new_button.winfo_rootx(), new_button.winfo_rooty() + new_button.winfo_height()))
        new_button.pack(side='left', padx=(12, 0))
        if getattr(self, '_shortcuts_bound', False):
            return
        self._shortcuts_bound = True
        self.bind('<KeyPress>', self._hotkey_pressed)

    def show_mode_menu(self,button,menu,index):
        voxel=self.active_voxel
        if not voxel:
            if index == 2:
                current = self._popup_menu()
                for i in range(menu.index('end') + 1):
                    kind = menu.type(i)
                    if kind == 'separator':
                        current.add_separator()
                    elif kind == 'cascade':
                        # Reuse the language submenu without changing its callbacks.
                        current.add_cascade(label=menu.entrycget(i, 'label'), menu=menu.entrycget(i, 'menu'))
                    elif kind == 'checkbutton':
                        current.add_checkbutton(label=menu.entrycget(i, 'label'), variable=self.checkerboard_enabled, command=self.toggle_checkerboard)
                    else:
                        current.add_command(label=menu.entrycget(i, 'label'), command=lambda j=i: menu.invoke(j))
                self.add_theme_menu(current)
                self.add_workspace_menu(current)
                current.tk_popup(button.winfo_rootx(), button.winfo_rooty()+button.winfo_height())
                return
            menu.tk_popup(button.winfo_rootx(),button.winfo_rooty()+button.winfo_height())
            return
        current=self._popup_menu()
        groups=[
            [(tr('menu.undo'),lambda:voxel.history()),(tr('menu.redo'),lambda:voxel.history(True)),
             ('Выделить всё',voxel.select_all),('Снять выделение',voxel.clear_selection),
             (tr('menu.settings'),self.show_settings)],
            [('Экспорт OBJ',voxel.export),('Создать шаблон',voxel.create_template)],
            [(tr('menu.zoom_in'),lambda:voxel.scale(1.12)),(tr('menu.zoom_out'),lambda:voxel.scale(1/1.12)),
             (tr('menu.fit'),voxel.reset_view),(tr('menu.center'),voxel.reset_view),
             ('Настройки сетки',voxel.configure_grid),(tr('sketch.open'),self.open_sketch),('История',self.show_history)]
        ]
        for label,action in groups[index]:
            current.add_command(label=label,command=action)
        if index==2:
            self.add_theme_menu(current)
            self.add_workspace_menu(current)
            current.add_checkbutton(label='Сетка',variable=voxel.grid_enabled,command=voxel.schedule_draw)
        current.tk_popup(button.winfo_rootx(),button.winfo_rooty()+button.winfo_height())

    def add_theme_menu(self, menu):
        submenu = self._popup_menu(menu)
        for name, label in (('dark', 'Тёмная'), ('light', 'Светлая')):
            submenu.add_command(label=('✓ ' if self.settings.theme == name else '') + label,
                                command=lambda n=name: self.change_theme(n))
        menu.add_cascade(label='Тема интерфейса', menu=submenu)

    def _popup_menu(self, parent=None):
        return tk.Menu(parent if parent is not None else self, tearoff=False, bg=RAISED, fg=TEXT, activebackground=ACCENT,
                       activeforeground='#ffffff', bd=1, relief='flat', font=('Segoe UI', 10))

    def _show_file_menu(self):
        self._populate_recent_menu()
        self.file_menu.delete(0, 'end')
        self.file_menu.add_command(label=tr('menu.open'), command=self.load_file)
        self.file_menu.add_cascade(label=tr('menu.recent'), menu=self.recent_menu)
        for mode,create,load in [('2D',self.create_document,self.load_file),('3D',self.open_voxel_mode,self.load_voxel_file)]:
            submenu=self._popup_menu(self.file_menu)
            submenu.add_command(label='Создать проект',command=create)
            submenu.add_command(label='Открыть JSON',command=load)
            self.file_menu.add_cascade(label=mode,menu=submenu)
        self.file_menu.add_separator()
        self.file_menu.add_command(label=tr('menu.save'), command=self.save_file)
        self.file_menu.add_command(label=tr('menu.save_as'),
                                   command=lambda: self.save_file(save_as=True))
        self.file_menu.add_separator()
        if self.active_voxel:
            self.file_menu.add_command(label='Экспорт OBJ',command=self.active_voxel.export)
        else:
            self.file_menu.add_cascade(label=tr('menu.export_image'), menu=self.export_menu)
        self.file_menu.add_command(label='Закрыть проект',command=self.close_tab)
        self.file_menu.add_separator()
        self.file_menu.add_command(label=tr('menu.exit'), command=self.request_exit)
        self.file_menu.tk_popup(self.file_menu_button.winfo_rootx(),
                                self.file_menu_button.winfo_rooty() + self.file_menu_button.winfo_height())

    def _populate_recent_menu(self):
        self.recent_menu.delete(0, 'end')
        if not self.settings.recent_files:
            self.recent_menu.add_command(label=tr('menu.no_recent'), state='disabled')
            return
        for raw_path in self.settings.recent_files:
            path = Path(raw_path)
            label = f'{path.name} — {path.parent}'
            self.recent_menu.add_command(label=label, command=lambda path=path: self.open_recent(path))

