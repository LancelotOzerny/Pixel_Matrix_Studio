from pathlib import Path

from .model import PixelDocument


def save_png(document: PixelDocument, destination: str | Path) -> None:
    document.to_image().save(destination, format="PNG")
