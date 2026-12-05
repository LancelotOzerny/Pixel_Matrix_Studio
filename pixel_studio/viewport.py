"""Compatibility alias for editors.pixel.viewport."""
import sys
from .editors.pixel import viewport as _implementation
sys.modules[__name__] = _implementation
