"""Compatibility alias for core.localization."""
import sys
from .core import localization as _implementation
sys.modules[__name__] = _implementation
