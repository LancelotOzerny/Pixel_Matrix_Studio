"""Compatibility alias for core.library."""
import sys
from .core import library as _implementation
sys.modules[__name__] = _implementation
