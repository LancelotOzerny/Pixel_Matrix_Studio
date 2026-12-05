"""Compatibility alias for projects.exporters.png."""
import sys
from .projects.exporters import png as _implementation
sys.modules[__name__] = _implementation
