"""Compatibility alias for ui.panels.tools."""
import sys
from .ui.panels import tools as _implementation
sys.modules[__name__] = _implementation
