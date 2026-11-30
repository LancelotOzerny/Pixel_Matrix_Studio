"""MVP voxel workspace using Tk canvas and cached perspective projection."""
import math
from PIL import Image, ImageDraw, ImageTk
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from .voxel import parse_voxels, surface_faces, export_obj

EXAMPLE = "{\n  \"mode\": \"voxel\",\n  \"size\": [\n    12,\n    8,\n    4\n  ],\n  \"palette\": {\n    \"0\": null,\n    \"1\": \"#80502d\",\n    \"2\": \"#a66a38\",\n    \"3\": \"#78ad28\",\n    \"4\": \"#a5cf39\",\n    \"5\": \"#e6b66e\",\n    \"6\": \"#888994\"\n  },\n  \"layers\": [\n    {\n      \"z\": 0,\n      \"pixels\": [\n        \"011211261210\",\n        \"012112612110\",\n        \"021126121120\",\n        \"011261211210\",\n        \"012612112160\",\n        \"026121121620\",\n        \"061211216210\",\n        \"012112162110\"\n      ]\n    },\n    {\n      \"z\": 1,\n      \"pixels\": [\n        \"112112612112\",\n        \"121126121121\",\n        \"211261211216\",\n        \"112612112162\",\n        \"126121121621\",\n        \"261211216211\",\n        \"612112162112\",\n        \"121121621121\"\n      ]\n    },\n    {\n      \"z\": 2,\n      \"pixels\": [\n        \"121126121121\",\n        \"211261211216\",\n        \"112612112162\",\n        \"126121121621\",\n        \"261211216211\",\n        \"612112162112\",\n        \"121121621121\",\n        \"211216211211\"\n      ]\n    },\n    {\n      \"z\": 3,\n      \"pixels\": [\n        \"433433433433\",\n        \"334334334334\",\n        \"343343343343\",\n        \"555555555555\",\n        \"555555555555\",\n        \"343343343343\",\n        \"433433433433\",\n        \"334334334334\"\n      ]\n    }\n  ]\n}"

