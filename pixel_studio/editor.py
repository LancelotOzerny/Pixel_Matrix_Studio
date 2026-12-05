"""Compatibility alias for editors.pixel.editor."""
import sys
from .editors.pixel import editor as _implementation
sys.modules[__name__] = _implementation
