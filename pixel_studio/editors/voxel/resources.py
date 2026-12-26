"""MVP voxel workspace using Tk canvas and cached perspective projection."""
import math
from copy import deepcopy
import json
import sys
from PIL import Image, ImageDraw, ImageOps, ImageTk
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, colorchooser, simpledialog
from pathlib import Path
from pixel_studio.voxel import VoxelMap, parse_voxels, surface_faces, export_obj
from pixel_studio.voxel_edit import (pick_voxel, apply_model_tool, normalize_model, normalize_with_shift,
                         model_data, make_template, stamp_template, template_placement,
                         placement_valid, select_voxels, paste_voxels)
from pixel_studio.view_gizmo import ViewGizmo
from pixel_studio.parser import save_json
from pixel_studio.sketch import SKETCH_KEY
from pixel_studio.history import record, step
from pixel_studio.shortcuts import event_key, accepts_editor_shortcuts
from pixel_studio.project_format import project_type, versioned
from pixel_studio.theme import BORDER, PANEL, VIEW_BG, ACCENT, ACCENT_HOVER, TEXT
from pixel_studio.palette import Tooltip, parse_hex_color, color_hex
from types import SimpleNamespace

TOOL_KEYS={'select':'V','pencil':'B','erase':'E','paint':'F','eyedropper':'I','pan':'H','orbit':'R','template':'T'}
from pixel_studio.tool_panel import ToolIconButton, FloatingToolPanel

EXAMPLE = '{"mode":"voxel","size":[1,1,1],"palette":{"1":"#93bb26"},"layers":[{"z":0,"pixels":["1"]}]}'

