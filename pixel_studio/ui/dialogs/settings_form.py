"""Tk renderer for declarative editor-setting fields."""
from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from pixel_studio.core.localization import tr
from pixel_studio.ui.panels.palette import Tooltip
from pixel_studio.core.settings_schema import FieldType, SettingField


class SettingsFormRenderer:
    def __init__(self, values: dict[str, tk.Variable], choose_color: Callable[[str], None]) -> None:
        self.values = values
        self.choose_color = choose_color

    def render(self, parent: ttk.Frame, field: SettingField) -> None:
        if field.field_type is FieldType.BOOLEAN:
            widget = ttk.Checkbutton(parent, text=tr(field.label_key), variable=self.values[field.keys[0]])
            widget.pack(anchor='w', pady=4)
            Tooltip(widget, tr(field.title_key))
            return
        row = ttk.Frame(parent)
        row.pack(fill='x', pady=4)
        label = ttk.Label(row, text=tr(field.label_key))
        label.pack(side='left', padx=(0, 12))
        Tooltip(label, tr(field.title_key))
        if field.field_type is FieldType.STRING:
            ttk.Entry(row, width=18, textvariable=self.values[field.keys[0]]).pack(side='right')
        elif field.field_type is FieldType.NUMBER:
            controls = ttk.Frame(row)
            controls.pack(side='right')
            self._number(controls, field, field.keys[0])
        elif field.field_type is FieldType.SIZE:
            controls = ttk.Frame(row)
            controls.pack(side='right')
            self._number(controls, field, field.keys[0])
            ttk.Label(controls, text=' × ').pack(side='left')
            self._number(controls, field, field.keys[1])
            ttk.Label(controls, text=tr('settings.pixels')).pack(side='left')
        elif field.field_type is FieldType.COLOR:
            ttk.Button(row, text=tr('settings.choose'), command=lambda key=field.keys[0]: self.choose_color(key)).pack(
                side='right')
            ttk.Entry(row, width=12, textvariable=self.values[field.keys[0]]).pack(side='right', padx=(0, 8))
        else:  # Kept explicit so unsupported field types fail during development.
            raise ValueError(f'Unsupported settings field type: {field.field_type}')

    def _number(self, parent: ttk.Frame, field: SettingField, key: str) -> None:
        minimum = field.minimum if field.minimum is not None else -2_147_483_648
        maximum = field.maximum if field.maximum is not None else 2_147_483_647
        ttk.Spinbox(parent, from_=minimum, to=maximum, width=8, textvariable=self.values[key]).pack(side='left')
