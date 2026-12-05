"""Compatibility alias for ui.workspace.file_drop."""
import sys
from .ui.workspace import file_drop as _implementation
sys.modules[__name__] = _implementation
