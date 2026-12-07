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


def canvas_bounds(kind, mode, size, origin):
    """Build bounds with an inclusive world origin and exclusive upper edge."""
    if kind == '3D' and mode == 'dynamic':
        # The scene is sparse. Fixed-canvas limits do not bound its world extent.
        if len(size) != 3 or any(type(n) is not int or n < 1 for n in size):
            raise ValueError('Invalid canvas dimensions')
        bounds = {'mode': mode, 'size': list(size)}
    else:
        bounds = project_bounds(kind, mode, size)
    if len(origin) != len(size) or any(type(n) is not int for n in origin):
        raise ValueError('Invalid canvas origin')
    return {**bounds, 'origin': list(origin)}


def contains(bounds, point):
    return all(low <= coordinate < low + length
               for low, length, coordinate in zip(bounds['origin'], bounds['size'], point))


def enclosing_canvas(bounds, points):
    low = list(bounds['origin'])
    high = [start + length for start, length in zip(low, bounds['size'])]
    for point in points:
        for axis, coordinate in enumerate(point):
            low[axis] = min(low[axis], coordinate)
            high[axis] = max(high[axis], coordinate + 1)
    return {**bounds, 'origin': low, 'size': [end - start for start, end in zip(low, high)]}
