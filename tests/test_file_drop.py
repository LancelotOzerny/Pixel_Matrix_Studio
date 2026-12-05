import ctypes
import json
import struct
import sys
import unittest
from ctypes import wintypes
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pixel_studio.app import PixelStudioApp
from pixel_studio.settings import SettingsStore


@unittest.skipUnless(sys.platform == "win32", "Windows file drops")
class FileDropTests(unittest.TestCase):
    def test_asynchronous_drops_in_mainloop(self):
        with TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as directory:
            directory = Path(directory)
            path = directory / "drop file.json"
            path.write_text(json.dumps({"width": 2, "height": 1, "palette": {"x": "#FF0000"},
                                        "pixels": ["xx"]}), encoding="utf-8")
            with patch("pixel_studio.app.SettingsStore", return_value=SettingsStore(directory / "settings.json")):
                app = PixelStudioApp()
            errors = []
            app.report_callback_exception = lambda *args: errors.append(args)
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
            kernel.GlobalAlloc.restype = wintypes.HGLOBAL
            kernel.GlobalLock.argtypes = [wintypes.HGLOBAL]
            kernel.GlobalLock.restype = ctypes.c_void_p
            kernel.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
            user = ctypes.WinDLL("user32", use_last_error=True)
            user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            user.PostMessageW.restype = wintypes.BOOL

            def post_drop():
                payload = struct.pack("<IiiII", 20, 0, 0, 0, 1)
                payload += (str(path) + "\0\0").encode("utf-16-le")
                handle = kernel.GlobalAlloc(0x42, len(payload))
                assert handle
                pointer = kernel.GlobalLock(handle)
                ctypes.memmove(pointer, payload, len(payload))
                kernel.GlobalUnlock(handle)
                assert user.PostMessageW(app.file_drop_target._hwnd, 0x233, handle, 0)

            def verify():
                try:
                    assert not errors, errors
                    assert len(app.tabs) == 1
                    assert app.document.source == path
                    assert app.status.get() == "[2x1] drop file.json"
                    app.close_tab()
                    assert not app.tabs
                    print("OK: asynchronous Windows drops in mainloop, duplicate selection, status and tab close", flush=True)
                finally:
                    app.destroy()

            app.after(100, post_drop)
            app.after(300, post_drop)
            app.after(500, post_drop)
            app.after(900, verify)
            app.mainloop()
            assert not errors, errors
            assert app.file_drop_target._hwnd is None


if __name__ == "__main__":
    unittest.main()
