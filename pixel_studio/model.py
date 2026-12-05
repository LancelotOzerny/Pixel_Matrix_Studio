"""Compatibility alias for editors.pixel.model."""
import sys
from .editors.pixel import model as _implementation
sys.modules[__name__] = _implementation
