import json
import re
from pathlib import Path

from pixel_studio.core.localization import tr

from pixel_studio.editors.pixel.model import PixelDocument
from pixel_studio.core.project_format import project_type, versioned


from .bounds import canvas_bounds


class PixelFormatError(ValueError):
    pass


_HEX = re.compile(r"^#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?$")


def _parse_color(value: object, symbol: str) -> tuple[int, int, int, int]:
    if isinstance(value, str) and value.lower() == "transparent":
        return 0, 0, 0, 0
    if not isinstance(value, str) or not _HEX.fullmatch(value):
        raise PixelFormatError(
            tr("parser.color", symbol=symbol)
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
        raise PixelFormatError(tr("parser.read", error=exc)) from exc
    except json.JSONDecodeError as exc:
        raise PixelFormatError(tr("parser.json", line=exc.lineno, message=exc.msg)) from exc

    if not isinstance(data, dict):
        raise PixelFormatError(tr("parser.root"))
    try:
        kind = project_type(data)
    except ValueError as exc:
        raise PixelFormatError(str(exc)) from exc
    if kind != "2D":
        raise PixelFormatError("Expected 2D project")
    width, height = data.get("width"), data.get("height")
    if type(width) is not int or type(height) is not int or not (1 <= width <= 4096) or not (1 <= height <= 4096):
        raise PixelFormatError(tr("parser.dimensions"))
    if width * height > 2_000_000:
        raise PixelFormatError(tr("parser.too_large"))

    bounds = data.get('canvas_bounds')
    if bounds is not None:
        try:
            if not isinstance(bounds, dict):
                raise ValueError('Invalid canvas bounds')
            data['canvas_bounds'] = canvas_bounds(
                '2D', bounds.get('mode'), (width, height), bounds.get('origin', (0, 0)))
        except (TypeError, ValueError) as exc:
            raise PixelFormatError(str(exc)) from exc

    raw_palette = data.get("palette")
    if not isinstance(raw_palette, dict) or not raw_palette:
        raise PixelFormatError(tr("parser.palette"))
    palette = {}
    for symbol, color in raw_palette.items():
        if not isinstance(symbol, str) or len(symbol) != 1:
            raise PixelFormatError(tr("parser.palette_symbol"))
        palette[symbol] = _parse_color(color, symbol)

    rows = data.get("pixels")
    if not isinstance(rows, list) or len(rows) != height:
        raise PixelFormatError(tr("parser.pixels_rows", height=height))
    for y, row in enumerate(rows, start=1):
        if not isinstance(row, str) or len(row) != width:
            raise PixelFormatError(tr("parser.pixels_width", row=y, width=width))
        for x, symbol in enumerate(row, start=1):
            if symbol not in palette:
                raise PixelFormatError(tr("parser.unknown_symbol", symbol=symbol, row=y, column=x))

    name = data.get("name", data.get("fileName", path.stem))
    if not isinstance(name, str) or not name.strip():
        raise PixelFormatError(tr("parser.name"))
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
    save_json(versioned(document_data(document), '2D'), path)


def save_json(data: dict, path: str | Path) -> None:
    # Replace only after a complete write; a failed write leaves the source intact.
    import os
    import tempfile
    path = Path(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
