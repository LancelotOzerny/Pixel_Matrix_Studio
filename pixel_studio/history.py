"""Compatibility alias for core.history."""
import sys
from .core import history as _implementation
sys.modules[__name__] = _implementation
