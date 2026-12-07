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


class PixelBoundsTests(unittest.TestCase):
    def setUp(self):
        from pixel_studio.editor import BLACK, TRANSPARENT, Editor
        from pixel_studio.model import PixelDocument
        self.black = BLACK
        self.editor = Editor(PixelDocument(
            2, 2, {'.': TRANSPARENT, 'x': BLACK}, ('x.', '..'), 'test', None,
            {'canvas_bounds': project_bounds('2D', 'dynamic', (2, 2))}))

    def test_growth_undo_redo_and_round_trip(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from pixel_studio.parser import load_document, save_document

        editor = self.editor
        editor.begin()
        editor.stroke((-2, -1), (-1, -1), self.black)
        editor.commit()
        self.assertEqual(editor.document.canvas_origin, (-2, -1))
        self.assertEqual(editor.document.pixels, ('xx..', '..x.', '....'))
        editor.undo()
        self.assertEqual(editor.document.canvas_origin, (0, 0))
        editor.redo()
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'project.json'
            save_document(editor.document, path)
            loaded = load_document(path)
        self.assertEqual(loaded.canvas_mode, 'dynamic')
        self.assertEqual(loaded.canvas_origin, (-2, -1))
        self.assertEqual(loaded.pixels, editor.document.pixels)

    def test_paste_move_and_shape_expand_on_all_sides(self):
        editor = self.editor
        editor.paste_selection(((self.black,),), (-1, 2))
        self.assertEqual(editor.document.canvas_origin, (-1, 0))
        editor.preview_move(4, -4)
        editor.finish_selection()
        self.assertEqual(editor.document.canvas_origin, (-1, -2))
        self.assertEqual(editor.document.to_image().getpixel((4, 0)), self.black)
        editor.draw_shape('line', (0, 3), (6, 3), self.black)
        self.assertEqual(editor.document.width, 7)

    def test_switch_to_fixed_and_clip_after_confirmed_resize(self):
        editor = self.editor
        bounds = editor.resize_bounds(1, 1, ('right', 'bottom'), 'fixed')
        self.assertEqual(editor.cropped_pixel_count(bounds), 1)
        editor.resize_canvas(1, 1, ('right', 'bottom'), mode='fixed')
        doc = editor.document
        editor.stroke((-3, -3), (-1, -1), self.black)
        editor.paste_selection(((self.black,),), (1, 1))
        self.assertEqual(editor.document, doc)
        editor.undo()
        self.assertEqual(editor.document.canvas_mode, 'dynamic')

    def test_over_limit_move_keeps_source_pixels(self):
        editor = self.editor
        before = editor.document
        editor.select((0, 0), (0, 0))
        editor.preview_move(4096, 0)
        editor.finish_selection()
        self.assertEqual(editor.document, before)
