"""Compatibility alias for core.settings."""
import sys
from .core import settings as _implementation
sys.modules[__name__] = _implementation
