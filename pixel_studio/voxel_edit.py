"""Compatibility alias for editors.voxel.editor."""
import sys
from .editors.voxel import editor as _implementation
sys.modules[__name__] = _implementation
