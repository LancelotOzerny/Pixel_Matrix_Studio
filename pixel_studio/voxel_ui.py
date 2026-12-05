"""Backward-compatible import for the voxel workspace."""
import sys
from .editors.voxel import window as _implementation
sys.modules[__name__] = _implementation
