import tkinter as tk
import os
import json
import random
from dataclasses import replace
from .editor import Editor, BLACK, SHAPE_TOOLS, TRANSPARENT
from .localization import localization, tr
from .palette import PalettePanel, Tooltip, color_hex
from .tool_panel import FloatingToolPanel, ToolIconButton
from pathlib import Path
import sys
from tkinter import colorchooser, filedialog, messagebox, ttk

from .exporter import save_png
from .file_drop import FileDropTarget
from .model import PixelDocument
from .notebook import ClosableNotebook
from .parser import PixelFormatError, load_document, save_document
from .project_format import project_type
from .library import ResourceLibrary
from .history_panel import HistoryPanel
from .shortcuts import canonical, event_binding, event_key, accepts_editor_shortcuts
from .settings import DEFAULT_HOTKEYS, EditorSettings, SettingsStore
from .settings_form import SettingsFormRenderer
from .settings_schema import FieldType, all_fields, categories
from .sketch import SKETCH_KEY, SketchImage, SketchPanel
from .viewport import PixelViewport
from .theme import apply_theme, BG, PANEL, RAISED, TEXT, MUTED, ACCENT, ACCENT_HOVER, BORDER


from .ui.menus.main_menu import MenuMixin
from .ui.dialogs.settings import SettingsMixin
from .ui.workspace.layout import WorkspaceMixin
from .ui.workspace.window_size import WindowSizeMixin
from .ui.workspace.docking import DockingMixin
from .ui.panels.sketch_controller import SketchMixin
from .projects.manager import ProjectMixin
from .projects.catalog import ProjectCatalog
from .editors.pixel.controller import PixelControllerMixin
from .core.commands import CommandMixin
from .ai.credentials import CredentialStore
from .ai.chatgpt_auth import ChatGPTAuth

class PixelStudioApp(MenuMixin, SettingsMixin, WorkspaceMixin, WindowSizeMixin, DockingMixin, SketchMixin, ProjectMixin, PixelControllerMixin, CommandMixin, tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self._set_window_icon()
        screen_width, screen_height = self.winfo_screenwidth(), self.winfo_screenheight()
        min_width, min_height = 650, 400
        width = max(min_width, int(min(1440, int(screen_width * .94)) * .8))
        height = max(min_height, int(min(880, int(screen_height * .88)) * .8))
        x = max(0, (screen_width - width) // 2)
        y = max(0, (screen_height - height) // 2)
        self.minsize(min_width, min_height)
        self.geometry(f'{width}x{height}+{x}+{y}')
        self.active_tool = "pencil"
        self.current_color = BLACK
        self.selection_clipboard = None
        self.voxel_clipboard = None
        self._palette_color_target = None
        self.voxel_tabs = {}
        self.tabs: dict[str, tuple[PixelDocument, PixelViewport]] = {}
        self.settings_store = SettingsStore()
        self.settings = self.settings_store.load()
        self.ai_credentials = CredentialStore(self.settings_store.path)
        self.chatgpt_auth = ChatGPTAuth(self.settings_store.path)
        self.ai_api_key = os.environ.get('OPENAI_API_KEY', '').strip()
        self.ai_remember_key = bool(self.settings.get('ai', 'credentials', 'remember'))
        if not self.ai_api_key and self.ai_remember_key:
            self.ai_api_key = self.ai_credentials.load()
        self._init_window_sizes()
        self.project_catalog = ProjectCatalog(self.settings_store.path.with_name('projects.json'))
        apply_theme(self, self.settings.theme)
        self.resource_library = ResourceLibrary(self.settings_store.path.with_name('voxel_library.json'))
        self.history_window = None
        localization.reload()
        localization.set_language(self.settings.language)
        if self.settings.language != localization.language_code:
            self.settings = replace(self.settings, language=localization.language_code)
        self.title(tr('app.title'))
        self.checkerboard_enabled = tk.BooleanVar(value=self.settings.checkerboard_background)
        self.tool_titles: dict[str, str] = {}
        self.tool_tooltips: dict[str, Tooltip] = {}
        self._make_menu()
        self._make_ui()
        self._make_settings_ui()
        self._init_workspace()
        self._import_recent_projects()
        self._tab_changed()
        self.protocol("WM_DELETE_WINDOW", self.request_exit)
        self.file_drop_target = FileDropTarget(self, self._open_dropped_files)

    def _set_window_icon(self) -> None:
        # Keep the existing icon.ico in the project root; PyInstaller bundles it.
        candidates = [Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent.parent)) / 'icon.ico',
                      Path(__file__).resolve().parent.parent / 'icon.ico']
        for icon_path in candidates:
            if icon_path.is_file():
                try:
                    self.iconbitmap(default=str(icon_path))
                    return
                except tk.TclError:
                    pass  # .ico is supported on Windows; don't block Linux launches.

