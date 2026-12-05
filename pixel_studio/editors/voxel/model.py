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
    """Color mapping with optional quarter-height metadata per logical cell."""
    def __init__(self):
        super().__init__()
        self.heights = {}

    def layer(self, z):
        result = VoxelMap()
        result.update((p,c) for p,c in self.items() if p[2] == z)
        result.heights = {p:h for p,h in self.heights.items() if p[2] == z}
        return result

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
    return tuple(size), voxels

def surface_faces(voxels):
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

def export_obj(path, voxels):
    path = Path(path)
    mtl = path.with_suffix('.mtl')
    colors = sorted(set(voxels.values()))
    names = {c: 'c'+c[1:] for c in colors}
    materials = []
    for c in colors:
        rgb = [int(c[i:i+2],16)/255 for i in (1,3,5)]
        materials.append('newmtl '+names[c]+'\nKd '+' '.join(f'{v:.6f}' for v in rgb)+'\n')
    lines = ['mtllib '+mtl.name]
    indices = {}
    faces = []
    for _, corners, color in surface_faces(voxels):
        face = []
        for vertex in corners:
            if vertex not in indices:
                indices[vertex] = len(indices)+1
                x,y,z = vertex
                lines.append(f'v {x} {z} {-y}')
            face.append(indices[vertex])
        faces.append((color,face))
    last = None
    for color,face in faces:
        if color != last:
            lines.append('usemtl '+names[color])
            last = color
        lines.append('f '+' '.join(map(str,face)))
    mtl.write_text('\n'.join(materials), encoding='utf-8')
    path.write_text('\n'.join(lines)+'\n', encoding='utf-8')
