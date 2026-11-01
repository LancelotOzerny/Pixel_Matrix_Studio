import json
import re
from pathlib import Path

from .model import PixelDocument


class PixelFormatError(ValueError):
    pass


_HEX = re.compile(r"^#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?$")


def _parse_color(value: object, symbol: str) -> tuple[int, int, int, int]:
    if isinstance(value, str) and value.lower() == "transparent":
        return 0, 0, 0, 0
    if not isinstance(value, str) or not _HEX.fullmatch(value):
        raise PixelFormatError(
            f"Цвет '{symbol}': ожидается #RRGGBB, #RRGGBBAA или transparent."
        )
    digits = value[1:]
    if len(digits) == 6:
        digits += "FF"
    return tuple(int(digits[i:i + 2], 16) for i in (0, 2, 4, 6))


def load_document(path: str | Path) -> PixelDocument:
    path = Path(path)
    try:
        with path.open("r", encoding="utf-8-sig") as stream:
            data = json.load(stream)
    except (OSError, UnicodeError) as exc:
        raise PixelFormatError(f"Не удалось прочитать файл: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise PixelFormatError(f"Ошибка JSON, строка {exc.lineno}: {exc.msg}") from exc

    if not isinstance(data, dict):
        raise PixelFormatError("Корень JSON должен быть объектом.")
    width, height = data.get("width"), data.get("height")
    if type(width) is not int or type(height) is not int or not (1 <= width <= 4096) or not (1 <= height <= 4096):
        raise PixelFormatError("width и height должны быть целыми числами от 1 до 4096.")
    if width * height > 2_000_000:
        raise PixelFormatError("Слишком большое изображение: максимум 2 000 000 пикселей.")

    raw_palette = data.get("palette")
    if not isinstance(raw_palette, dict) or not raw_palette:
        raise PixelFormatError("palette должен быть непустым объектом.")
    palette = {}
    for symbol, color in raw_palette.items():
        if not isinstance(symbol, str) or len(symbol) != 1:
            raise PixelFormatError("Ключи palette должны состоять ровно из одного символа.")
        palette[symbol] = _parse_color(color, symbol)

    rows = data.get("pixels")
    if not isinstance(rows, list) or len(rows) != height:
        raise PixelFormatError(f"pixels должен содержать ровно {height} строк.")
    for y, row in enumerate(rows, start=1):
        if not isinstance(row, str) or len(row) != width:
            raise PixelFormatError(f"Строка {y}: ожидается ровно {width} символов.")
        for x, symbol in enumerate(row, start=1):
            if symbol not in palette:
                raise PixelFormatError(f"Неизвестный символ '{symbol}' в строке {y}, столбце {x}.")

    name = data.get("name", data.get("fileName", path.stem))
    if not isinstance(name, str) or not name.strip():
        raise PixelFormatError("name должен быть непустой строкой.")
    return PixelDocument(width, height, palette, tuple(rows), name.strip(), path)
