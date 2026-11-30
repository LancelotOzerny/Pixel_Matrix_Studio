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
