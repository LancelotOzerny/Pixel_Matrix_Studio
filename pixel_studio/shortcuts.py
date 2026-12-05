"""Compatibility alias for core.shortcuts."""
import sys
from .core import shortcuts as _implementation
sys.modules[__name__] = _implementation
