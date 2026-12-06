"""Shared project creation bounds, separate from object geometry."""
from math import prod


def project_bounds(kind, mode, size):
    if kind not in ('2D', '3D') or mode not in ('fixed', 'dynamic'):
        raise ValueError('Invalid project kind or canvas mode')
    dimensions, limit, volume = (2, 4096, 2_000_000) if kind == '2D' else (3, 128, 262144)
    if (len(size) != dimensions or any(type(n) is not int or not 1 <= n <= limit for n in size)
            or prod(size) > volume):
        raise ValueError('Invalid canvas dimensions')
    return {'mode': mode, 'size': list(size)}
