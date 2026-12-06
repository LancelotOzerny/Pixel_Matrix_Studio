import unittest

from pixel_studio.projects.bounds import project_bounds


class ProjectBoundsTests(unittest.TestCase):
    def test_creation_modes(self):
        for kind, size in (('2D', (32, 64)), ('3D', (16, 32, 64))):
            for mode in ('fixed', 'dynamic'):
                self.assertEqual(project_bounds(kind, mode, size),
                                 {'mode': mode, 'size': list(size)})

    def test_invalid_dimensions(self):
        for kind, size in (('2D', (0, 1)), ('2D', (4096, 4096)),
                           ('3D', (129, 1, 1)), ('3D', (128, 128, 128)),
                           ('3D', (1, 1)), ('2D', (True, 1))):
            with self.subTest(kind=kind, size=size), self.assertRaises(ValueError):
                project_bounds(kind, 'fixed', size)
