"""Edit one logical voxel without changing the JSON schema."""
import json

from .model import VoxelMap, cell_bounds

def edit_cell(doc, x, y, z, tool, color):
    w,d,h=doc['size']
    if not (0<=x<w and 0<=y<d and 0<=z<h):
        return False
    palette=doc['palette']
    heights=doc.setdefault('heights',{})
    slabs=doc.get('slabs', {})
    layer=next((l for l in doc['layers'] if l['z']==z),None)
    rows=layer.get('pixels',layer.get('data')) if layer else None
    old=rows[y][x] if rows else None
    old_color=palette.get(old)
    if tool=='paint' and old_color is None:
        return False
    if tool=='erase' and old_color is None:
        return False
    target=None if tool=='erase' else color.lower()
    height=heights.get(old,1) if tool=='paint' else 1 if tool=='erase' else float(tool)
    slab = slabs.get(old) if tool == 'paint' else None
    def symbol(c, ht, shape=None):
        for k,v in palette.items():
            if (v.lower() if isinstance(v,str) else v)==c and heights.get(k,1)==ht and slabs.get(k) == shape:
                return k
        # Single-character symbols, including Unicode when ASCII is exhausted.
        for k in '0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ'+''.join(chr(i) for i in range(0x100,0xd800)):
            if k not in palette:
                palette[k]=c
                if ht!=1:
                    heights[k]=ht
                if shape is not None:
                    doc.setdefault('slabs', {})[k] = shape
                    slabs[k] = shape
                return k
        raise ValueError('Palette is full')
    key=symbol(target,height,slab)
    if old==key:
        return False
    if layer is None:
        empty=symbol(None,1)
        rows=[empty*w for _ in range(d)]
        layer={'z':z,'pixels':rows}
        doc['layers'].append(layer)
        doc['layers'].sort(key=lambda l:l['z'])
    rows[y]=rows[y][:x]+key+rows[y][x+1:]
    return True


def pick_voxel(voxels, origin, direction, size):
    """Traverse logical grid along a ray, then intersect actual partial block AABBs."""
    import math
    def intersect(lo,hi):
        near,far=-math.inf,math.inf
        normal=(0,0,0)
        for i in range(3):
            o,v=origin[i],direction[i]
            if abs(v)<1e-12:
                if o<lo[i] or o>hi[i]:
                    return None
                continue
            a,b=(lo[i]-o)/v,(hi[i]-o)/v
            sign=-1 if v>0 else 1
            if a>b:
                a,b=b,a
            if a>near:
                near=a
                normal=tuple(sign if j==i else 0 for j in range(3))
            far=min(far,b)
            if near>far:
                return None
        return (near,far,normal) if far>=max(near,0) else None
    bounds=intersect((0,0,0),size)
    if bounds is None:
        return None
    t=max(0,bounds[0])+1e-8
    end=bounds[1]
    for _ in range(sum(size)+3):
        if t>end+1e-8:
            break
        p=tuple(math.floor(origin[i]+direction[i]*t) for i in range(3))
        if any(not 0<=p[i]<size[i] for i in range(3)):
            break
        next_t=min(((p[i]+(direction[i]>0)-origin[i])/direction[i]
                    for i in range(3) if abs(direction[i])>1e-12),default=math.inf)
        if p in voxels:
            box=intersect(*cell_bounds(voxels, p))
            if box and box[0]>=-1e-8 and box[0]<=next_t+1e-8:
                return p,box[2]
        t=next_t+1e-8
    return None


def normalize_model(voxels):
    """Return tight, zero-based bounds and a translated voxel map."""
    from pixel_studio.editors.voxel.model import VoxelMap
    result=VoxelMap()
    if not voxels:
        return (1,1,1),result
    lo=tuple(min(p[i] for p in voxels) for i in range(3))
    hi=tuple(max(p[i] for p in voxels) for i in range(3))
    size=tuple(hi[i]-lo[i]+1 for i in range(3))
    if max(size)>128 or size[0]*size[1]*size[2]>262144:
        raise ValueError('Model exceeds JSON safety limits (128 per axis, 262144 cells)')
    for p,c in voxels.items():
        q=tuple(p[i]-lo[i] for i in range(3))
        result.copy_cell(voxels, p, q)
    return size,result

def brush_dimensions(size, normal):
    """XYZ dimensions; legacy scalar callers use a single square face stamp."""
    axis = next(i for i, n in enumerate(normal) if n)
    dims = tuple(1 if i == axis else size for i in range(3)) if type(size) is int else tuple(size)
    if len(dims) != 3 or any(type(n) is not int or not 1 <= n <= 50 for n in dims):
        raise ValueError('Размер кисти по каждой оси: от 1 до 50')
    return dims


