import tkinter as tk
from collections.abc import Callable
from tkinter import ttk
from PIL import Image, ImageDraw, ImageTk

from pixel_studio.ui.theme import MUTED, RAISED, TEXT


class ClosableNotebook(ttk.Notebook):
    def __init__(self, master: tk.Misc, on_close: Callable[[str], None]) -> None:
        self._on_close = on_close
        self._pressed_tab: str | None = None
        self._close_images = []
        style = ttk.Style(master)
        for color in (MUTED, "#ffffff"):
            image = tk.PhotoImage(master=master, width=16, height=12)
            for offset in range(8):
                image.put(color, (6 + offset, 2 + offset))
                image.put(color, (13 - offset, 2 + offset))
            self._close_images.append(image)
        if "StudioNotebook.close" not in style.element_names():
            style.element_create("StudioNotebook.close", "image", self._close_images[0],
                                 ("selected", self._close_images[1]))
            # The clam tab element supports explicit colors on Windows too.
            style.element_create("StudioNotebook.tab", "from", "clam", "tab")
        style.layout("Studio.TNotebook.Tab", [
            ("StudioNotebook.tab", {"sticky": "nswe", "children": [
                ("Notebook.padding", {"sticky": "nswe", "children": [
                    ("Notebook.label", {"side": "left", "sticky": ""}),
                    ("StudioNotebook.close", {"side": "right", "sticky": ""}),
                ]}),
            ]}),
        ])
        super().__init__(master, style="Studio.TNotebook")
        self.badges = {}
        for mode in ('2D', '3D'):
            badge = Image.new('RGBA', (25, 18))
            draw = ImageDraw.Draw(badge)
            draw.rounded_rectangle((0, 0, 24, 17), radius=4, fill=RAISED)
            draw.text((12, 9), mode, anchor='mm', fill=TEXT)
            self.badges[mode] = ImageTk.PhotoImage(badge, master=self)
        self.bind("<ButtonPress-1>", self._press_close)
        self.bind("<ButtonRelease-1>", self._release_close)

    def _close_tab_at(self, x: int, y: int) -> str | None:
        if self.identify(x, y) != "StudioNotebook.close":
            return None
        try:
            return self.tabs()[self.index(f"@{x},{y}")]
        except (tk.TclError, IndexError):
            return None

    def _press_close(self, event: tk.Event) -> str | None:
        self._pressed_tab = self._close_tab_at(event.x, event.y)
        if self._pressed_tab is not None:
            return "break"
        return None

    def _release_close(self, event: tk.Event) -> str | None:
        pressed_tab = self._pressed_tab
        self._pressed_tab = None
        if pressed_tab is None:
            return None
        if pressed_tab == self._close_tab_at(event.x, event.y):
            self._on_close(pressed_tab)
        return "break"
