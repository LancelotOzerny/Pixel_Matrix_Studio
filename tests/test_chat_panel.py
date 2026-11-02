import json
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pixel_studio.app import PixelStudioApp
from pixel_studio.chatgpt import ChatGPTError
from pixel_studio.settings import SettingsStore


class FakeClient:
    def __init__(self):
        self.data = {"profiles": {}}
        self.connected = False
        self.profile = {}
        self.requests = []
        self.fail = False
        self.response = json.dumps(dict(name="Knight", width=2, height=1,
                                        palette={"x": "#FF0000", ".": "transparent"}, pixels=["x."]))
        self.main_thread = threading.get_ident()

    def sign_in(self, cancel, new_account=False):
        assert threading.get_ident() != self.main_thread
        self.profile = {"email": "test@example.com"}
        self.data = {"active": "test-account", "profiles": {"test-account": self.profile}}
        self.connected = True

    def list_models(self):
        return [{"name": "Account model", "slug": "account-model"}]

    def send(self, messages, model, on_text, cancel):
        assert threading.get_ident() != self.main_thread
        if self.fail:
            raise ChatGPTError("Test connection failure")
        self.requests.append((messages, model))
        on_text(self.response[:20])
        on_text(self.response[20:])
        return self.response

    def sign_out(self):
        self.connected = False
        return ""


class ChatPanelTests(unittest.TestCase):
    def test_panel_login_messages_history_failure_and_logout(self):
        with TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as directory:
            client = FakeClient()
            with patch("pixel_studio.app.SettingsStore", return_value=SettingsStore(Path(directory) / "settings.json")):
                with patch("pixel_studio.chat_panel.ChatGPTClient", return_value=client):
                    app = PixelStudioApp()
            errors = []
            app.report_callback_exception = lambda *args: errors.append(args)
            try:
                app.update()
                app.chat_visible.set(True)
                app._toggle_chat()
                app.update()
                pane = app.chat_panel
                self.assertTrue(pane.winfo_ismapped())
                self.assertTrue(pane.send_button.instate(["disabled"]))

                def finish_task():
                    deadline = time.monotonic() + 3
                    while pane._operation and time.monotonic() < deadline:
                        app.update()
                        time.sleep(0.01)
                    self.assertFalse(pane._operation)
                    self.assertFalse(errors, errors)

                app.show_settings("Chat GPT")
                self.assertEqual(app.settings_sections.select(), str(app.chat_settings))
                pane.sign_in_button.invoke()
                finish_task()
                self.assertIn("test@example.com", pane.account_status.get())
                self.assertEqual(pane.model_picker.get(), "Account model")
                app.show_editor()
                for text in ("First message", "Second message"):
                    pane.prompt.insert("1.0", text)
                    pane.send_button.invoke()
                    finish_task()
                self.assertEqual(len(client.requests[1][0]), 3)
                self.assertEqual(client.requests[1][1], "account-model")
                self.assertIn("Knight", pane.transcript.get("1.0", "end"))
                self.assertEqual(len(pane._history), 4)
                self.assertEqual(len(app.tabs), 2)
                self.assertEqual(app.document.to_image().getpixel((0, 0)), (255, 0, 0, 255))
                self.assertEqual(app.document.to_image().getpixel((1, 0)), (0, 0, 0, 0))
                self.assertEqual(len(list((Path(directory) / "generated").glob("*.json"))), 2)
                client.response = '<svg xmlns="http://www.w3.org/2000/svg"></svg>'
                pane.prompt.insert("1.0", "Invalid image")
                pane.send_button.invoke()
                finish_task()
                self.assertEqual(len(app.tabs), 2)
                self.assertIn("Ожидался JSON", pane.activity.get())
                self.assertEqual(len(pane._history), 6)
                client.fail = True
                pane.prompt.insert("1.0", "Retry this")
                pane.send_button.invoke()
                finish_task()
                self.assertEqual(pane.prompt.get("1.0", "end").strip(), "Retry this")
                self.assertEqual(len(pane._history), 6)
                self.assertIn("Test connection failure", pane.activity.get())
                pane.sign_out_button.invoke()
                finish_task()
                self.assertFalse(pane._history)
                self.assertTrue(pane.send_button.instate(["disabled"]))
                app.chat_visible.set(False)
                app._toggle_chat()
                app.update()
                self.assertFalse(pane.winfo_ismapped())
            finally:
                app.destroy()


if __name__ == "__main__":
    unittest.main()
