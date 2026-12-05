"""Compatibility alias for ui.dialogs.settings_form."""
import sys
from .ui.dialogs import settings_form as _implementation
sys.modules[__name__] = _implementation
