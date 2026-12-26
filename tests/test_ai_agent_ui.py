"""Integration checks intended for a system with a working Tk display."""
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
import unittest
from unittest.mock import patch

from pixel_studio.app import PixelStudioApp
from pixel_studio.settings import SettingsStore


class AgentPanelUITests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        try:
            with patch('pixel_studio.app.SettingsStore',
                       return_value=SettingsStore(Path(directory.name) / 'settings.json')):
                self.app = PixelStudioApp()
        except tk.TclError as exc:
            self.skipTest(f'Tk display unavailable: {exc}')
        self.addCleanup(self.app.destroy)
        self.app._create_document(8, 8)
        self.app.geometry('1120x700')
        self.app.toggle_ai_agent()
        self.app.update()
        self.panel = self.app.ai_panel

    def test_screenshot_attachment_draft_apply_and_undo(self):
        self.panel.attach_screenshot()
        self.assertEqual(len(self.panel._session().attachments), 1)
        original = self.app.document
        draft = self.panel._capture()
        draft.set_pixels([0, 0], {'a': '#00ff00'}, ['aa'])
        session = self.panel._session()
        session.pending, session.preview = draft, draft.screenshot()
        self.panel.refresh()
        self.assertEqual(self.app.document, original)
        self.panel.apply()
        self.assertEqual(self.app.document.to_image().getpixel((0, 0)), (0, 255, 0, 255))
        self.app.viewport.editor.undo()
        self.app.viewport.refresh()
        self.assertEqual(self.app.document, original)

    def test_explicit_chat_apply_uses_editor_without_provider(self):
        draft = self.panel._capture()
        draft.set_pixels([0, 0], {'a': '#ff0000'}, ['a'])
        session = self.panel._session()
        session.pending, session.preview = draft, draft.screenshot()
        field = self.panel.input
        self.panel._clear_placeholder()
        field.delete('1.0', 'end')
        field.insert('1.0', 'Примени изменения')
        with patch('pixel_studio.ui.panels.ai_agent.create_provider') as provider:
            self.panel.send()
        provider.assert_not_called()
        self.assertIsNone(session.pending)
        self.assertEqual(self.app.document.to_image().getpixel((0, 0)), (255, 0, 0, 255))

    def test_stale_draft_is_not_applied(self):
        draft = self.panel._capture()
        draft.set_pixels([0, 0], {'a': '#ff0000'}, ['a'])
        session = self.panel._session()
        session.pending, session.preview = draft, draft.screenshot()
        editor = self.app.viewport.editor
        editor.begin()
        editor.stroke((1, 1), (1, 1), (0, 255, 0, 255))
        editor.commit()
        self.app.viewport.refresh()
        self.panel.apply()
        self.assertEqual(self.app.document.to_image().getpixel((0, 0)), (0, 0, 0, 0))
        self.assertIsNotNone(session.pending)

    def test_enter_sends_and_shift_enter_adds_newline(self):
        field = self.panel.input
        field.focus_force()
        self.app.update()
        self.panel._clear_placeholder()
        field.delete('1.0', 'end')
        field.insert('1.0', 'Первая строка')
        with patch.object(self.panel, 'send') as send:
            field.event_generate('<Shift-Return>')
            self.app.update()
            self.assertEqual(field.get('1.0', 'end-1c'), 'Первая строка\n')
            send.assert_not_called()
            field.event_generate('<Return>')
            self.app.update()
            send.assert_called_once()

    def test_settings_panel_and_resize(self):
        self.app.show_settings('ai')
        self.app.update()
        self.assertIsNotNone(self.app.setting_values['ai_prefix'])
        self.assertIsNotNone(self.app.setting_values['ai_suffix'])
        self.app._close_settings()
        self.app.geometry('950x500')
        self.app.update()
        self.assertTrue(self.panel.send_button.winfo_ismapped())
        self.panel.app.toggle_ai_agent()
        self.assertFalse(self.panel.winfo_manager())
