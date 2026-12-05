"""Compatibility alias for ui.panels.history."""
import sys
from .ui.panels import history as _implementation
sys.modules[__name__] = _implementation
