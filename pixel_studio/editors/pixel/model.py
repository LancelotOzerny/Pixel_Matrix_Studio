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
    def used_color_count(self) -> int:
        return len({symbol for row in self.pixels for symbol in row})

    def to_image(self) -> Image.Image:
        image = Image.new("RGBA", (self.width, self.height))
        image.putdata([self.palette[symbol] for row in self.pixels for symbol in row])
        return image
