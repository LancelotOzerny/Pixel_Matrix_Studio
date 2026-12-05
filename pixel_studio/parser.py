"""Compatibility alias for projects.serialization."""
import sys
from .projects import serialization as _implementation
sys.modules[__name__] = _implementation
