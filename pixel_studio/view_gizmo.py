"""Compatibility alias for editors.voxel.ui.view_gizmo."""
import sys
from .editors.voxel.ui import view_gizmo as _implementation
sys.modules[__name__] = _implementation
