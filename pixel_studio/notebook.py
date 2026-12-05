"""Compatibility alias for ui.workspace.notebook."""
import sys
from .ui.workspace import notebook as _implementation
sys.modules[__name__] = _implementation
