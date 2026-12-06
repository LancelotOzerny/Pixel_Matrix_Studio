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

    def test_signed_desktop_coordinates(self):
        for x, y in ((-1400, 100), (1920, 80), (100, -900), (-1200, -600)):
            with self.subTest(x=x, y=y):
                geometry = DockingMixin._geometry_string((x, y, 320, 440))
                self.assertEqual(geometry, f'320x440+{x}+{y}')
                self.assertEqual(normalize({'geometry': {'sidebar': geometry}})['geometry']['sidebar'], geometry)

    def test_delete_inactive_workspace(self):
        with tempfile.TemporaryDirectory() as directory:
            store = WorkspaceStore(Path(directory) / 'workspaces.json')
            store.save_as('First', store.current())
            store.save_as('Second', store.current())
            store.delete('First')
            self.assertEqual(store.active, 'Second')
            self.assertNotIn('First', store.layouts)
            self.assertIn('Default', store.layouts)

    def test_history_group_persistence(self):
        for position in ('left', 'right', 'top', 'bottom', 'tab'):
            layout = normalize({'history': 'right', 'history_target': 'sidebar',
                                'history_relative': position})
            self.assertEqual(layout['history_target'], 'sidebar')
            self.assertEqual(layout['history_relative'], position)
        self.assertEqual(normalize({'history': 'hidden', 'history_target': 'sidebar'})['history_target'], 'editor')

    def test_reverse_history_drop(self):
        from pixel_studio.ui.workspace.docking import OPPOSITE
        class Panel:
            def winfo_rootx(self): return 100
            def winfo_rooty(self): return 100
            def winfo_width(self): return 400
            def winfo_height(self): return 400
        panel = Panel()
        for point, expected in [((300, 490), 'bottom'), ((300, 140), 'top'),
                                ((110, 300), 'left'), ((490, 300), 'right'),
                                ((300, 110), 'tab')]:
            drop = DockingMixin._panel_drop_target(panel, 'history', *point)
            self.assertEqual(drop[:2], (expected, 'history'))
            self.assertEqual(OPPOSITE[OPPOSITE[expected]], expected)

    def test_tool_edge_anchors(self):
        from pixel_studio.ui.panels.tools import FloatingToolPanel
        for point, expected in [((2, 200), 'left'), ((798, 200), 'right'),
                                ((400, 3), 'top'), ((400, 397), 'bottom'),
                                ((400, 200), 'free'), ((-10, 200), 'free')]:
            self.assertEqual(FloatingToolPanel.edge_at(*point, 800, 400), expected)

    def test_tool_position_persistence(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'workspaces.json'
            store = WorkspaceStore(path)
            layout = store.current()
            layout['tool_anchor'] = 'right'
            layout['tool_xy'] = {'2D': [0, 40], '3D': [20, 70]}
            store.save_as('Tools', layout)
            self.assertEqual(WorkspaceStore(path).current()['tool_xy'], layout['tool_xy'])
            self.assertEqual(WorkspaceStore(path).current()['tool_anchor'], 'right')
