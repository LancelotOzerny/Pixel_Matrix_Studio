"""Compatibility alias for ui.theme."""
import sys
from .ui import theme as _implementation
sys.modules[__name__] = _implementation
