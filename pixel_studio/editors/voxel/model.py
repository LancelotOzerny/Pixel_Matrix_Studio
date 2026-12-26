"""Voxel JSON and surface mesh, independent of Tk."""
import json
import re
from pathlib import Path

DIRECTIONS = (
    ((-1,0,0), ((0,0,0),(0,0,1),(0,1,1),(0,1,0))),
    ((1,0,0), ((1,0,0),(1,1,0),(1,1,1),(1,0,1))),
    ((0,-1,0), ((0,0,0),(1,0,0),(1,0,1),(0,0,1))),
    ((0,1,0), ((0,1,0),(0,1,1),(1,1,1),(1,1,0))),
    ((0,0,-1), ((0,0,0),(0,1,0),(1,1,0),(1,0,0))),
    ((0,0,1), ((0,0,1),(1,0,1),(1,1,1),(0,1,1))),
)

class VoxelMap(dict):
    """Colors plus optional quarter-cell geometry in the logical voxel grid."""
    def __init__(self):
        super().__init__()
        self.heights = {}
        # Anchored slabs: (axis, number of quarters, positive-side anchor).
        self.slabs = {}

    def copy_cell(self, source, cell, destination):
        height = getattr(source, 'heights', {}).get(cell)
        slab = getattr(source, 'slabs', {}).get(cell)
        self[destination] = source[cell]
        self.heights.pop(destination, None)
        self.slabs.pop(destination, None)
        if height is not None:
            self.heights[destination] = height
        if slab is not None:
            self.slabs[destination] = slab

    def set_shape(self, cell, axis, quarters, positive=False):
        self.heights.pop(cell, None)
        self.slabs.pop(cell, None)
        if quarters < 4:
            if axis == 2 and not positive:
                self.heights[cell] = quarters
            else:
                self.slabs[cell] = (axis, quarters, bool(positive))

    def remove_cell(self, cell):
        del self[cell]
        self.heights.pop(cell, None)
        self.slabs.pop(cell, None)

    def layer(self, z):
        result = VoxelMap()
        for cell in self:
            if cell[2] == z:
                result.copy_cell(self, cell, cell)
        return result


def cell_quarter_bounds(voxels, cell):
    """Absolute integer box in quarter units, including vertical slab anchors."""
    low = [p * 4 for p in cell]
    high = [p + 4 for p in low]
    slab = getattr(voxels, 'slabs', {}).get(cell)
    if slab:
        axis, quarters, positive = slab
        if positive:
            low[axis] = high[axis] - quarters
        else:
            high[axis] = low[axis] + quarters
    else:
        high[2] = low[2] + getattr(voxels, 'heights', {}).get(cell, 4)
    return tuple(low), tuple(high)


def cell_bounds(voxels, cell):
    low, high = cell_quarter_bounds(voxels, cell)
    return tuple(n / 4 for n in low), tuple(n / 4 for n in high)


