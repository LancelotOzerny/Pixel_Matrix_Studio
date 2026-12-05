import unittest
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from pixel_studio.library import ResourceLibrary
from pixel_studio.shortcuts import event_key, event_binding, canonical, accepts_editor_shortcuts

from pixel_studio.history import record, step
from pixel_studio.project_format import project_type, versioned


class SharedHistoryTests(unittest.TestCase):
    def test_limit_and_redo_branch(self):
        undo, redo = [], [99]
        for value in range(5):
            record(undo, redo, value, limit=3)
        self.assertEqual(undo, [2, 3, 4])
        self.assertEqual(redo, [])
        self.assertEqual(step(undo, redo, 5), (True, 4))
        self.assertEqual(step(undo, redo, 4, forward=True), (True, 5))
        step(undo, redo, 5)
        record(undo, redo, 4)
        self.assertEqual(redo, [])

    def test_empty(self):
        self.assertEqual(step([], [], None), (False, None))


class ProjectFormatTests(unittest.TestCase):
    def test_legacy_and_metadata(self):
        for kind, raw in [("2D", {"pixels": ["a"], "custom": 42}),
                          ("3D", {"size": [1, 1, 1], "layers": [], "custom": 42})]:
            self.assertEqual(project_type(raw), kind)
            saved = versioned(raw, kind)
            self.assertEqual(project_type(saved), kind)
            self.assertEqual(saved["custom"], 42)
            self.assertNotIn("format_version", raw)

    def test_future_and_conflict(self):
        with self.assertRaises(ValueError):
            project_type({"format_version": 999})
        with self.assertRaises(ValueError):
            project_type({"mode": "voxel", "project_type": "2D"})


class ResourceTests(unittest.TestCase):
    def test_legacy_and_shared_namespaces(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'voxel_library.json'
            path.write_text(json.dumps({'colors': ['#abcdef'], 'templates': {'a': {}}, 'custom': 7}), encoding='utf-8')
            library = ResourceLibrary(path)
            self.assertEqual(library.for_mode('3D')['colors'], ['#abcdef'])
            library.for_mode('2D')['templates']['test'] = {'sample': {}}
            library.save()
            restored = ResourceLibrary(path)
            self.assertEqual(restored.for_mode('2D')['templates'], {'test': {'sample': {}}})
            self.assertEqual(restored.for_mode('3D')['templates'], {'a': {}})
            self.assertEqual(restored.data['custom'], 7)


class ShortcutTests(unittest.TestCase):
    def test_windows_physical_and_linux_key(self):
        event = SimpleNamespace(keycode=90, keysym='Cyrillic_ya', state=4)
        self.assertEqual(event_key(event, 'win32'), 'z')
        event = SimpleNamespace(keycode=52, keysym='z', state=4)
        self.assertEqual(event_key(event, 'linux'), 'z')
        self.assertEqual(canonical('Control + z'), 'CTRL+Z')

    def test_russian_layout_linux(self):
        for keysym, expected in [('Cyrillic_ya', 'z'), ('Cyrillic_YA', 'z'),
                                 ('Cyrillic_es', 'c'), ('Cyrillic_em', 'v'),
                                 ('Cyrillic_es', 'c'), ('Cyrillic_yeru', 's'),
                                 ('Cyrillic_i', 'b'), ('Cyrillic_u', 'e'),
                                 ('я', 'z'), ('Ы', 's'), ('Return', 'return')]:
            event = SimpleNamespace(keycode=0, keysym=keysym, state=4)
            self.assertEqual(event_key(event, 'linux'), expected)

    def test_text_focus(self):
        for name in ('Entry', 'TEntry', 'Text', 'TCombobox', 'TSpinbox'):
            event = SimpleNamespace(widget=SimpleNamespace(winfo_class=lambda: name))
            self.assertFalse(accepts_editor_shortcuts(event))


if __name__ == "__main__":
    unittest.main()
