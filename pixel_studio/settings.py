import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .localization import tr


DEFAULT_HOTKEYS = {
    "export_png": "",
    "toggle_checkerboard": "Ctrl+G",
    "fit_image": "",
    "center_image": "",
    "zoom_in": "Ctrl++",
    "zoom_out": "Ctrl+-",
    "select": "M",
    "pencil": "B",
    "eraser": "E",
    "fill": "G",
    "eyedropper": "I",
    "pan": "V",
}


@dataclass(frozen=True)
class EditorSettings:
    background_color: str = "#FFF"
    grid_width: int = 32
    grid_height: int = 32
    grid_color: str = "#aaa"
    checkerboard_background: bool = True
    recent_files: tuple[str, ...] = ()
    hotkeys: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_HOTKEYS))
    language: str = "ru"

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
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(asdict(settings), indent=2), encoding="utf-8")
        temporary.replace(self.path)