def parse_voxels(raw):
    obj = raw if isinstance(raw, dict) else json.loads(raw)
    if not isinstance(obj, dict) or obj.get('mode', 'voxel') != 'voxel':
        raise ValueError('Expected voxel JSON object')
    size = obj.get('size')
    if not isinstance(size, list) or len(size) != 3 or any(type(n) is not int or not 1 <= n <= 128 for n in size):
        raise ValueError('size: [width, depth, height], 1–128')
    w,d,h = size
    if w*d*h > 262144:
        raise ValueError('Maximum volume: 262144 voxels')
    palette = obj.get('palette')
    if not isinstance(palette, dict) or any(not isinstance(k,str) or len(k)!=1 or (v is not None and (not isinstance(v,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',v))) for k,v in palette.items()):
        raise ValueError('palette: single-character keys and #RRGGBB or null')
    heights = obj.get('heights', {})
    if not isinstance(heights, dict):
        raise ValueError('heights must be an object')
    for key, height in heights.items():
        if key not in palette or palette[key] is None or type(height) not in (int, float) or height not in (0.25, 0.5, 0.75, 1):
            raise ValueError('heights: colored palette keys and 0.25, 0.5, 0.75 or 1')
    slabs = obj.get('slabs', {})
    if not isinstance(slabs, dict):
        raise ValueError('slabs must be an object')
    for key, slab in slabs.items():
        if (key not in palette or palette[key] is None or key in heights
                or not isinstance(slab, dict) or slab.get('axis') not in ('x', 'y', 'z')
                or type(slab.get('thickness')) not in (int, float)
                or slab['thickness'] not in (0.25, 0.5, 0.75)
                or slab.get('side', 'min') not in ('min', 'max')
                or (slab['axis'] == 'z' and slab.get('side') != 'max')):
            raise ValueError('slabs: colored palette keys, x/y/z, quarter thickness and min/max side')
    layers = obj.get('layers')
    if not isinstance(layers,list):
        raise ValueError('layers must be an array')
    voxels, seen = VoxelMap(), set()
    for layer in layers:
        if not isinstance(layer,dict):
            raise ValueError('Invalid layer')
        z = layer.get('z')
        rows = layer.get('pixels',layer.get('data'))
        if type(z) is not int or not 0 <= z < h or z in seen:
            raise ValueError('Invalid or duplicate layer z')
        seen.add(z)
        if not isinstance(rows,list) or len(rows)!=d or any(not isinstance(row,str) or len(row)!=w for row in rows):
            raise ValueError(f'Layer {z}: expected {d} rows of {w} characters')
        for y,row in enumerate(rows):
            for x,key in enumerate(row):
                if key not in palette:
                    raise ValueError(f'Unknown palette key: {key}')
                if palette[key] is not None:
                    voxels[x,y,z] = palette[key].lower()
                    if heights.get(key, 1) != 1:
                        voxels.heights[x,y,z] = int(heights[key]*4)
                    elif key in slabs:
                        slab = slabs[key]
                        voxels.set_shape((x, y, z), 'xyz'.index(slab['axis']),
                                         int(slab['thickness'] * 4),
                                         slab.get('side', 'min') == 'max')
    return tuple(size), voxels

def surface_faces(voxels):
    if getattr(voxels, 'slabs', {}):
        yield from _slab_surface_faces(voxels)
        return
    heights = getattr(voxels, 'heights', {})
    for (x,y,z), color in voxels.items():
        height = heights.get((x,y,z), 4)
        for (dx,dy,dz), corners in DIRECTIONS:
            neighbor = (x+dx,y+dy,z+dz)
            occupied = neighbor in voxels
            other = heights.get(neighbor, 4) if occupied else 0
            if dz == -1:
                if occupied and other == 4:
                    continue
                low = high = 0
            elif dz == 1:
                if height == 4 and occupied:
                    continue
                low = high = height
            else:
                low, high = other, height
                if low >= high:
                    continue
            yield (dx,dy,dz), tuple((x+a,y+b,z+(high if c else low)/4) for a,b,c in corners), color

def _slab_surface_faces(voxels):
    """Emit visible rectangular portions of box faces, subtracting adjacent boxes."""
    for cell, color in voxels.items():
        low, high = cell_quarter_bounds(voxels, cell)
        for normal, corners in DIRECTIONS:
            axis = next(i for i, n in enumerate(normal) if n)
            u, v = (i for i in range(3) if i != axis)
            positive = normal[axis] > 0
            plane = high[axis] if positive else low[axis]
            rectangles = [(low[u], low[v], high[u], high[v])]
            neighbor = tuple(p + n for p, n in zip(cell, normal))
            if neighbor in voxels:
                other_low, other_high = cell_quarter_bounds(voxels, neighbor)
                if plane == (other_low[axis] if positive else other_high[axis]):
                    a, b = max(low[u], other_low[u]), max(low[v], other_low[v])
                    c, d = min(high[u], other_high[u]), min(high[v], other_high[v])
                    if a < c and b < d:
                        rectangles = [
                            (low[u], low[v], a, high[v]),
                            (c, low[v], high[u], high[v]),
                            (a, low[v], c, b),
                            (a, d, c, high[v]),
                        ]
            for a, b, c, d in rectangles:
                if a >= c or b >= d:
                    continue
                points = []
                for corner in corners:
                    point = [0, 0, 0]
                    point[axis] = plane
                    point[u] = c if corner[u] else a
                    point[v] = d if corner[v] else b
                    points.append(tuple(p / 4 for p in point))
                yield normal, tuple(points), color


def srgb_to_linear(value):
    """Convert one normalized sRGB channel to scene-linear RGB."""
    if value <= 0.04045:
        return value / 12.92
    return ((value + 0.055) / 1.055) ** 2.4


def export_obj(path, voxels):
    export_obj_faces(path, surface_faces(voxels))


def export_obj_faces(path, geometry):
    path = Path(path)
    mtl = path.with_suffix('.mtl')
    lines = ['mtllib '+mtl.name]
    indices = {}
    faces = []
    colors = set()
    for _, corners, color in geometry:
        colors.add(color)
        face = []
        for vertex in corners:
            if vertex not in indices:
                indices[vertex] = len(indices)+1
                x,y,z = vertex
                lines.append(f'v {x} {z} {-y}')
            face.append(indices[vertex])
        faces.append((color,face))
    names = {c: 'c'+c[1:] for c in colors}
    materials = []
    for c in sorted(colors):
        # Palette colors are sRGB; Blender reads MTL Kd as scene-linear RGB.
        # Convert only the exported material channels, never the source colors.
        rgb = [srgb_to_linear(int(c[i:i+2], 16) / 255) for i in (1, 3, 5)]
        materials.append('newmtl '+names[c]+'\nKd '+' '.join(f'{v:.6f}' for v in rgb)+'\n')
    last = None
    for color,face in faces:
        if color != last:
            lines.append('usemtl '+names[color])
            last = color
        lines.append('f '+' '.join(map(str,face)))
    mtl.write_text('\n'.join(materials), encoding='utf-8')
    path.write_text('\n'.join(lines)+'\n', encoding='utf-8')
