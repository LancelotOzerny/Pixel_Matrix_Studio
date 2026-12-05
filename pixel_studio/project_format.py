"""Compatibility alias for core.project_format."""
import sys
from .core import project_format as _implementation
sys.modules[__name__] = _implementation