class VoxelWindow(tk.Toplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.title('Pixel Matrix Studio — 3D')
        self.geometry('1100x720')
        self.minsize(650,400)
        self.parent = parent
        self.path = None
        self.size = (1,1,1)
        self.voxels = {}
        self.angle = 0.65
        self.elevation = 0.55
        self.zoom = 1.0
        self._faces = None
        self._face_layer = None
        self._pending_draw = None
        self._image = None
        self._dragging = False
        self.layer = tk.StringVar(value='Все')
        self.status = tk.StringVar()
        bar = ttk.Frame(self)
        bar.pack(fill='x', padx=8, pady=8)
        for label, action in [('2D',self.close),('Открыть JSON',self.open_json),('Построить',self.build),('Сохранить JSON',self.save),('Экспорт OBJ',self.export)]:
            ttk.Button(bar,text=label,command=action).pack(side='left',padx=3)
        ttk.Label(bar,text='Слой Z:').pack(side='left',padx=(12,3))
        self.layers = ttk.Combobox(bar,textvariable=self.layer,state='readonly',width=7)
        self.layers.pack(side='left')
        self.layers.bind('<<ComboboxSelected>>',lambda e:self.schedule_draw())
        panes = ttk.Panedwindow(self,orient='horizontal')
        panes.pack(fill='both',expand=True,padx=8)
        left = ttk.Frame(panes)
        panes.add(left,weight=1)
        self.source = tk.Text(left,wrap='none',undo=True,width=35,bg='#20242c',fg='#eee',insertbackground='white')
        sy=ttk.Scrollbar(left,orient='vertical',command=self.source.yview)
        sx=ttk.Scrollbar(left,orient='horizontal',command=self.source.xview)
        self.source.configure(yscrollcommand=sy.set,xscrollcommand=sx.set)
        sy.pack(side='right',fill='y')
        sx.pack(side='bottom',fill='x')
        self.source.pack(fill='both',expand=True)
        self.canvas = tk.Canvas(panes,bg='#181c25',highlightthickness=0)
        panes.add(self.canvas,weight=3)
        ttk.Label(self,textvariable=self.status).pack(fill='x',padx=8,pady=4)
        self.canvas.bind('<Configure>',lambda e:self.schedule_draw())
        self.canvas.bind('<ButtonPress-1>',self.start_drag)
        self.canvas.bind('<B1-Motion>',self.drag)
        self.canvas.bind('<ButtonRelease-1>',self.end_drag)
        self.canvas.bind('<MouseWheel>',lambda e:self.scale(1.12 if e.delta>0 else 1/1.12))
        self.canvas.bind('<Button-4>',lambda e:self.scale(1.12))
        self.canvas.bind('<Button-5>',lambda e:self.scale(1/1.12))
        self.source.insert('1.0',EXAMPLE)
        self.saved_text = self.source.get('1.0','end-1c')
        self.protocol('WM_DELETE_WINDOW',self.close)
        for key,action in [('<Control-o>',self.open_json),('<Control-n>',self.new),('<Control-w>',self.close),('<Control-s>',self.save),('<Control-Shift-S>',self.save)]:
            self.bind(key,lambda e,a=action:(a(),'break')[1])
        self.build()
        parent.withdraw()

    def confirm(self):
        if self.source.get('1.0','end-1c') == self.saved_text:
            return True
        ans=messagebox.askyesnocancel('3D','Сохранить изменения JSON?',parent=self)
        return False if ans is None else self.save() if ans else True

    def close(self):
        if self.confirm():
            if self._pending_draw is not None:
                self.after_cancel(self._pending_draw)
                self._pending_draw = None
            self.parent.deiconify()
            self.destroy()

    def new(self):
        if self.confirm():
            self.path=None
            self.set_text(EXAMPLE)

    def set_text(self,raw):
        self.source.delete('1.0','end')
        self.source.insert('1.0',raw)
        self.source.edit_reset()
        self.saved_text=raw
        self.build()

    def open_json(self):
        if not self.confirm():
            return
        path=filedialog.askopenfilename(parent=self,filetypes=[('JSON','*.json')])
        if path:
            try:
                raw=Path(path).read_text(encoding='utf-8-sig')
                parse_voxels(raw)
                self.path=Path(path)
                self.set_text(raw)
            except (OSError,ValueError) as e:
                messagebox.showerror('JSON',str(e),parent=self)

    def build(self):
        try:
            self.size,self.voxels=parse_voxels(self.source.get('1.0','end-1c'))
        except ValueError as e:
            messagebox.showerror('JSON',str(e),parent=self)
            return False
        self._faces = None
        self.layers.configure(values=['Все']+[str(i) for i in range(self.size[2])])
        if self.layer.get() not in self.layers['values']:
            self.layer.set('Все')
        self.schedule_draw()
        return True

    def save(self):
        if not self.build():
            return False
        path=filedialog.asksaveasfilename(parent=self,defaultextension='.json',initialfile=self.path.name if self.path else 'voxel.json',filetypes=[('JSON','*.json')])
        if not path:
            return False
        raw=self.source.get('1.0','end-1c')
        try:
            Path(path).write_text(raw,encoding='utf-8')
        except OSError as e:
            messagebox.showerror('JSON',str(e),parent=self)
            return False
        self.path=Path(path)
        self.saved_text=raw
        return True

    def export(self):
        if not self.build():
            return
        path=filedialog.asksaveasfilename(parent=self,defaultextension='.obj',filetypes=[('OBJ','*.obj')])
        if path:
            try:
                export_obj(path,self.voxels)
            except OSError as e:
                messagebox.showerror('OBJ',str(e),parent=self)

    def start_drag(self,e):
        self.last=(e.x,e.y)
        self._dragging = True

    def drag(self,e):
        x,y=self.last
        self.angle+=(e.x-x)*0.012
        self.elevation=max(0.08,min(1.5,self.elevation+(e.y-y)*0.012))
        self.last=(e.x,e.y)
        self.schedule_draw()

    def end_drag(self,e):
        self._dragging = False
        self.schedule_draw()

    def scale(self,factor):
        self.zoom=max(0.15,min(8,self.zoom*factor))
        self.schedule_draw()

    def schedule_draw(self):
        # Coalesce bursts of mouse and resize events; render latest camera only.
        if self._pending_draw is None:
            self._pending_draw = self.after(16,self.draw)

    def mesh(self):
        layer=self.layer.get()
        if self._faces is not None and self._face_layer==layer:
            return self._faces
        w,d,h=self.size
        vox=self.voxels if layer=='Все' else self.voxels.layer(int(layer))
        # Merge adjacent coplanar faces of the same color into rectangles.
        planes={}
        for normal,pts,color in surface_faces(vox):
            axis=next(i for i,v in enumerate(normal) if v)
            u,v=[i for i in range(3) if i!=axis]
            plane=pts[0][axis]
            key=(axis,normal[axis],plane,color)
            # Integer quarter-grid for vertical spans; horizontal axes stay unit-sized.
            su,sv=4 if u==2 else 1,4 if v==2 else 1
            lo_u,hi_u=int(min(p[u] for p in pts)*su),int(max(p[u] for p in pts)*su)
            lo_v,hi_v=int(min(p[v] for p in pts)*sv),int(max(p[v] for p in pts)*sv)
            planes.setdefault(key,set()).update((i,j) for i in range(lo_u,hi_u) for j in range(lo_v,hi_v))
        faces=[]
        for (axis,sign,plane,color), cells in planes.items():
            u,v=[i for i in range(3) if i!=axis]
            su,sv=4 if u==2 else 1,4 if v==2 else 1
            shade=0.98 if axis==2 else 0.78 if axis==0 else 0.60
            fill=tuple(int(int(color[i:i+2],16)*shade) for i in (1,3,5))
            while cells:
                a,b=min(cells,key=lambda p:(p[1],p[0]))
                width=1
                while (a+width,b) in cells:
                    width+=1
                height=1
                while all((a+i,b+height) in cells for i in range(width)):
                    height+=1
                for j in range(height):
                    for i in range(width):
                        cells.remove((a+i,b+j))
                corners=[]
                for x,y in ((a,b),(a+width,b),(a+width,b+height),(a,b+height)):
                    p=[0,0,0]
                    p[axis],p[u],p[v]=plane,x/su,y/sv
                    corners.append((p[0]-w/2,p[1]-d/2,p[2]-h/2))
                center=tuple(sum(p[i] for p in corners)/4 for i in range(3))
                faces.append((axis,sign,tuple(corners),center,fill))
        self._faces=faces
        self._face_layer=layer
        self._voxel_count=len(vox)
        return faces

    def draw(self):
        self._pending_draw=None
        w,d,h=self.size
        cw,ch=self.canvas.winfo_width(),self.canvas.winfo_height()
        if cw<2 or ch<2:
            return
        faces=self.mesh()
        # Perspective orbit camera. Keep the camera outside the bounding sphere.
        a,b=math.cos(self.angle),math.sin(self.angle)
        s,t=math.sin(self.elevation),math.cos(self.elevation)
        vx,vy,vz=b*t,a*t,s
        radius=max(1,math.sqrt(w*w+d*d+h*h)/2)
        distance=radius*2.8
        focal=min(cw,ch)*1.05*self.zoom
        camera=(vx*distance,vy*distance,vz*distance)
        quality=0.65 if self._dragging else 1.0
        iw,ih=max(1,int(cw*quality)),max(1,int(ch*quality))
        image=Image.new('RGB',(iw,ih),'#181c25')
        painter=ImageDraw.Draw(image)
        projected={}
        def project(p):
            if p not in projected:
                x,y,z=p
                depth=x*vx+y*vy+z*vz
                k=focal/(distance-depth)
                projected[p]=((cw/2+k*(a*x-b*y))*quality,
                              (ch/2+k*(s*(b*x+a*y)-t*z))*quality)
            return projected[p]
        visible=[]
        for axis,sign,pts,center,fill in faces:
            if sign*(camera[axis]-center[axis])<=0:
                continue
            depth=center[0]*vx+center[1]*vy+center[2]*vz
            visible.append((depth,pts,fill))
        for _,pts,fill in sorted(visible,key=lambda f:f[0]):
            painter.polygon([project(p) for p in pts],fill=fill)
        if quality!=1:
            image=image.resize((cw,ch),Image.Resampling.NEAREST)
        self._image=ImageTk.PhotoImage(image,master=self.canvas)
        if not hasattr(self,'_image_item'):
            self._image_item=self.canvas.create_image(0,0,anchor='nw',image=self._image)
        else:
            self.canvas.itemconfigure(self._image_item,image=self._image)
        self.status.set(f'{w} × {d} × {h} | Вокселей: {self._voxel_count} | Граней после объединения: {len(faces)} | Мышь: вращение, колесо: масштаб')
