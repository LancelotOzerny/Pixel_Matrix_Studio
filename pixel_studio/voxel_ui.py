"""MVP voxel workspace using Tk canvas and orthographic projection."""
import math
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
        self.layer = tk.StringVar(value='Все')
        self.status = tk.StringVar()
        bar = ttk.Frame(self)
        bar.pack(fill='x', padx=8, pady=8)
        for label, action in [('2D',self.close),('Открыть JSON',self.open_json),('Построить',self.build),('Сохранить JSON',self.save),('Экспорт OBJ',self.export)]:
            ttk.Button(bar,text=label,command=action).pack(side='left',padx=3)
        ttk.Label(bar,text='Слой Z:').pack(side='left',padx=(12,3))
        self.layers = ttk.Combobox(bar,textvariable=self.layer,state='readonly',width=7)
        self.layers.pack(side='left')
        self.layers.bind('<<ComboboxSelected>>',lambda e:self.draw())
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
        self.canvas.bind('<Configure>',lambda e:self.draw())
        self.canvas.bind('<ButtonPress-1>',self.start_drag)
        self.canvas.bind('<B1-Motion>',self.drag)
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
        self.layers.configure(values=['Все']+[str(i) for i in range(self.size[2])])
        if self.layer.get() not in self.layers['values']:
            self.layer.set('Все')
        self.draw()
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

    def drag(self,e):
        x,y=self.last
        self.angle+=(e.x-x)*0.012
        self.elevation=max(0.08,min(1.5,self.elevation+(e.y-y)*0.012))
        self.last=(e.x,e.y)
        self.draw()

    def scale(self,factor):
        self.zoom=max(0.15,min(8,self.zoom*factor))
        self.draw()

    def draw(self):
        self.canvas.delete('all')
        w,d,h=self.size
        vox=self.voxels if self.layer.get()=='Все' else {p:c for p,c in self.voxels.items() if p[2]==int(self.layer.get())}
        cw,ch=self.canvas.winfo_width(),self.canvas.winfo_height()
        scale=max(1,min(cw,ch)*0.75/(w+d+h))*self.zoom
        a,b=math.cos(self.angle),math.sin(self.angle)
        s,t=math.sin(self.elevation),math.cos(self.elevation)
        view=(b*t,a*t,s)
        def project(p):
            x,y,z=p[0]-w/2,p[1]-d/2,p[2]-h/2
            return (cw/2+scale*(a*x-b*y),ch/2+scale*(s*(b*x+a*y)-t*z))
        faces=[]
        count=0
        for n,pts,color in surface_faces(vox):
            count+=1
            if sum(v*k for v,k in zip(n,view))<=0:
                continue
            depth=sum(sum(v*k for v,k in zip(p,view)) for p in pts)/4
            shade=0.98 if n[2] else 0.78 if n[0] else 0.60
            fill='#'+''.join(f'{int(int(color[i:i+2],16)*shade):02x}' for i in (1,3,5))
            faces.append((depth,pts,fill))
        for _,pts,fill in sorted(faces,key=lambda f:f[0]):
            self.canvas.create_polygon([v for p in pts for v in project(p)],fill=fill,outline='')
        self.status.set(f'{w} × {d} × {h} | Вокселей: {len(vox)} | Граней: {count} | Мышь: вращение, колесо: масштаб')
