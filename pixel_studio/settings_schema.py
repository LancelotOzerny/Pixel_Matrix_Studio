"""Compatibility alias for core.settings_schema."""
import sys
from .core import settings_schema as _implementation
sys.modules[__name__] = _implementation
