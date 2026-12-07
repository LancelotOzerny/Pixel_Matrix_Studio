from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image


@dataclass(frozen=True)
class PixelDocument:
    width: int
    height: int
    palette: dict[str, tuple[int, int, int, int]]
    pixels: tuple[str, ...]
    name: str
    source: Path | None
    metadata: dict = field(default_factory=dict)

    @property
    def canvas_mode(self):
        return self.metadata.get('canvas_bounds', {}).get('mode', 'fixed')

    @property
    def canvas_origin(self):
        return tuple(self.metadata.get('canvas_bounds', {}).get('origin', (0, 0)))

    @property
    def used_color_count(self) -> int:
        return len({symbol for row in self.pixels for symbol in row})

    def _rgba_rows(self, rows):
        colors = {symbol: bytes(color) for symbol, color in self.palette.items()}
        previous = None
        for row in rows:
            if row != previous:
                encoded = b"".join(colors[symbol] for symbol in row)
                previous = row
            yield encoded

    def to_image(self) -> Image.Image:
        return Image.frombytes("RGBA", (self.width, self.height), b"".join(self._rgba_rows(self.pixels)))

    def _render_rows(self, image, rows):
        for y, data in zip(rows, self._rgba_rows(self.pixels[y] for y in rows)):
            image.paste(Image.frombytes("RGBA", (self.width, 1), data), (0, y))

    def update_image(self, image: Image.Image, previous: "PixelDocument"):
        """Update cached RGBA rows and return their vertical span, if any."""
        if any(self.palette.get(symbol) != color for symbol, color in previous.palette.items()):
            return self.to_image(), (0, self.height)
        if image.size != (self.width, self.height):
            return self._resize_image(image, previous), (0, self.height)
        changed = [y for y, (old, new) in enumerate(zip(previous.pixels, self.pixels)) if old != new]
        self._render_rows(image, changed)
        return image, (changed[0], changed[-1] + 1) if changed else None

    def _resize_image(self, image, previous):
        """Keep already-rendered pixels in the overlap as the canvas grows."""
        transparent = next((symbol for symbol, color in self.palette.items() if color == (0, 0, 0, 0)), None)
        x, y = self.canvas_origin
        old_x, old_y = previous.canvas_origin
        left, top = max(x, old_x), max(y, old_y)
        right = min(x + self.width, old_x + previous.width)
        bottom = min(y + self.height, old_y + previous.height)
        if transparent is None or left >= right or top >= bottom:
            return self.to_image()

        result = Image.new("RGBA", (self.width, self.height))
        result.paste(image, (old_x - x, old_y - y))
        prefix = transparent * (left - x)
        suffix = transparent * (x + self.width - right)
        blank = transparent * self.width
        changed = []
        for index, row in enumerate(self.pixels):
            world_y = index + y
            expected = blank
            if top <= world_y < bottom:
                existing = previous.pixels[world_y - old_y]
                expected = prefix + existing[left - old_x:right - old_x] + suffix
            if row != expected:
                changed.append(index)
        self._render_rows(result, changed)
        return result
