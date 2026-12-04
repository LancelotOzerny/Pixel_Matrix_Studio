import unittest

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


if __name__ == "__main__":
    unittest.main()
