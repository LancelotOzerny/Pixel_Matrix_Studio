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


class NewProjectDialogTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from pixel_studio.ui.theme import apply_theme
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        apply_theme(self.root, 'dark')
        self.root.geometry('800x600')
        self.root.update()

    def test_dynamic_disables_dimensions_without_resizing(self):
        from unittest.mock import Mock
        from pixel_studio.ui.dialogs.new_project import NewProjectDialog
        create = Mock()
        dialog = NewProjectDialog(self.root, create)
        self.root.update()
        self.assertTrue(dialog.overrideredirect())
        self.assertTrue(dialog.size_section.winfo_ismapped())
        geometry = dialog.geometry()
        self.assertTrue(dialog.inputs[2].instate(('disabled',)))
        dialog.mode_buttons['dynamic'].invoke()
        self.root.update()
        self.assertTrue(dialog.size_section.winfo_ismapped())
        self.assertTrue(all(entry.instate(('disabled',)) for entry in dialog.inputs))
        dialog.kind_buttons['3D'].invoke()
        self.root.update()
        self.assertEqual(dialog.geometry(), geometry)
        dialog.dimensions[0].set('invalid')
        dialog.submit()
        create.assert_called_once_with('3D', 'dynamic', (16, 16, 16))

    def test_fixed_three_axes_and_validation(self):
        from unittest.mock import Mock, patch
        from pixel_studio.ui.dialogs.new_project import NewProjectDialog
        create = Mock()
        dialog = NewProjectDialog(self.root, create, '3D')
        dialog.mode_buttons['fixed'].invoke()
        self.root.update()
        self.assertTrue(dialog.size_section.winfo_ismapped())
        self.assertTrue(dialog.axis_fields[2].winfo_ismapped())
        self.assertTrue(all(not entry.instate(('disabled',)) for entry in dialog.inputs))
        dialog.dimensions[2].set('129')
        with patch('pixel_studio.ui.dialogs.new_project.messagebox.showerror') as error:
            dialog.submit()
        error.assert_called_once()
        create.assert_not_called()
        dialog.dimensions[2].set('32')
        dialog.submit()
        create.assert_called_once_with('3D', 'fixed', (16, 16, 32))
