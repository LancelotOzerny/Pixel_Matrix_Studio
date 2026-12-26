import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from pixel_studio.settings_schema import FieldType, SettingsCatalog, all_fields, categories
from pixel_studio.settings import EditorSettings, SettingsStore


class SettingsSchemaTests(unittest.TestCase):
    def test_default_json_exposes_current_sections_and_field_types(self):
        self.assertEqual([category.key for category in categories()], ['appearance', 'hotkeys', 'ai'])
        types = {field.field_type for field in all_fields()}
        self.assertTrue({FieldType.BOOLEAN, FieldType.STRING, FieldType.SIZE, FieldType.COLOR}.issubset(types))
        size = next(field for field in all_fields() if field.keys == ('grid_width', 'grid_height'))
        self.assertEqual(size.default, [32, 32])
        self.assertEqual(size.minimum, 1)

    def test_connect_adds_sections_in_file_order(self):
        data = {
            'sections': [{'name': 'module.section', 'code': 'module'}],
            'settings': [{'section_code': 'module', 'name': 'module.group', 'items': [
                {'name': 'module.value', 'title': 'module.title', 'type': 'number', 'default': 3,
                 'minimum': 1, 'maximum': 5}
            ]}]
        }
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'module-settings.json'
            path.write_text(json.dumps(data), encoding='utf-8')
            catalog = SettingsCatalog()
            catalog.connect(path)
        field = catalog.fields()[0]
        self.assertEqual(catalog.categories()[0].key, 'module')
        self.assertEqual(field.field_type, FieldType.NUMBER)
        self.assertEqual(field.default_for(0), 3)

    def test_invalid_configuration_is_rejected(self):
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'bad.json'
            path.write_text('{"sections": [], "settings": [{"section_code": "missing"}]}', encoding='utf-8')
            with self.assertRaises(ValueError):
                SettingsCatalog().connect(path)

    def test_values_are_read_and_persisted_by_section_group_and_setting_codes(self):
        settings = EditorSettings().with_value('appearance', 'grid', 'grid_size', [4, 5])
        self.assertEqual(settings.get('appearance', 'grid', 'grid_size'), [4, 5])
        self.assertEqual(settings.grid_width, 4)
        with TemporaryDirectory() as temporary:
            store = SettingsStore(Path(temporary) / 'settings.json')
            store.save(settings)
            self.assertEqual(store.load().get('appearance', 'grid', 'grid_size'), [4, 5])

    def test_ai_provider_defaults_and_models_are_persisted_separately(self):
        settings = EditorSettings()
        self.assertEqual(settings.get('ai', 'agent', 'ai_provider'), 'OpenAI')
        settings = settings.with_value('ai', 'agent', 'ai_provider', 'GitHub Copilot')
        settings = settings.with_value('ai', 'agent', 'ai_github_model', 'gpt-vision')
        settings = settings.with_value('ai', 'agent', 'ai_chatgpt_model', 'gpt-plan')
        settings = settings.with_value('ai', 'agent', 'ai_ollama_model', 'local-vision')
        with TemporaryDirectory() as temporary:
            store = SettingsStore(Path(temporary) / 'settings.json')
            store.save(settings)
            restored = store.load()
            self.assertEqual(restored.get('ai', 'agent', 'ai_provider'), 'GitHub Copilot')
            self.assertEqual(restored.get('ai', 'agent', 'ai_github_model'), 'gpt-vision')
            self.assertEqual(restored.get('ai', 'agent', 'ai_chatgpt_model'), 'gpt-plan')
            self.assertEqual(restored.get('ai', 'agent', 'ai_ollama_model'), 'local-vision')
            self.assertEqual(restored.get('ai', 'agent', 'ai_model'), 'gpt-6.1-terra')
