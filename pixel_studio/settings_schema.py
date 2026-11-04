"""Declarative descriptions of settings and their editable field types."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class FieldType(str, Enum):
    BOOLEAN = "boolean"
    STRING = "string"
    NUMBER = "number"
    SIZE = "size"
    COLOR = "color"


@dataclass(frozen=True)
class SettingField:
    key: str
    label_key: str
    field_type: FieldType
    storage_keys: tuple[str, ...] = ()
    minimum: int | None = None
    maximum: int | None = None

    @property
    def keys(self) -> tuple[str, ...]:
        return self.storage_keys or (self.key,)


@dataclass(frozen=True)
class SettingGroup:
    title_key: str
    fields: tuple[SettingField, ...]


@dataclass(frozen=True)
class SettingCategory:
    key: str
    title_key: str
    groups: tuple[SettingGroup, ...]


SETTINGS_SCHEMA = (
    SettingCategory(
        "appearance", "settings.appearance", (
            SettingGroup("settings.image", (
                SettingField("background_color", "settings.background", FieldType.COLOR),
                SettingField("checkerboard_background", "settings.checkerboard", FieldType.BOOLEAN),
            )),
            SettingGroup("settings.grid", (
                SettingField("grid_size", "settings.size", FieldType.SIZE,
                             ("grid_width", "grid_height"), minimum=1, maximum=2_147_483_647),
                SettingField("grid_color", "settings.line_color", FieldType.COLOR),
            )),
        ),
    ),
    SettingCategory(
        "hotkeys", "settings.hotkeys", (
            SettingGroup("settings.system", (
                SettingField("hotkeys.export_png", "settings.export_png", FieldType.STRING),
            )),
            SettingGroup("settings.view", (
                SettingField("hotkeys.toggle_checkerboard", "settings.toggle_checkerboard", FieldType.STRING),
                SettingField("hotkeys.fit_image", "settings.fit", FieldType.STRING),
                SettingField("hotkeys.center_image", "settings.center", FieldType.STRING),
                SettingField("hotkeys.zoom_in", "settings.zoom_in", FieldType.STRING),
                SettingField("hotkeys.zoom_out", "settings.zoom_out", FieldType.STRING),
            )),
            SettingGroup("settings.editor", (
                SettingField("hotkeys.select", "tools.select", FieldType.STRING),
                SettingField("hotkeys.pencil", "tools.pencil", FieldType.STRING),
                SettingField("hotkeys.eraser", "tools.eraser", FieldType.STRING),
                SettingField("hotkeys.fill", "tools.fill", FieldType.STRING),
                SettingField("hotkeys.eyedropper", "tools.eyedropper", FieldType.STRING),
                SettingField("hotkeys.pan", "tools.pan", FieldType.STRING),
            )),
        ),
    ),
)


def all_fields() -> tuple[SettingField, ...]:
    return tuple(field for category in SETTINGS_SCHEMA for group in category.groups for field in group.fields)
