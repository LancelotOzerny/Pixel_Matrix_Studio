"""Edit one logical voxel without changing the JSON schema."""
import json

def edit_cell(doc, x, y, z, tool, color):
    w,d,h=doc['size']
    if not (0<=x<w and 0<=y<d and 0<=z<h):
        return False
    palette=doc['palette']
    heights=doc.setdefault('heights',{})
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
    def symbol(c, ht):
        for k,v in palette.items():
            if (v.lower() if isinstance(v,str) else v)==c and heights.get(k,1)==ht:
                return k
        # Single-character symbols, including Unicode when ASCII is exhausted.
        for k in '0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ'+''.join(chr(i) for i in range(0x100,0xd800)):
            if k not in palette:
                palette[k]=c
                if ht!=1:
                    heights[k]=ht
                return k
        raise ValueError('Palette is full')
    key=symbol(target,height)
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
    heights=getattr(voxels,'heights',{})
    for _ in range(sum(size)+3):
        if t>end+1e-8:
            break
        p=tuple(math.floor(origin[i]+direction[i]*t) for i in range(3))
        if any(not 0<=p[i]<size[i] for i in range(3)):
            break
        next_t=min(((p[i]+(direction[i]>0)-origin[i])/direction[i]
                    for i in range(3) if abs(direction[i])>1e-12),default=math.inf)
        if p in voxels:
            box=intersect(p,(p[0]+1,p[1]+1,p[2]+heights.get(p,4)/4))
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
        result[q]=c
        if p in voxels.heights:
            result.heights[q]=voxels.heights[p]
    return size,result

def apply_model_tool(voxels, cell, normal, tool, color, with_shift=False):
    """Edit a copy. Top placement fills a partial cell before carrying upward."""
    from pixel_studio.editors.voxel.model import VoxelMap
    result=VoxelMap()
    result.update(voxels)
    result.heights=dict(voxels.heights)
    if cell not in result:
        return None
    if tool=='erase':
        if len(result)==1:
            return None
        del result[cell]
        result.heights.pop(cell,None)
    elif tool=='paint':
        result[cell]=color.lower()
    else:
        remaining=int(float(tool)*4)
        if normal==(0,0,1):
            p=cell
            while remaining:
                old=result.heights.get(p,4) if p in result else 0
                if old==4:
                    p=(p[0],p[1],p[2]+1)
                    continue
                take=min(4-old,remaining)
                if p not in result:
                    result[p]=color.lower()
                height=old+take
                if height==4:
                    result.heights.pop(p,None)
                else:
                    result.heights[p]=height
                remaining-=take
                p=(p[0],p[1],p[2]+1)
        else:
            p=tuple(cell[i]+normal[i] for i in range(3))
            if p in result:
                return None
            result[p]=color.lower()
            if remaining!=4:
                result.heights[p]=remaining
    return normalize_with_shift(result) if with_shift else normalize_model(result)

def model_data(size, voxels):
    """Serialize compact bounds with palette symbols shared by color and height."""
    from itertools import chain
    symbols=iter(chain('123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ',
                       (chr(i) for i in range(0x100,0xd800))))
    palette={'0':None}
    heights={}
    keys={}
    w,d,h=size
    layers={}
    for (x,y,z),color in sorted(voxels.items()):
        q=voxels.heights.get((x,y,z),4)
        pair=(color,q)
        if pair not in keys:
            key=next(symbols,None)
            if key is None:
                raise ValueError('Palette is full')
            keys[pair]=key
            palette[key]=color
            if q!=4:
                heights[key]=q/4
        if z not in layers:
            layers[z]=[['0']*w for _ in range(d)]
        layers[z][y][x]=keys[pair]
    return {'mode':'voxel','size':list(size),'palette':palette,'heights':heights,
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
            selection[p]=voxels[p]
            if p in voxels.heights:
                selection.heights[p]=voxels.heights[p]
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
        translated[q]=color
        if p in stamp.heights:
            translated.heights[q]=stamp.heights[p]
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
    result.update(translated)
    result.heights.update(translated.heights)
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
