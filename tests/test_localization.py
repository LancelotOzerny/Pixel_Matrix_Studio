import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from pixel_studio.localization import Localization


class LocalizationTests(unittest.TestCase):
    def write_language(self, directory: Path, filename: str, data: dict) -> None:
        (directory / filename).write_text(json.dumps(data), encoding='utf-8')

    def test_loads_metadata_and_ignores_invalid_files(self):
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            self.write_language(directory, 'ru.json', {'language': {'code': 'ru', 'name': 'Русский'},
                                                       'message': 'Привет'})
            (directory / 'broken.json').write_text('{', encoding='utf-8')
            self.write_language(directory, 'missing-name.json', {'language': {'code': 'bad'}})
            self.write_language(directory, 'wrong-name.json', {'language': {'code': 'other', 'name': 'Другой'}})
            localization = Localization(directory)
            self.assertEqual(localization.available_languages(), {'ru': 'Русский'})

    def test_nested_lookup_fallback_formatting_and_switching(self):
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            self.write_language(directory, 'ru.json', {
                'language': {'code': 'ru', 'name': 'Русский'},
                'menu': {'file': 'Файл'}, 'message': 'Привет, {name}!'
            })
            self.write_language(directory, 'other.json', {
                'language': {'code': 'other', 'name': 'Другой'}, 'menu': {'file': 'File'}
            })
            localization = Localization(directory)
            self.assertEqual(localization.tr('message', name='Мир'), 'Привет, Мир!')
            self.assertEqual(localization.set_language('other'), 'other')
            self.assertEqual(localization.tr('menu.file'), 'File')
            self.assertEqual(localization.tr('message', name='Мир'), 'Привет, Мир!')
            self.assertEqual(localization.tr('missing.key'), 'missing.key')
            self.assertEqual(localization.set_language('absent'), 'ru')
