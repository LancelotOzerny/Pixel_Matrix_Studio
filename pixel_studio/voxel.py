"""Compatibility alias for editors.voxel.model."""
import sys
from .editors.voxel import model as _implementation
sys.modules[__name__] = _implementation
