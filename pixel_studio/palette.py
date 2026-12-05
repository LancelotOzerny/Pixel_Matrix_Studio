"""Compatibility alias for ui.panels.palette."""
import sys
from .ui.panels import palette as _implementation
sys.modules[__name__] = _implementation
