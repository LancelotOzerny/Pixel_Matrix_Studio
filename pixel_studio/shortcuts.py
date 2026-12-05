"""Platform-independent shortcut normalization shared by both editors."""
import sys

TEXT_WIDGETS = {'Entry', 'TEntry', 'Spinbox', 'TSpinbox', 'Text', 'TCombobox'}

# Tk/X11 reports Cyrillic keysyms rather than Latin letters under Russian
# layouts. Normalize the standard ЙЦУКЕН positions without changing text input.
_RUSSIAN_KEYS = dict(zip(
    'йцукенгшщзхъфывапролджэячсмитьбюё',
    'qwertyuiop[]asdfghjkl;\'zxcvbnm,.`',
))
_RUSSIAN_KEYSYMS = dict(zip(
    'shorti tse u ka ie en ghe sha shcha ze ha hardsign ef yeru ve a pe er o el de zhe e ya che es em i te softsign be yu io'.split(),
    'qwertyuiop[]asdfghjkl;\'zxcvbnm,.`',
))


def event_key(event, platform=None):
    platform = sys.platform if platform is None else platform
    code = event.keycode
    if platform == 'win32' and 65 <= code <= 90:
        return chr(code).lower()
    if platform == 'win32' and code in (187, 189):
        return '+' if code == 187 else '-'
    key = event.keysym.lower()
    if key.startswith('cyrillic_'):
        return _RUSSIAN_KEYSYMS.get(key.removeprefix('cyrillic_'), key)
    if key in _RUSSIAN_KEYS:
        return _RUSSIAN_KEYS[key]
    return {'plus': '+', 'equal': '+', 'minus': '-'}.get(key, key)


def canonical(value):
    return value.replace(' ', '').upper().replace('CONTROL+', 'CTRL+')


def event_binding(event):
    return ('CTRL+' if event.state & 4 else '') + event_key(event).upper()


def accepts_editor_shortcuts(event):
    return event.widget.winfo_class() not in TEXT_WIDGETS
