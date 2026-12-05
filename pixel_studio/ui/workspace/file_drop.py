import ctypes
import sys
import tkinter as tk
from collections import deque
from collections.abc import Callable
from ctypes import wintypes


class FileDropTarget:
    """Receive file drops on a Tk widget using the Windows shell."""

    def __init__(self, widget: tk.Misc, on_drop: Callable[[list[str]], None]) -> None:
        self._widget = widget
        self._on_drop = on_drop
        self._hwnd = None
        self._pending_drops: deque[list[str]] = deque()
        self._poll_id: str | None = None
        if sys.platform != "win32":
            return
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        window_proc = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                                        wintypes.WPARAM, wintypes.LPARAM)
        self._callback = window_proc(self._window_proc)
        self._set_proc = getattr(self._user32, "SetWindowLongPtrW", self._user32.SetWindowLongW)
        self._set_proc.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        self._set_proc.restype = ctypes.c_void_p
        self._user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT,
                                               wintypes.WPARAM, wintypes.LPARAM]
        self._user32.CallWindowProcW.restype = ctypes.c_ssize_t
        self._shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
        self._shell32.DragAcceptFiles.restype = None
        self._shell32.DragQueryFileW.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
        self._shell32.DragQueryFileW.restype = wintypes.UINT
        self._shell32.DragFinish.argtypes = [wintypes.HANDLE]
        self._shell32.DragFinish.restype = None
        hwnd = widget.winfo_id()
        ctypes.set_last_error(0)
        self._previous_proc = self._set_proc(hwnd, -4, ctypes.cast(self._callback, ctypes.c_void_p))
        if not self._previous_proc:
            raise ctypes.WinError(ctypes.get_last_error())
        self._hwnd = hwnd
        self._shell32.DragAcceptFiles(hwnd, True)
        widget.bind("<Destroy>", self._destroy, add="+")
        self._poll_id = widget.after(50, self._dispatch_drops)

    def _window_proc(self, hwnd: int, message: int, wparam: int, lparam: int) -> int:
        if message == 0x0233:  # WM_DROPFILES
            paths = []
            try:
                count = self._shell32.DragQueryFileW(wparam, 0xFFFFFFFF, None, 0)
                for index in range(count):
                    length = self._shell32.DragQueryFileW(wparam, index, None, 0)
                    buffer = ctypes.create_unicode_buffer(length + 1)
                    self._shell32.DragQueryFileW(wparam, index, buffer, length + 1)
                    paths.append(buffer.value)
            finally:
                self._shell32.DragFinish(wparam)
            # Calling Tk here re-enters Tcl while its mainloop has released
            # Python's thread state. Only queue data in this native callback.
            self._pending_drops.append(paths)
            return 0
        return self._user32.CallWindowProcW(self._previous_proc, hwnd, message, wparam, lparam)

    def _dispatch_drops(self) -> None:
        self._poll_id = None
        try:
            while self._pending_drops and self._hwnd is not None:
                self._on_drop(self._pending_drops.popleft())
        finally:
            if self._hwnd is not None:
                self._poll_id = self._widget.after(50, self._dispatch_drops)

    def _destroy(self, event: tk.Event) -> None:
        if event.widget is self._widget and self._hwnd is not None:
            if self._poll_id is not None:
                self._widget.after_cancel(self._poll_id)
                self._poll_id = None
            self._pending_drops.clear()
            self._shell32.DragAcceptFiles(self._hwnd, False)
            self._set_proc(self._hwnd, -4, self._previous_proc)
            self._hwnd = None
