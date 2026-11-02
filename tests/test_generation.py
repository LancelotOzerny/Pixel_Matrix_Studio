import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock

from pixel_studio.app import PixelStudioApp
from pixel_studio.generation import image_response_data
from pixel_studio.parser import PixelFormatError, load_document, parse_document


class GenerationTests(unittest.TestCase):
    def setUp(self):
        self.data = dict(name="Knight", width=3, height=2,
                         palette={"x": "#123456", ".": "transparent"}, pixels=[".x.", "xxx"])

    def test_plain_and_fenced_json_use_existing_pixel_format(self):
        text = json.dumps(self.data)
        for response in (text, "```json\n" + text + "\n```", "Image:\n```json\n" + text + "\n```"):
            parsed = parse_document(image_response_data(response), "generated.json")
            image = parsed.to_image()
            self.assertEqual(image.size, (3, 2))
            self.assertEqual(image.getpixel((0, 0)), (0, 0, 0, 0))
            self.assertEqual(image.getpixel((1, 0)), (18, 52, 86, 255))

    def test_invalid_responses_do_not_create_files_or_tabs(self):
        with TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as directory:
            app = SimpleNamespace(settings_store=SimpleNamespace(path=Path(directory) / "settings.json"),
                                  _show_document=Mock())
            for response in ('<svg xmlns="example"></svg>', '{"width":', '[]',
                             json.dumps(dict(self.data, pixels=[".x."])),
                             json.dumps(dict(self.data, pixels=[".x.", "xx"])),
                             json.dumps(dict(self.data, pixels=[".x.", "xAx"]))):
                with self.assertRaises(PixelFormatError):
                    PixelStudioApp._open_generated_image(app, response)
            app._show_document.assert_not_called()
            self.assertFalse(list(Path(directory).iterdir()))

    def test_generated_json_is_saved_and_can_be_reopened(self):
        with TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as directory:
            app = SimpleNamespace(settings_store=SimpleNamespace(path=Path(directory) / "settings.json"),
                                  _show_document=Mock())
            # A model-provided name cannot choose an output directory.
            text = json.dumps(dict(self.data, name="../../CON/knight"))
            status = PixelStudioApp._open_generated_image(app, text)
            document, image = app._show_document.call_args.args
            self.assertEqual(document.source.parent, Path(directory) / "generated")
            self.assertTrue(document.source.is_file())
            self.assertEqual(load_document(document.source), document)
            self.assertEqual(image.size, (3, 2))
            self.assertIn("[3x2]", status)
            PixelStudioApp._open_generated_image(app, text)
            self.assertEqual(len(list((Path(directory) / "generated").glob("*.json"))), 2)


if __name__ == "__main__":
    unittest.main()
