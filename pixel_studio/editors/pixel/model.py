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

    def to_image(self) -> Image.Image:
        image = Image.new("RGBA", (self.width, self.height))
        image.putdata([self.palette[symbol] for row in self.pixels for symbol in row])
        return image

    def update_image(self, image: Image.Image, previous: "PixelDocument") -> Image.Image:
        """Update cached RGBA rows when their symbols keep the same meaning."""
        if (image.size != (self.width, self.height)
                or any(self.palette.get(symbol) != color for symbol, color in previous.palette.items())):
            return self.to_image()
        colors = {symbol: bytes(color) for symbol, color in self.palette.items()}
        for y, (old, new) in enumerate(zip(previous.pixels, self.pixels)):
            if old != new:
                row = Image.frombytes("RGBA", (self.width, 1), b"".join(colors[symbol] for symbol in new))
                image.paste(row, (0, y))
        return image
