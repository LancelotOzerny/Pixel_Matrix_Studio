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
    return PixelDocument(width, height, palette, tuple(rows), name.strip(), path, data)


def document_data(document: PixelDocument) -> dict:
    """Preserve unknown fields and original color spelling where possible."""
    data = dict(document.metadata)
    original = data.get("palette", {})
    palette = {}
    for symbol, color in document.palette.items():
        previous = original.get(symbol)
        if previous is not None and _parse_color(previous, symbol) == color:
            palette[symbol] = previous
        else:
            palette[symbol] = ("transparent" if color == (0, 0, 0, 0) else
                               "#" + "".join(f"{v:02X}" for v in color[:3 if color[3] == 255 else 4]))
    data.update(width=document.width, height=document.height, palette=palette,
                pixels=list(document.pixels))
    if "name" not in data and "fileName" not in data:
        data["name"] = document.name
    return data


def save_document(document: PixelDocument, path: str | Path) -> None:
    # Replace only after a complete write; a failed write leaves the source intact.
    import os
    import tempfile
    path = Path(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(document_data(document), stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
