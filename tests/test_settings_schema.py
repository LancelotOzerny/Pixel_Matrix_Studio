import unittest

from pixel_studio.settings_schema import FieldType, SETTINGS_SCHEMA, SettingField, all_fields


class SettingsSchemaTests(unittest.TestCase):
    def test_schema_exposes_every_base_field_type(self):
        types = {field.field_type for field in all_fields()}
        self.assertIn(FieldType.BOOLEAN, types)
        self.assertIn(FieldType.STRING, types)
        self.assertIn(FieldType.SIZE, types)
        self.assertIn(FieldType.COLOR, types)
        number = SettingField('zoom_step', 'settings.zoom_in', FieldType.NUMBER, minimum=1, maximum=10)
        self.assertEqual(number.keys, ('zoom_step',))

    def test_size_field_keeps_two_storage_keys_and_bounds(self):
        size = next(field for field in all_fields() if field.key == 'grid_size')
        self.assertEqual(size.keys, ('grid_width', 'grid_height'))
        self.assertEqual(size.minimum, 1)
        self.assertEqual(size.maximum, 2_147_483_647)
        self.assertEqual([category.key for category in SETTINGS_SCHEMA], ['appearance', 'hotkeys'])
