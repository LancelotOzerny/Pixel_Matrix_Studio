"""Platform-independent shortcut normalization shared by both editors."""
import sys

TEXT_WIDGETS = {'Entry', 'TEntry', 'Spinbox', 'TSpinbox', 'Text', 'TCombobox'}


def event_key(event, platform=None):
    platform = sys.platform if platform is None else platform
    code = event.keycode
    if platform == 'win32' and 65 <= code <= 90:
        return chr(code).lower()
    if platform == 'win32' and code in (187, 189):
        return '+' if code == 187 else '-'
    key = event.keysym.lower()
    return {'plus': '+', 'equal': '+', 'minus': '-'}.get(key, key)


def canonical(value):
    return value.replace(' ', '').upper().replace('CONTROL+', 'CTRL+')


def event_binding(event):
    return ('CTRL+' if event.state & 4 else '') + event_key(event).upper()


def accepts_editor_shortcuts(event):
    return event.widget.winfo_class() not in TEXT_WIDGETS