class ResourceMixin:
    def choose_edit_color(self):
        _,color=colorchooser.askcolor(color=self.edit_color,parent=self)
        if color:
            self.set_color(color)
            if color not in self.library['colors']:
                self.library['colors'].append(color)
                self.save_library()
            self.refresh_palette()

    def load_library(self):
        return self.parent.resource_library.for_mode('3D')

    def save_library(self):
        try:
            self.parent.resource_library.save()
        except OSError as exc:
            messagebox.showerror('Библиотека',str(exc),parent=self)

    def set_color(self,color):
        self.edit_color=color

    def palette_select(self,color):
        if color[3]!=255:
            return
        self.set_color(color_hex(color).lower())
        self.refresh_palette()

    def palette_delete(self,color):
        value=color_hex(color).lower()
        if value in self.voxels.values():
            messagebox.showinfo('Палитра','Цвет используется в модели',parent=self)
            return
        self.library['colors']=[c for c in self.library['colors'] if c.lower()!=value]
        self.save_library()
        self.refresh_palette()

    def choose_palette_color(self):
        _, color = colorchooser.askcolor(color=self.edit_color, parent=self)
        if color:
            self.palette_edit(parse_hex_color(self.edit_color), parse_hex_color(color))

    def palette_edit(self, source, target):
        if target[3] != 255:
            self.refresh_palette()
            return
        old, new = color_hex(source).lower(), color_hex(target).lower()
        if old == new:
            self.set_color(new)
            self.refresh_palette()
            return

        # The color belongs to the project palette, not just the drawing brush.
        # Replace geometry copy-on-write so scene undo restores the old colors.
        self.store_scene_object()
        affected = [obj for obj in self.scene_objects if old in obj['voxels'].values()]
        if affected:
            self.record_scene_history()
            for obj in affected:
                voxels = select_voxels(obj['voxels'], obj['voxels'])
                for cell, color in voxels.items():
                    if color == old:
                        voxels[cell] = new
                obj['voxels'] = voxels
            if self.active_object is not None:
                self.voxels = self.scene_objects[self.active_object]['voxels']
            self.dirty = True
            self.parent.voxel_title(self)

        colors = list(dict.fromkeys(new if c.lower() == old else c.lower()
                                    for c in self.library['colors']))
        if colors != self.library['colors']:
            self.library['colors'] = colors
            self.save_library()
        self.set_color(new)
        if affected:
            self.invalidate_model()
        else:
            self.refresh_palette()

    def refresh_palette(self):
        colors=list(dict.fromkeys(self.library['colors']+sorted(set(self.voxels.values()))+[self.edit_color]))
        rgba=[parse_hex_color(c) for c in colors]
        document=SimpleNamespace(palette={i:c for i,c in enumerate(rgba) if c and c[3]==255})
        if self.parent.active_voxel is self:
            self.parent.palette_panel.update_colors(document,parse_hex_color(self.edit_color))

    def configure_grid(self):
        step=simpledialog.askinteger('Сетка','Шаг сетки (вокселей)',initialvalue=self.grid_step.get(),minvalue=1,maxvalue=128,parent=self)
        if step is None:
            return
        plane=simpledialog.askstring('Сетка','Плоскость: XY, XZ или YZ',initialvalue=self.grid_plane.get(),parent=self)
        if plane is None or plane.upper() not in ('XY','XZ','YZ'):
            return
        _,color=colorchooser.askcolor(color=self.grid_color,parent=self)
        self.grid_step.set(step)
        self.grid_plane.set(plane.upper())
        if color:
            self.grid_color=color
            self.grid_swatch.configure(background=color)
        self.grid_enabled.set(True)
        self.schedule_draw()

    def create_template(self):
        dialog=tk.Toplevel(self)
        dialog.title('Сохранить шаблон')
        dialog.transient(self.winfo_toplevel())
        dialog.resizable(False,False)
        form=ttk.Frame(dialog,padding=20)
        form.pack(fill='both',expand=True)
        ttk.Label(form,text='Сохранение шаблона',style='Section.TLabel').pack(anchor='w',pady=(0,12))
        ttk.Label(form,text=f'Выбрано вокселей: {len(self.selection)}').pack(anchor='w')
        group=tk.StringVar(master=dialog)
        name=tk.StringVar(master=dialog)
        ttk.Label(form,text='Группа — новая или существующая').pack(anchor='w',pady=(12,3))
        groups=ttk.Combobox(form,textvariable=group,values=sorted(self.library['templates']),width=34)
        groups.pack(fill='x')
        ttk.Label(form,text='Название — новое или существующее').pack(anchor='w',pady=(12,3))
        names=ttk.Combobox(form,textvariable=name,width=34)
        names.pack(fill='x')
        def update_names(*args):
            names.configure(values=sorted(self.library['templates'].get(group.get().strip(),{})))
        group.trace_add('write',update_names)
        def save():
            g,n=group.get().strip(),name.get().strip()
            if not g or not n:
                messagebox.showwarning('Шаблон','Укажите группу и название',parent=dialog)
                return
            items=self.library['templates'].setdefault(g,{})
            if n in items and not messagebox.askyesno('Шаблон','Заменить существующий шаблон?',parent=dialog):
                return
            items[n]=make_template(self.voxels,self.selection)
            self.save_library()
            self.status.set('Шаблон сохранён: '+g+' / '+n)
            dialog.destroy()
        footer=ttk.Frame(form)
        footer.pack(fill='x',pady=(18,0))
        ttk.Button(footer,text='Отмена',command=dialog.destroy).pack(side='right')
        ttk.Button(footer,text='Сохранить',style='Accent.TButton',command=save).pack(side='right',padx=6)
        dialog.grab_set()
        groups.focus_set()

    def show_templates(self, anchor=None):
        menu=tk.Menu(self,tearoff=False)
        for group,templates in sorted(self.library['templates'].items()):
            submenu=tk.Menu(menu,tearoff=False)
            for name,template in sorted(templates.items()):
                submenu.add_command(label=name,command=lambda t=template,n=name:self.choose_template(t,n))
            menu.add_cascade(label=group,menu=submenu)
        if not self.library['templates']:
            menu.add_command(label='Нет шаблонов',state='disabled')
        if anchor is None:
            menu.tk_popup(self.template_button.winfo_rootx()+self.template_button.winfo_width(),
                          self.template_button.winfo_rooty())
        else:
            menu.tk_popup(anchor.winfo_rootx(), anchor.winfo_rooty()+anchor.winfo_height())

    def choose_template(self,template,name):
        try:
            self.template_voxels=parse_voxels(json.dumps(template))
        except ValueError as exc:
            messagebox.showerror('Шаблон',str(exc),parent=self)
            return
        self.active_template=template
        self._ghost_cache=None
        self.select_edit_tool('template')
        self.template_label.configure(text=name)
        self.template_label.pack()

