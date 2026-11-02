import json
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class EditorSettings:
    background_color: str = "#FFF"
    grid_width: int = 32
    grid_height: int = 32
    grid_color: str = "#aaa"
    checkerboard_background: bool = True
    recent_files: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for color in (self.background_color, self.grid_color):
            if not isinstance(color, str) or not re.fullmatch(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})", color):
                raise ValueError("Цвет должен быть указан в формате #RGB или #RRGGBB.")
        for size in (self.grid_width, self.grid_height):
            if type(size) is not int or size <= 0:
                raise ValueError("Ширина и высота сетки должны быть положительными целыми числами.")
        if type(self.checkerboard_background) is not bool:
            raise ValueError("Параметр шахматного фона должен быть булевым значением.")
        if not isinstance(self.recent_files, (list, tuple)) or any(not isinstance(path, str) for path in self.recent_files):
            raise ValueError("Список недавних файлов должен содержать пути строками.")
        object.__setattr__(self, "recent_files", tuple(self.recent_files[:10]))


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