def brush_columns(cell, normal, size, shape='box'):
    """Yield the face column and occupied depth indices of a box/ellipsoid."""
    axis = next(i for i, n in enumerate(normal) if n)
    dims = brush_dimensions(size, normal)
    u, v = (i for i in range(3) if i != axis)
    for i in range(dims[u]):
        for j in range(dims[v]):
            point = list(cell)
            point[u] += i - dims[u] // 2
            point[v] += j - dims[v] // 2
            if shape == 'sphere':
                radial = ((2 * i + 1 - dims[u]) / dims[u]) ** 2 + ((2 * j + 1 - dims[v]) / dims[v]) ** 2
                depths = tuple(k for k in range(dims[axis])
                               if radial + ((2 * k + 1 - dims[axis]) / dims[axis]) ** 2 <= 1 + 1e-12)
            else:
                depths = range(dims[axis])
            if depths:
                yield tuple(point), depths


def brush_cells(cell, normal, size, shape='box'):
    """Source face positions for stroke deduplication."""
    for point, _ in brush_columns(cell, normal, size, shape):
        yield point


def brush_bounds(cell, normal, size, pencil, anchor_partial=False):
    """Logical bounds of the brush preview (before normalization)."""
    dims = brush_dimensions(size, normal)
    axis = next(i for i, n in enumerate(normal) if n)
    low = [cell[i] - dims[i] // 2 for i in range(3)]
    high = [low[i] + dims[i] for i in range(3)]
    start = cell[axis] + normal[axis] if pencil and not anchor_partial else cell[axis]
    end = start + (dims[axis] - 1) * normal[axis] * (1 if pencil else -1)
    low[axis], high[axis] = min(start, end), max(start, end) + 1
    return tuple(low), tuple(high)


def _stack_height(voxels, cell, axis, positive):
    if cell not in voxels:
        return 0
    if axis == 2:
        return voxels.heights.get(cell, 4)
    slab = voxels.slabs.get(cell)
    if slab and slab[0] == axis and slab[2] == positive:
        return slab[1]
    return 4


def apply_brush(voxels, cell, normal, tool, color, size=1, axis=2, skip=(), shape='box'):
    """Stamp a logical box/ellipsoid in one copy-on-write transaction.

    Pencil builds outward, paint and erase work inward from the hit face.
    A one-layer stamp retains the original partial-voxel stacking behavior.
    """
    dims = brush_dimensions(size, normal)
    face_axis = next(i for i, n in enumerate(normal) if n)
    if shape not in ('box', 'sphere'):
        raise ValueError('Неизвестная форма кисти')
    if cell not in voxels:
        return None, set()
    result = select_voxels(voxels, voxels)
    touched = set()
    changed = False
    pencil = tool not in ('erase', 'paint')
    quarters = int(float(tool) * 4) if pencil else 4
    positive = axis != 2 and normal[axis] < 0
    stack = pencil and (normal == (0, 0, 1) and axis == 2 or
                        axis in (0, 1) and normal[axis] != 0)
    anchor_partial = stack and _stack_height(voxels, cell, axis, positive) < 4
    for source, depths in brush_columns(cell, normal, dims, shape):
        if not pencil:
            for depth in depths:
                target = tuple(p - n * depth for p, n in zip(source, normal))
                if target in skip or target not in result:
                    continue
                touched.add(target)
                if tool == 'erase':
                    result.remove_cell(target)
                    changed = True
                elif result[target] != color.lower():
                    result[target] = color.lower()
                    changed = True
            continue

        if source in skip:
            continue
        touched.add(source)
        adjacent = tuple(p + n for p, n in zip(source, normal))
        target = source if stack and (
            source in voxels and _stack_height(voxels, source, axis, positive) < 4
            or source not in voxels and anchor_partial) else adjacent
        if dims[face_axis] == 1 and stack:
            remaining = quarters
            while remaining:
                if target in skip:
                    break
                old = _stack_height(result, target, axis, positive)
                if old == 4:
                    break
                take = min(4 - old, remaining)
                if target not in result:
                    result[target] = color.lower()
                result.set_shape(target, axis, old + take, positive)
                touched.add(target)
                changed = True
                remaining -= take
                target = tuple(p + n for p, n in zip(target, normal))
        else:
            # Each logical layer of a volumetric brush gets the selected slab
            # geometry. Existing voxels are never overwritten by the pencil.
            for depth in depths:
                dest = tuple(p + n * depth for p, n in zip(target, normal))
                if dest in skip:
                    continue
                if dest in result:
                    if stack and depth == 0:
                        old = _stack_height(result, dest, axis, positive)
                        if old < 4:
                            result.set_shape(dest, axis, min(4, old + quarters), positive)
                            touched.add(dest)
                            changed = True
                    continue
                result[dest] = color.lower()
                result.set_shape(dest, axis, quarters, positive)
                touched.add(dest)
                changed = True
    if not changed or not result:
        return None, touched
    return normalize_with_shift(result), touched


def apply_model_tool(voxels, cell, normal, tool, color, with_shift=False):
    """Compatibility entry point for a single horizontal voxel."""
    result, _ = apply_brush(voxels, cell, normal, tool, color)
    if result is None:
        return None
    return result if with_shift else result[:2]


def model_data(size, voxels):
    """Serialize palette symbols by color, horizontal height and vertical slab."""
    from itertools import chain
    symbols=iter(chain('123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ',
                       (chr(i) for i in range(0x100,0xd800))))
    palette={'0':None}
    heights={}
    slabs={}
    keys={}
    w,d,h=size
    layers={}
    for (x,y,z),color in sorted(voxels.items()):
        q=voxels.heights.get((x,y,z),4)
        slab = voxels.slabs.get((x, y, z))
        pair=(color,q,slab)
        if pair not in keys:
            key=next(symbols,None)
            if key is None:
                raise ValueError('Palette is full')
            keys[pair]=key
            palette[key]=color
            if q!=4:
                heights[key]=q/4
            if slab:
                axis, quarters, positive = slab
                slabs[key] = {'axis': 'xyz'[axis], 'thickness': quarters / 4,
                              'side': 'max' if positive else 'min'}
        if z not in layers:
            layers[z]=[['0']*w for _ in range(d)]
        layers[z][y][x]=keys[pair]
    return {'mode':'voxel','size':list(size),'palette':palette,'heights':heights,'slabs':slabs,
            'layers':[{'z':z,'pixels':[''.join(row) for row in rows]}
                      for z,rows in sorted(layers.items())]}


def model_json(size, voxels):
    return json.dumps(model_data(size, voxels), ensure_ascii=False, indent=2)


def normalize_with_shift(voxels):
    lo=tuple(min((p[i] for p in voxels), default=0) for i in range(3))
    size,result=normalize_model(voxels)
    return size,result,lo

def select_voxels(voxels, cells):
    from pixel_studio.editors.voxel.model import VoxelMap
    selection=VoxelMap()
    for p in cells:
        if p in voxels:
            selection.copy_cell(voxels, p, p)
    return selection

def make_template(voxels, cells):
    selection=select_voxels(voxels,cells)
    if not selection:
        raise ValueError('Empty selection')
    size,selection=normalize_model(selection)
    return json.loads(model_json(size,selection))

def template_placement(cell, normal, size, stamp):
    from pixel_studio.editors.voxel.model import VoxelMap
    axis=next(i for i,v in enumerate(normal) if v)
    anchor=list(cell)
    anchor[axis]+=1 if normal[axis]>0 else -size[axis]
    for i in range(3):
        if i!=axis:
            anchor[i]-=(size[i]-1)//2
    translated=VoxelMap()
    for p,color in stamp.items():
        q=tuple(p[i]+anchor[i] for i in range(3))
        translated.copy_cell(stamp, p, q)
    return translated

def placement_valid(voxels, translated):
    if not translated or any(p in voxels for p in translated):
        return False
    from itertools import chain
    bounds = list(chain(voxels, translated))
    size=tuple(max(p[i] for p in bounds)-min(p[i] for p in bounds)+1 for i in range(3))
    return max(size)<=128 and size[0]*size[1]*size[2]<=262144

def stamp_template(voxels, cell, normal, template):
    from pixel_studio.editors.voxel.model import parse_voxels
    size,stamp=parse_voxels(json.dumps(template))
    translated=template_placement(cell,normal,size,stamp)
    if not placement_valid(voxels,translated):
        raise ValueError('Template overlaps existing voxels')
    return merge_voxels(voxels, translated)

def merge_voxels(voxels, translated):
    result=select_voxels(voxels,voxels)
    for p in translated:
        result.copy_cell(translated, p, p)
    return normalize_with_shift(result)

def paste_voxels(voxels, cell, normal, size, stamp):
    axis = next(i for i, value in enumerate(normal) if value)
    # Keep stepping along the face normal until the copied shape fits.
    for offset in range(0, 128, size[axis]):
        anchor = tuple(cell[i] + offset * normal[i] for i in range(3))
        translated = template_placement(anchor, normal, size, stamp)
        if not any(point in voxels for point in translated):
            return merge_voxels(voxels, translated)
    raise ValueError('Нет места для вставки')
