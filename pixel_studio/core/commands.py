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


class CommandMixin:
    @staticmethod
    def _canonical_hotkey(value: str) -> str:
        return canonical(value)

    def _event_hotkey(self, event) -> str:
        return event_binding(event)

    def _hotkey_pressed(self, event):
        if not accepts_editor_shortcuts(event):
            return None
        key = event_key(event)
        voxel = self.active_voxel
        if event.state & 4:
            shift = bool(event.state & 1)
            common = {
                's': lambda: self.save_file(save_as=shift),
                'z': lambda: self.history_action('redo' if shift else 'undo'),
                'y': lambda: self.history_action('redo'),
                'o': self.load_file,
                'n': self.create_document,
                'w': self.close_tab,
            }
            if key in common:
                return self._shortcut(common[key])
        if voxel is not None:
            return voxel.dispatch_key(event)
        if event.state & 4:
            actions = {'d': lambda: self.selection_action('duplicate'),
                       'c': lambda: self.selection_action('copy'),
                       'x': lambda: self.selection_action('cut'),
                       'v': lambda: self.selection_action('paste')}
            if key in actions:
                return self._shortcut(actions[key])
        elif key == 'delete':
            return self._shortcut(lambda: self.selection_action('delete'))
        elif key in ('return', 'escape'):
            return self._shortcut(lambda: self.viewport.finish(cancel=key == 'escape'))
        hotkey = self._event_hotkey(event)
        for action, binding in self.settings.hotkeys.items():
            if binding and self._canonical_hotkey(binding) == hotkey:
                self._run_hotkey_action(action)
                return 'break'
        return None

    def _run_hotkey_action(self, action: str) -> None:
        actions = {
            'export_png': self.export_png,
            'toggle_checkerboard': self._toggle_checkerboard_from_hotkey,
            'fit_image': lambda: self._view_action('fit'),
            'center_image': lambda: self._view_action('center'),
            'zoom_in': self.viewport.zoom_in,
            'zoom_out': self.viewport.zoom_out,
            'select': lambda: self.select_tool('select'),
            'pencil': lambda: self.select_tool('pencil'),
            'eraser': lambda: self.select_tool('eraser'),
            'fill': lambda: self.select_tool('fill'),
            'eyedropper': lambda: self.select_tool('eyedropper'),
            'pan': lambda: self.select_tool('pan'),
        }
        actions[action]()

    def _toggle_checkerboard_from_hotkey(self) -> None:
        self.checkerboard_enabled.set(not self.checkerboard_enabled.get())
        self.toggle_checkerboard()

    def _shortcut(self, action):
        action()
        return "break"

    def show_history(self):
        if self._workspace_layout['history'] == 'hidden':
            self.set_panel_position('history', 'floating')
        else:
            self._apply_history_panel()
            if (self._workspace_layout['history_target'] == 'sidebar'
                    and self._workspace_layout['history_relative'] == 'tab'):
                self._select_panel_tab('history')
            elif self.history_window is not None:
                self.history_window.lift()

    def history_action(self, action):
        voxel = self.active_voxel
        if voxel is not None:
            voxel.history(action == 'redo')
            return
        viewport = self.viewport
        if viewport.editor is not None:
            getattr(viewport.editor, action)()
            viewport.refresh()

