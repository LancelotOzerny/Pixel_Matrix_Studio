"""Regression tests for named layouts and drag-and-drop target calculation."""
import tempfile
import unittest
from pathlib import Path
from pixel_studio.ui.workspace.store import WorkspaceStore, normalize, DEFAULT
from pixel_studio.ui.workspace.docking import DockingMixin


class WorkspaceTests(unittest.TestCase):
    def test_persistence_and_reset(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'workspaces.json'
            store = WorkspaceStore(path)
            layout = store.current()
            layout['sidebar'] = 'floating'
            layout['geometry']['sidebar'] = '320x440+80+80'
            layout['hierarchy'] = 'left'
            layout['sketch_tabbed'] = True
            store.save_as('Custom', layout)
            reopened = WorkspaceStore(path)
            self.assertEqual(reopened.active, 'Custom')
            self.assertEqual(reopened.current(), normalize(layout))
            self.assertEqual(reopened.reset(), DEFAULT)
            self.assertEqual(reopened.select('Custom'), normalize(layout))
            self.assertEqual(reopened.delete('Custom'), DEFAULT)

    def test_invalid_layout(self):
        layout = normalize({'sidebar': 'bad', 'widths': {'2D': -1},
                            'geometry': {'sidebar': 'invalid'}, 'tools': 'false'})
        self.assertEqual(layout['sidebar'], 'right')
        self.assertEqual(layout['widths']['2D'], 180)
        self.assertEqual(layout['geometry'], {})
        self.assertTrue(layout['tools'])

    def test_drop_targets(self):
        class Container:
            def winfo_rootx(self): return 100
            def winfo_rooty(self): return 100
            def winfo_width(self): return 1000
            def winfo_height(self): return 600
        container = Container()
        for point, expected in [((110, 400), 'left'), ((1090, 400), 'right'),
                                ((600, 110), 'top'), ((600, 690), 'bottom'),
                                ((600, 400), 'floating'), ((50, 400), 'floating')]:
            with self.subTest(point=point):
                self.assertEqual(DockingMixin._drop_position(container, *point), expected)
