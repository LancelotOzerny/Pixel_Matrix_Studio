import json
import os
import re
from copy import deepcopy
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from pixel_studio.core.localization import tr
from pixel_studio.core.settings_schema import all_fields, categories
from pixel_studio.parser import save_json


def _configured_default(storage_key: str, fallback):
    for field in all_fields():
        if storage_key in field.keys:
            return field.default_for(field.keys.index(storage_key))
    return fallback


def _default_values() -> dict[str, dict[str, dict[str, object]]]:
    return {
        category.key: {
            group.code: {field.key: deepcopy(field.default) for field in group.fields}
            for group in category.groups
        }
        for category in categories()
    }


def _merged_values(values: object) -> dict[str, dict[str, dict[str, object]]]:
    if values is not None and not isinstance(values, dict):
        raise ValueError('Settings values must be an object.')
    merged = _default_values()
    for section, groups in (values or {}).items():
        if not isinstance(section, str) or not isinstance(groups, dict):
            raise ValueError('Settings values must be grouped by section and group codes.')
        target_section = merged.setdefault(section, {})
        for group, items in groups.items():
            if not isinstance(group, str) or not isinstance(items, dict):
                raise ValueError('Settings values must be grouped by section and group codes.')
            target_group = target_section.setdefault(group, {})
            target_group.update(deepcopy(items))
    return merged


DEFAULT_HOTKEYS = {
    key.removeprefix('hotkeys.'): field.default_for(index)
    for field in all_fields()
    for index, key in enumerate(field.keys)
    if key.startswith('hotkeys.')
}


@dataclass(frozen=True)
class EditorSettings:
    background_color: str = _configured_default('background_color', "#FFF")
    grid_width: int = _configured_default('grid_width', 32)
    grid_height: int = _configured_default('grid_height', 32)
    grid_color: str = _configured_default('grid_color', "#aaa")
    checkerboard_background: bool = _configured_default('checkerboard_background', True)
    recent_files: tuple[str, ...] = ()
    hotkeys: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_HOTKEYS))
    language: str = "ru"
    theme: str = "dark"
    values: dict[str, dict[str, dict[str, object]]] = field(default_factory=_default_values)
    editor_window_size: tuple[int, int] | None = None
    editor_window_maximized: bool = False

    def __post_init__(self) -> None:
        for color in (self.background_color, self.grid_color):
            if not isinstance(color, str) or not re.fullmatch(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})", color):
                raise ValueError(tr("settings_validation.color"))
        for size in (self.grid_width, self.grid_height):
            if type(size) is not int or size <= 0:
                raise ValueError(tr("settings_validation.grid_size"))
        if type(self.checkerboard_background) is not bool:
            raise ValueError(tr("settings_validation.checkerboard"))
        if not isinstance(self.recent_files, (list, tuple)) or any(not isinstance(path, str) for path in self.recent_files):
            raise ValueError(tr("settings_validation.recent"))
        object.__setattr__(self, "recent_files", tuple(self.recent_files[:10]))
        if not isinstance(self.hotkeys, dict) or any(not isinstance(key, str) or not isinstance(value, str)
                                                     for key, value in self.hotkeys.items()):
            raise ValueError(tr("settings_validation.hotkeys"))
        hotkeys = dict(DEFAULT_HOTKEYS)
        hotkeys.update({key: value.strip() for key, value in self.hotkeys.items() if key in hotkeys})
        object.__setattr__(self, "hotkeys", hotkeys)
        if not isinstance(self.language, str) or not self.language.strip():
            object.__setattr__(self, "language", "ru")
        if self.theme not in ('dark', 'light'):
            object.__setattr__(self, 'theme', 'dark')
        object.__setattr__(self, 'values', _merged_values(self.values))
        size = self.editor_window_size
        if (isinstance(size, (list, tuple)) and len(size) == 2
                and all(type(value) is int and 1 <= value <= 32768 for value in size)):
            object.__setattr__(self, 'editor_window_size', tuple(size))
        else:
            object.__setattr__(self, 'editor_window_size', None)
        if type(self.editor_window_maximized) is not bool:
            object.__setattr__(self, 'editor_window_maximized', False)

    def get(self, section_code: str, group_code: str, setting_code: str):
        field = next((field for field in all_fields()
                      if field.section_code == section_code and field.group_code == group_code and field.key == setting_code), None)
        if field is not None and field.storage_keys:
            if field.keys == ('grid_width', 'grid_height'):
                return [self.grid_width, self.grid_height]
            key = field.keys[0]
            if key.startswith('hotkeys.'):
                return self.hotkeys.get(key.removeprefix('hotkeys.'), field.default)
            if hasattr(self, key):
                return getattr(self, key)
        try:
            return self.values[section_code][group_code][setting_code]
        except KeyError:
            return field.default if field is not None else None

    def with_value(self, section_code: str, group_code: str, setting_code: str, value: object) -> 'EditorSettings':
        values = deepcopy(self.values)
        values.setdefault(section_code, {}).setdefault(group_code, {})[setting_code] = value
        changes: dict[str, object] = {'values': values}
        field = next((field for field in all_fields()
                      if field.section_code == section_code and field.group_code == group_code and field.key == setting_code), None)
        if field is not None and field.storage_keys:
            if field.field_type.name == 'SIZE' and isinstance(value, (list, tuple)) and len(value) == 2:
                changes.update(zip(field.keys, value))
            else:
                storage_key = field.keys[0]
                if storage_key.startswith('hotkeys.'):
                    hotkeys = dict(self.hotkeys)
                    hotkeys[storage_key.removeprefix('hotkeys.')] = value
                    changes['hotkeys'] = hotkeys
                elif hasattr(self, storage_key):
                    changes[storage_key] = value
        return replace(self, **changes)


class SettingsStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path if path is not None else (
            Path(os.environ.get("APPDATA") or Path.home() / ".config")
            / "PixelMatrixStudio" / "settings.json"
        )

    def load(self) -> EditorSettings:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return EditorSettings(**data)
        except (OSError, ValueError, TypeError):
            return EditorSettings()

    def save(self, settings: EditorSettings) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        save_json(asdict(settings), self.path)
