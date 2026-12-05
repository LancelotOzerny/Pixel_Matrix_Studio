"""Compatibility alias for ui.panels.sketch."""
import sys
from .ui.panels import sketch as _implementation
sys.modules[__name__] = _implementation
