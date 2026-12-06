"""Remember the editor window size separately from the welcome page."""
from dataclasses import replace
import tkinter as tk


class WindowSizeMixin:
    def _init_window_sizes(self):
        self._home_window_size = None
        self._home_window_maximized = False
        self._editor_normal_size = self.settings.editor_window_size
        self._editor_window_active = False
        self.bind('<Configure>', self._remember_editor_normal_size, add='+')

    def _window_maximized(self):
        if self.state() == 'zoomed':
            return True
        if self.tk.call('tk', 'windowingsystem') == 'x11':
            try:
                return bool(self.attributes('-zoomed'))
            except tk.TclError:
                pass
        return False

    def _set_window_maximized(self, maximized):
        if self._window_maximized() == maximized:
            return
        try:
            if self.tk.call('tk', 'windowingsystem') == 'x11':
                self.attributes('-zoomed', maximized)
            else:
                self.state('zoomed' if maximized else 'normal')
        except tk.TclError:
            pass

    def _current_window_size(self):
        return self.winfo_width(), self.winfo_height()

    def _apply_window_size(self, size, maximized):
        if size is not None:
            min_width, min_height = self.minsize()
            width = max(min_width, min(size[0], self.winfo_screenwidth()))
            height = max(min_height, min(size[1], self.winfo_screenheight()))
            self._set_window_maximized(False)
            self.geometry(f'{width}x{height}')
        self._set_window_maximized(maximized)

    def _remember_editor_normal_size(self, event):
        if (event.widget is self and self._editor_window_active
                and self.state() == 'normal' and not self._window_maximized()):
            self._editor_normal_size = (event.width, event.height)

    def _restore_editor_window_size(self):
        self.update_idletasks()
        self._home_window_size = self._current_window_size()
        self._home_window_maximized = self._window_maximized()
        size = self.settings.editor_window_size
        if size is not None:
            self._apply_window_size(size, self.settings.editor_window_maximized)
        self._editor_normal_size = size or self._home_window_size
        self._editor_window_active = True

    def _save_editor_window_size(self):
        self.update_idletasks()
        maximized = self._window_maximized()
        if self.state() == 'normal' and not maximized:
            self._editor_normal_size = self._current_window_size()
        settings = replace(self.settings, editor_window_size=self._editor_normal_size,
                           editor_window_maximized=maximized)
        self.settings = settings
        try:
            self.settings_store.save(settings)
        except OSError:
            pass

    def _restore_home_window_size(self):
        self._editor_window_active = False
        self._apply_window_size(self._home_window_size, self._home_window_maximized)
        self._home_window_size = None
