import json
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from types import SimpleNamespace

from pixel_studio.editor import Editor, BLACK, TRANSPARENT, line_points
from pixel_studio.model import PixelDocument
from pixel_studio.palette import parse_hex_color
from pixel_studio.parser import load_document, save_document, document_data
from pixel_studio.settings import DEFAULT_HOTKEYS, EditorSettings, SettingsStore
from pixel_studio.exporter import save_png

RED = (255, 0, 0, 255)
BLUE = (0, 0, 255, 255)


def document(rows=('rrrr', 'rrrr', 'rrrr')):
    return PixelDocument(len(rows[0]), len(rows), {'r': RED, 'b': BLUE, '.': TRANSPARENT},
                         rows, 'test', None)


class EditorTests(unittest.TestCase):
    def test_hex_palette_input_supports_short_standard_and_alpha(self):
        self.assertEqual(parse_hex_color('#f0A'), (255, 0, 170, 255))
        self.assertEqual(parse_hex_color('#123456'), (18, 52, 86, 255))
        self.assertEqual(parse_hex_color('#12345678'), (18, 52, 86, 120))
        self.assertIsNone(parse_hex_color('#12'))

    def test_checkerboard_setting_defaults_and_round_trips(self):
        self.assertTrue(EditorSettings().checkerboard_background)
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'settings.json'
            path.write_text('{"background_color": "#FFFFFF"}', encoding='utf-8')
            store = SettingsStore(path)
            self.assertTrue(store.load().checkerboard_background)
            store.save(EditorSettings(checkerboard_background=False))
            self.assertFalse(store.load().checkerboard_background)

    def test_recent_files_setting_is_limited_and_backwards_compatible(self):
        self.assertEqual(EditorSettings().recent_files, ())
        settings = EditorSettings(recent_files=[str(index) for index in range(12)])
        self.assertEqual(settings.recent_files, tuple(str(index) for index in range(10)))

    def test_hotkeys_merge_with_defaults(self):
        settings = EditorSettings(hotkeys={'eraser': 'Q', 'unknown': 'X'})
        self.assertEqual(settings.hotkeys['eraser'], 'Q')
        self.assertEqual(settings.hotkeys['pencil'], DEFAULT_HOTKEYS['pencil'])
        self.assertNotIn('unknown', settings.hotkeys)

    def test_palette_colors_can_be_added_changed_and_removed(self):
        editor = Editor(document(('rr',)))
        editor.begin()
        editor.ensure_color(BLACK)
        editor.commit()
        self.assertIn(BLACK, editor.document.palette.values())
        self.assertEqual(list(editor.document.to_image().getdata()), [RED, RED])
        editor.begin()
        editor.replace_color(BLACK, BLUE)
        editor.commit()
        self.assertIn(BLUE, editor.document.palette.values())
        self.assertNotIn(BLACK, editor.document.palette.values())
        editor.begin()
        editor.remove_color(RED)
        editor.commit()
        self.assertEqual(set(editor.document.to_image().getdata()), {TRANSPARENT})
        self.assertNotIn(RED, editor.document.palette.values())
        self.assertIn(BLUE, editor.document.palette.values())

    def test_continuous_stroke_is_one_undo_step(self):
        editor = Editor(document())
        before = editor.document
        editor.begin()
        editor.stroke((0, 0), (3, 2), BLACK)
        editor.stroke((3, 2), (0, 2), BLACK)
        editor.commit()
        after = editor.document
        self.assertEqual(len(editor.undo_stack), 1)
        self.assertTrue(editor.dirty)
        for x, y in line_points((0, 0), (3, 2)):
            self.assertEqual(after.to_image().getpixel((x, y)), BLACK)
        editor.undo()
        self.assertEqual(editor.document, before)
        self.assertFalse(editor.dirty)
        editor.redo()
        self.assertEqual(editor.document, after)

    def test_erase_transparency_clipping_and_noop(self):
        editor = Editor(document())
        editor.begin()
        editor.stroke((-3, 1), (8, 1), TRANSPARENT)
        editor.commit()
        self.assertEqual([editor.document.to_image().getpixel((x, 1)) for x in range(4)], [TRANSPARENT] * 4)
        editor.begin()
        editor.stroke((0, 1), (3, 1), TRANSPARENT)
        editor.commit()
        self.assertEqual(len(editor.undo_stack), 1)
        editor.undo()
        self.assertEqual(editor.document, document())

    def test_fill_four_neighbors_and_equal_rgba_symbols(self):
        editor = Editor(document(('rbrr', 'brbr', 'rrbr')))
        editor.begin()
        editor.fill(0, 0, BLACK)
        editor.commit()
        image = editor.document.to_image()
        self.assertEqual(image.getpixel((0, 0)), BLACK)
        self.assertEqual(image.getpixel((1, 1)), RED)
        before = editor.document
        for point in [(-1, 0), (4, 0), (0, 3)]:
            editor.fill(*point, BLUE)
        self.assertEqual(editor.document, before)
        editor = Editor(replace(document(('rrrr',)), palette={'r': RED, 'q': RED}, pixels=('rqqr',)))
        editor.fill(0, 0, TRANSPARENT)
        self.assertEqual(list(editor.document.to_image().getdata()), [TRANSPARENT] * 4)

    def test_large_fill_is_iterative_and_same_color_is_noop(self):
        editor = Editor(document(tuple('r' * 300 for _ in range(300))))
        editor.begin()
        editor.fill(0, 0, BLUE)
        editor.commit()
        self.assertEqual(set(editor.document.to_image().getdata()), {BLUE})
        editor.begin()
        editor.fill(0, 0, BLUE)
        editor.commit()
        self.assertEqual(len(editor.undo_stack), 1)

    def test_selection_preview_cancel_and_commit(self):
        editor = Editor(document(('rbrr', 'rrrr')))
        original = editor.document
        editor.select((1, 0), (0, 0))
        self.assertEqual(editor.selection, (0, 0, 2, 1))
        editor.preview_move(1, 1)
        image = editor.document.to_image()
        self.assertEqual(image.getpixel((0, 0)), RED)
        self.assertEqual(image.getpixel((2, 1)), RED)
        self.assertEqual(len(editor.undo_stack), 0)
        editor.finish_selection(cancel=True)
        self.assertEqual(editor.document, original)
        editor.select((0, 0), (1, 0))
        editor.preview_move(2, 0)
        editor.preview_move(1, 0)
        image = editor.document.to_image()
        self.assertEqual(image.getpixel((0, 0)), RED)
        self.assertEqual(image.getpixel((1, 0)), BLUE)
        self.assertEqual(image.getpixel((2, 0)), RED)
        editor.finish_selection()
        self.assertEqual(len(editor.undo_stack), 1)
        editor.undo()
        self.assertEqual(editor.document, original)
        editor.redo()
        self.assertEqual(editor.document.to_image().getpixel((2, 0)), BLUE)

    def test_selection_clips_and_moves_transparent_pixels(self):
        editor = Editor(document(('r.br', 'rrrr')))
        editor.select((0, 0), (2, 0))
        editor.preview_move(2, 0)
        image = editor.document.to_image()
        self.assertEqual([image.getpixel((x, 0)) for x in range(4)], [RED, TRANSPARENT, BLUE, RED])
        editor.finish_selection()
        editor.select((0, 1), (3, 1))
        editor.preview_move(-6, -6)
        editor.finish_selection()
        self.assertTrue(all(editor.document.to_image().getpixel((x, 1)) == TRANSPARENT for x in range(4)))

    def test_selection_delete_inverse_and_paste_are_undoable(self):
        editor = Editor(document(('rbrr', 'rrrr')))
        editor.select((0, 0), (1, 0))
        copied = editor.selection_colors()
        self.assertEqual(copied, ((RED, BLUE),))
        editor.delete_selection()
        self.assertEqual(editor.document.to_image().getpixel((0, 0)), TRANSPARENT)
        editor.undo()
        self.assertEqual(editor.document.to_image().getpixel((0, 0)), RED)
        editor.select((1, 0), (1, 0))
        editor.delete_outside_selection()
        image = editor.document.to_image()
        self.assertEqual(image.getpixel((1, 0)), BLUE)
        self.assertEqual(image.getpixel((0, 0)), TRANSPARENT)
        editor.paste_selection(copied, (2, 1))
        self.assertEqual(editor.selection, (2, 1, 4, 2))
        self.assertEqual(editor.document.to_image().getpixel((2, 1)), RED)

    def test_resize_canvas_uses_anchor_and_is_undoable(self):
        editor = Editor(document(('rb', 'br')))
        original = editor.document
        editor.resize_canvas(4, 3, ('right', 'bottom'))
        image = editor.document.to_image()
        self.assertEqual(image.getpixel((2, 1)), RED)
        self.assertEqual(image.getpixel((3, 2)), RED)
        self.assertEqual(image.getpixel((0, 0)), TRANSPARENT)
        editor.undo()
        self.assertEqual(editor.document, original)
        editor.resize_canvas(1, 1, ('right', 'bottom'))
        self.assertEqual(editor.document.to_image().getpixel((0, 0)), RED)

    def test_history_bound_and_branch(self):
        editor = Editor(document())
        for i in range(60):
            editor.begin()
            editor.stroke((0, 0), (0, 0), BLACK if i % 2 else BLUE)
            editor.commit()
        self.assertEqual(len(editor.undo_stack), 50)
        editor.undo()
        editor.begin()
        editor.stroke((1, 0), (1, 0), BLACK)
        editor.commit()
        self.assertFalse(editor.redo_stack)

    def test_json_round_trip_preserves_metadata_and_rgba(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'source.json'
            data = dict(width=4, height=1, palette={'r': '#ff0000', 'b': '#0000FF'},
                        pixels=['rbrr'], fileName='Original', author={'name': 'Author'}, version=7)
            path.write_text(json.dumps(data), encoding='utf-8')
            editor = Editor(load_document(path))
            self.assertEqual(document_data(editor.document), data)
            editor.begin()
            editor.stroke((0, 0), (0, 0), TRANSPARENT)
            editor.stroke((1, 0), (1, 0), (1, 2, 3, 128))
            editor.stroke((2, 0), (2, 0), BLACK)
            editor.commit()
            save_document(editor.document, path)
            loaded = load_document(path)
            self.assertEqual(list(loaded.to_image().getdata()), list(editor.document.to_image().getdata()))
            raw = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(raw['author'], data['author'])
            self.assertEqual(raw['fileName'], 'Original')
            self.assertEqual(raw['version'], 7)
            self.assertEqual(raw['palette']['r'], '#ff0000')
            save_png(loaded, Path(directory) / 'image.png')
            from PIL import Image
            with Image.open(Path(directory) / 'image.png') as image:
                self.assertEqual(list(image.getdata()), list(loaded.to_image().getdata()))

    def test_example_round_trip_and_atomic_write_failure(self):
        doc = load_document(Path(__file__).resolve().parents[1] / 'examples/grass_tile.json')
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'saved.json'
            save_document(doc, path)
            before = path.read_bytes()
            with patch('os.replace', side_effect=OSError('failed')):
                with self.assertRaises(OSError):
                    save_document(doc, path)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(list(Path(directory).iterdir()), [path])
            self.assertEqual(load_document(path).pixels, doc.pixels)


if __name__ == '__main__':
    unittest.main()
