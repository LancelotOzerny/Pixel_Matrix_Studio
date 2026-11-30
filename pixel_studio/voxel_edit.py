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
