"""MVP voxel workspace using Tk canvas and cached perspective projection."""
import math
from itertools import product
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

from .bounds import contains_box, world_cell_boxes
from .object_transforms import object_scale, physical_size
from .model import cell_bounds
from .editor import brush_bounds
from pixel_studio.core.localization import tr

TOOL_KEYS={'select':'V','pencil':'B','erase':'E','paint':'F','eyedropper':'I','pan':'H','orbit':'R','template':'T'}
from pixel_studio.tool_panel import ToolIconButton, FloatingToolPanel

EXAMPLE = '{"mode":"voxel","size":[1,1,1],"palette":{"1":"#93bb26"},"layers":[{"z":0,"pixels":["1"]}]}'

def clip_segment_to_near_plane(start, end, camera, view, near):
    depths = [sum((eye - coord) * axis for eye, coord, axis in zip(camera, point, view))
              for point in (start, end)]
    if max(depths) < near:
        return None
    if depths[0] < near:
        amount = (near - depths[0]) / (depths[1] - depths[0])
        start = tuple(a + (b - a) * amount for a, b in zip(start, end))
    elif depths[1] < near:
        amount = (near - depths[1]) / (depths[0] - depths[1])
        end = tuple(b + (a - b) * amount for a, b in zip(start, end))
    return start, end


class RendererMixin:
    def draw_move_axes(self, project, in_front, quality):
        self.canvas.delete('move_axes')
        tool = 'move' if self.is_edit_mode() else self.object_tool
        self._move_axes = []
        if self.is_edit_mode():
            if (self.edit_tool.get() not in ('select', 'extrude') or not self.selection
                    or not self.object_is_visible(self.active_object)):
                return
            low = tuple(min(p[i] for p in self.selection) for i in range(3))
            high = tuple(max(p[i] for p in self.selection) + 1 for i in range(3))
            center = self.local_render_point(tuple((low[i] + high[i]) / 2 for i in range(3)))
        else:
            bounds = self.scene_selection_bounds()
            if bounds is None or not any(self.object_is_visible(i) for i in self.selected_scene_indices()):
                return
            low, high = bounds
            center = tuple((low[i]+high[i])/2-self.world_offset[i]-self.physical_size[i]/2 for i in range(3))
        if not in_front((center,)):
            return
        start = tuple(v/quality for v in project(center))
        for axis, color, label in ((0, '#f05252', 'X'), (1, '#66c65b', 'Y'), (2, '#4b9dff', 'Z')):
            step = self.voxel_scale[axis] if self.is_edit_mode() else self.scene_move_step(axis) if tool == 'move' else 1
            sample = min(step, max(0.0001, self.view_distance * .1))
            point = tuple(center[i]+(sample if i == axis else 0) for i in range(3))
            if not in_front((point,)):
                continue
            end = tuple(v/quality for v in project(point))
            dx, dy = end[0]-start[0], end[1]-start[1]
            pixels = math.hypot(dx, dy)
            if pixels < 0.1:
                continue
            ux, uy = dx/pixels, dy/pixels
            tip = (start[0]+ux*76, start[1]+uy*76)
            self.canvas.create_line(*start, *tip, fill=color, width=3,
                                    arrow='last' if tool == 'move' else 'none',
                                    arrowshape=(11, 14, 5), tags='move_axes')
            if tool != 'move':
                x, y = tip
                if tool == 'scale':
                    self.canvas.create_rectangle(x-5, y-5, x+5, y+5, fill=color, outline=TEXT, tags='move_axes')
                else:
                    self.canvas.create_oval(x-6, y-6, x+6, y+6, fill=VIEW_BG, outline=color, width=3, tags='move_axes')
            self.canvas.create_text(tip[0]+ux*12, tip[1]+uy*12, text=label,
                                    fill=color, font=('Segoe UI Semibold', 10), tags='move_axes')
            self._move_axes.append((axis, start, tip, ux, uy, pixels * step / sample))
        self.canvas.tag_raise('move_axes')

    def begin_axis_drag(self, x, y):
        candidates = []
        for axis, start, tip, ux, uy, pixels in self._move_axes:
            along = (x-start[0])*ux+(y-start[1])*uy
            perpendicular = abs((x-start[0])*uy-(y-start[1])*ux)
            if 10 <= along <= 90 and perpendicular <= 9:
                candidates.append((perpendicular, axis, ux, uy, pixels))
        if not candidates:
            return None
        _, axis, ux, uy, pixels = min(candidates)
        return axis, x, y, ux, uy, pixels, 0

    def pick_scene_object(self, x, y):
        if self._render_camera is None:
            return None
        self.store_scene_object()
        camera, right, down, view, focal, cw, ch, layer, px, py, ortho = self._render_camera
        scale = focal if ortho is None else ortho
        dx, dy = (x-cw/2-px)/scale, (y-ch/2-py)/scale
        screen = tuple(dx*right[i]+dy*down[i] for i in range(3))
        origin = tuple(camera[i]+self.physical_size[i]/2+self.world_offset[i] for i in range(3))
        if ortho is not None:
            origin = tuple(origin[i]+screen[i] for i in range(3))
        direction = tuple(-view[i]+(screen[i] if ortho is None else 0) for i in range(3))
        candidates = []
        for index, obj in enumerate(self.scene_objects):
            if not self.object_is_visible(index):
                continue
            obj_scale = object_scale(obj)
            local = tuple((origin[i] - obj['offset'][i]) / obj_scale[i] for i in range(3))
            local_direction = tuple(direction[i] / obj_scale[i] for i in range(3))
            hit = pick_voxel(obj['voxels'], local, local_direction, obj['size'])
            if hit:
                cell, normal = hit
                axis = next(i for i, value in enumerate(normal) if value)
                low, high = cell_bounds(obj['voxels'], cell)
                edge = high[axis] if normal[axis] > 0 else low[axis]
                distance = (edge-local[axis])/local_direction[axis] if local_direction[axis] else float('inf')
                candidates.append((distance, index))
        return min(candidates)[1] if candidates else None

    def invalidate_model(self):
        self._faces=None
        self._render_camera=None
        self._scene_cache=None
        self._ghost_cache=None
        self._hover_key=None
        self.layers.configure(values=['Все']+[str(i) for i in range(self.size[2])])
        if self.layer.get() not in self.layers['values']:
            self.layer.set('Все')
        self.refresh_palette()
        self.schedule_draw()

    def pointer_motion(self,e):
        self.pointer=(e.x,e.y)
        if self._dragging:
            return
        hit=self.hit_at(e.x,e.y)
        if hit!=self._hover_key:
            self._hover_key=hit
            self.schedule_draw()

    def clear_pointer(self):
        self.pointer=None
        self._hover_key=None
        self.schedule_draw()

    def hit_at(self,x,y):
        if self.selected_group is not None or not self.object_is_visible(self.active_object) or self._dragging or self._render_camera is None:
            return None
        camera,right,down,view,focal,cw,ch,shown_layer,px,py,ortho_scale=self._render_camera
        if shown_layer!=self.layer.get():
            return None
        origin=tuple(camera[i]+self.physical_size[i]/2 for i in range(3))
        scale = focal if ortho_scale is None else ortho_scale
        dx=(x-cw/2-px)/scale
        dy=(y-ch/2-py)/scale
        offset=tuple(dx*right[i]+dy*down[i] for i in range(3))
        if ortho_scale is None:
            direction=tuple(-view[i]+offset[i] for i in range(3))
        else:
            origin=tuple(origin[i]+offset[i] for i in range(3))
            direction=tuple(-component for component in view)
        vox=self.voxels if shown_layer=='Все' else self.voxels.layer(int(shown_layer))
        return pick_voxel(vox, tuple(o / s for o, s in zip(origin, self.voxel_scale)),
                          tuple(d / s for d, s in zip(direction, self.voxel_scale)), self.size)

    def keyboard_hit(self):
        pointer=getattr(self,'pointer',None)
        if pointer is not None:
            return self.hit_at(*pointer)
        return None

    def draw_grid(self, painter, project, view, camera):
        axes={'XY':(0,1,2),'XZ':(0,2,1),'YZ':(1,2,0)}
        a,b,_=axes[self.grid_plane.get()]
        step=self.grid_step.get()
        # Anchor the grid to world coordinates, not to the active object's bounds.
        world_target = tuple(self.target[i] + self.world_offset[i] for i in range(3))
        radius = max(24 * step, self.view_distance / max(1.0, self.zoom) * 5)
        grid_step = step * max(1, math.ceil(radius / (150 * step)))
        low = [math.floor((world_target[i] - radius) / grid_step) * grid_step for i in range(3)]
        high = [math.ceil((world_target[i] + radius) / grid_step) * grid_step for i in range(3)]
        # Clip at the near plane before perspective projection.
        near = max(0.1, self.view_distance * 0.25)
        for axis,other in ((a,b),(b,a)):
            for k in range(low[axis], high[axis] + 1, grid_step):
                p=[0,0,0]
                q=[0,0,0]
                p[axis]=q[axis]=k
                p[other], q[other] = low[other], high[other]
                points = [tuple(v[i] - self.world_offset[i] - self.physical_size[i] / 2
                                for i in range(3)) for v in (p,q)]
                if self._axis_view is None:
                    points = clip_segment_to_near_plane(*points, camera, view, near)
                if points is not None:
                    painter.line([project(point) for point in points], fill=self.grid_color, width=1)

    def draw_canvas_bounds(self, painter, project, camera, view):
        bounds = self.canvas_bounds
        if bounds['mode'] != 'fixed':
            return
        low = tuple(origin - offset - size / 2 for origin, offset, size in
                    zip(bounds['origin'], self.world_offset, self.physical_size))
        vertices = [tuple(low[axis] + (bounds['size'][axis] if mask & (1 << axis) else 0)
                          for axis in range(3)) for mask in range(8)]
        for index, vertex in enumerate(vertices):
            for bit in (1, 2, 4):
                other = index ^ bit
                if index < other:
                    edge = vertex, vertices[other]
                    if self._axis_view is None:
                        edge = clip_segment_to_near_plane(*edge, camera, view, 0.1)
                    if edge is not None:
                        painter.line([project(point) for point in edge], fill=ACCENT, width=2)

    def draw_axes(self, height, right, down):
        self.canvas.delete('axes')
        x, y, length = 53, height - 49, 31
        for axis, (label, color) in enumerate((('X', '#ff545e'), ('Y', '#79da63'), ('Z', '#62a9ff'))):
            dx, dy = right[axis] * length, down[axis] * length
            self.canvas.create_line(x, y, x + dx, y + dy, fill=color, arrow='last',
                                    arrowshape=(6, 7, 2), width=2, tags='axes')
            self.canvas.create_text(x + dx * 1.35, y + dy * 1.35, text=label, fill=color,
                                    font=('Segoe UI Semibold', 10), tags='axes')

    def schedule_draw(self):
        # Coalesce bursts of mouse and resize events; render latest camera only.
        if self._pending_draw is None:
            self._pending_draw = self.after(16, self._draw_scheduled)

    def _draw_scheduled(self):
        self._pending_draw = None
        self.draw()

    def mesh(self):
        layer=self.layer.get()
        if self._faces is not None and self._face_layer==layer:
            return self._faces
        w,d,h=self.size
        vox=self.voxels if layer=='Все' else self.voxels.layer(int(layer))
        if not self.object_is_visible(self.active_object):
            vox = VoxelMap()
        # Merge adjacent coplanar faces of the same color into rectangles.
        planes={}
        partial_axes = {slab[0] for slab in vox.slabs.values()}
        scales = (4 if 0 in partial_axes else 1, 4 if 1 in partial_axes else 1, 4)
        for normal,pts,color in surface_faces(vox):
            axis=next(i for i,v in enumerate(normal) if v)
            u,v=[i for i in range(3) if i!=axis]
            plane=pts[0][axis]
            key=(axis,normal[axis],plane,color)
            # Use quarter coordinates only along axes that have partial geometry.
            su, sv = scales[u], scales[v]
            lo_u,hi_u=int(min(p[u] for p in pts)*su),int(max(p[u] for p in pts)*su)
            lo_v,hi_v=int(min(p[v] for p in pts)*sv),int(max(p[v] for p in pts)*sv)
            planes.setdefault(key,set()).update((i,j) for i in range(lo_u,hi_u) for j in range(lo_v,hi_v))
        faces=[]
        for (axis,sign,plane,color), cells in planes.items():
            u,v=[i for i in range(3) if i!=axis]
            su, sv = scales[u], scales[v]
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
                    corners.append(self.local_render_point(p))
                center=tuple(sum(p[i] for p in corners)/4 for i in range(3))
                faces.append((axis,sign,tuple(corners),center,fill))
        self.store_scene_object()
        for index, obj in enumerate(self.scene_objects):
            if index == self.active_object or not self.object_is_visible(index):
                continue
            offset = tuple(obj['offset'][i] - self.world_offset[i] - self.physical_size[i] / 2 for i in range(3))
            obj_scale = object_scale(obj)
            for normal, points, color in surface_faces(obj['voxels']):
                axis = next(i for i, value in enumerate(normal) if value)
                corners = tuple(tuple(p[i] * obj_scale[i] + offset[i]
                                      for i in range(3)) for p in points)
                center = tuple(sum(p[i] for p in corners) / 4 for i in range(3))
                shade = 0.98 if axis == 2 else 0.78 if axis == 0 else 0.60
                fill = tuple(int(int(color[i:i+2], 16) * shade) for i in (1, 3, 5))
                faces.append((axis, normal[axis], corners, center, fill))
        self._faces=faces
        self._face_layer=layer
        self._voxel_count=len(vox)
        return faces

    def draw_brush_preview(self, image, project, in_front, low, high, shape):
        painter = ImageDraw.Draw(image)
        if shape == 'sphere':
            center = tuple((a + b) / 2 for a, b in zip(low, high))
            radius = tuple((b - a) / 2 for a, b in zip(low, high))
            for axis in range(3):
                u, v = (i for i in range(3) if i != axis)
                points = []
                for i in range(33):
                    angle = i * math.tau / 32
                    point = list(center)
                    point[u] += radius[u] * math.cos(angle)
                    point[v] += radius[v] * math.sin(angle)
                    points.append(self.local_render_point(point))
                for start, end in zip(points, points[1:]):
                    if in_front((start, end)):
                        painter.line([project(start), project(end)], fill='#ffe16b', width=2)
        else:
            corners = [self.local_render_point(tuple(high[i] if mask & (1 << i) else low[i]
                                                     for i in range(3))) for mask in range(8)]
            for index in range(8):
                for bit in (1, 2, 4):
                    other = index ^ bit
                    if index < other and in_front((corners[index], corners[other])):
                        painter.line([project(corners[index]), project(corners[other])],
                                     fill='#ffe16b', width=2)

    def draw(self):
        if self._pending_draw is not None:
            self.after_cancel(self._pending_draw)
            self._pending_draw = None
        w,d,h=self.size
        cw,ch=self.canvas.winfo_width(),self.canvas.winfo_height()
        if cw<2 or ch<2:
            return
        faces=self.mesh()
        # Zooming out moves the orbit camera. Zooming in narrows the lens.
        a,b=math.cos(self.angle),math.sin(self.angle)
        s,t=math.sin(self.elevation),math.cos(self.elevation)
        vx,vy,vz=b*t,a*t,s
        distance = self.view_distance
        focal = min(cw, ch) * 1.18 * max(1.0, self.zoom)
        center_offset=tuple(self.target[i]-self.physical_size[i]/2 for i in range(3))
        camera=tuple(center_offset[i]+(vx,vy,vz)[i]*distance for i in range(3))
        right, down, view = (a,-b,0), (s*b,s*a,-t), (vx,vy,vz)
        ortho_scale = focal/distance if self._axis_view is not None else None
        self._render_camera=(camera,right,down,view,focal,cw,ch,self.layer.get(),self.pan_x,self.pan_y,ortho_scale)
        quality=0.65 if self._dragging else 1.0
        iw,ih=max(1,int(cw*quality)),max(1,int(ch*quality))
        scene_key=(id(faces),cw,ch,self.angle,self.elevation,self.zoom,self.target,self.camera_distance,self.pan_x,self.pan_y,quality,self.grid_enabled.get(),self.grid_step.get(),self.grid_plane.get(),self.grid_color,ortho_scale)
        cached=self._scene_cache is not None and self._scene_cache[0]==scene_key
        image=(self._scene_cache[1].copy() if cached else
               ImageOps.colorize(Image.linear_gradient('L'), '#1c1f28', '#171a23').resize((iw, ih)))
        painter=ImageDraw.Draw(image)
        projected={}
        def project(p):
            if p not in projected:
                x,y,z=(p[i]-center_offset[i] for i in range(3))
                depth=x*vx+y*vy+z*vz
                k=ortho_scale if ortho_scale is not None else focal/max(0.01,distance-depth)
                projected[p]=((cw/2+self.pan_x+k*(a*x-b*y))*quality,
                              (ch/2+self.pan_y+k*(s*(b*x+a*y)-t*z))*quality)
            return projected[p]
        def toward_camera(axis, center):
            return view[axis] if ortho_scale is not None else camera[axis]-center[axis]

        def in_front(points):
            return ortho_scale is not None or all(
                sum((p[i]-camera[i])*view[i] for i in range(3)) < -0.01 for p in points)

        if not cached:
            if self.grid_enabled.get():
                background = image.copy()
                self.draw_grid(painter, project, (vx,vy,vz), camera)
                fade = Image.linear_gradient('L').point(
                    lambda value: max(0, 205 - value * 2)).resize((iw, ih))
                image = Image.composite(background, image, fade)
                painter = ImageDraw.Draw(image)
            self.draw_canvas_bounds(painter, project, camera, view)
            visible=[]
            for axis,sign,pts,center,fill in faces:
                if sign*toward_camera(axis, center)<=1e-8 or not in_front(pts):
                    continue
                depth=center[0]*vx+center[1]*vy+center[2]*vz
                visible.append((depth,pts,fill))
            for _,pts,fill in sorted(visible,key=lambda f:f[0]):
                painter.polygon([project(p) for p in pts],fill=fill)
            self._scene_cache=(scene_key,image.copy())
        for selected in self.selection if self.object_is_visible(self.active_object) else ():
            if selected not in self.voxels or (self.layer.get()!='Все' and selected[2]!=int(self.layer.get())):
                continue
            low, high = cell_bounds(self.voxels, selected)
            vertices = [self.local_render_point(tuple(high[a] if corner[a] else low[a]
                              for a in range(3)))
                        for corner in product((0, 1), repeat=3)]
            for i in range(8):
                for bit in (1,2,4):
                    j=i^bit
                    if i<j:
                        painter.line([project(vertices[i]),project(vertices[j])],fill='#ffe16b',width=2)
        hit = None if self._dragging or self.selection_drag is not None or not self.is_edit_mode() else self.keyboard_hit()
        self._hover_key=hit
        tool=self.edit_tool.get()
        hint=''
        if hit and tool not in ('pan','orbit','extrude'):
            cell,normal=hit
            if tool=='template' and self.template_voxels is not None:
                cache_key=(id(self.voxels),id(self.template_voxels),hit)
                if self._ghost_cache is None or self._ghost_cache[0]!=cache_key:
                    size,stamp=self.template_voxels
                    ghost=template_placement(cell,normal,size,stamp)
                    inside = self.canvas_bounds['mode'] == 'dynamic' or all(
                        contains_box(self.canvas_bounds, box) for box in world_cell_boxes(ghost, self.world_offset, self.voxel_scale))
                    valid = inside and placement_valid(self.voxels, ghost)
                    self._ghost_cache = (cache_key, valid, inside, list(surface_faces(ghost)))
                _, valid, inside, ghost_faces = self._ghost_cache
                overlay=image.copy()
                brush=ImageDraw.Draw(overlay)
                items=[]
                for n,pts,color in ghost_faces:
                    points=tuple(self.local_render_point(p) for p in pts)
                    center=tuple(sum(p[i] for p in points)/4 for i in range(3))
                    if sum(n[i]*toward_camera(i, center) for i in range(3))<=1e-8 or not in_front(points):
                        continue
                    shade=0.98 if n[2] else 0.78 if n[0] else 0.60
                    fill=tuple(int(int(color[i:i+2],16)*shade) for i in (1,3,5)) if valid else (225,72,72)
                    items.append((sum(center[i]*(vx,vy,vz)[i] for i in range(3)),points,fill))
                for _,points,fill in sorted(items,key=lambda f:f[0]):
                    brush.polygon([project(p) for p in points],fill=fill)
                image=Image.blend(image,overlay,0.48)
                if not inside:
                    hint = ' | ' + tr('canvas_bounds.outside')
                else:
                    hint = ' | Шаблон: ' + ('ЛКМ — установить' if valid else 'пересечение или превышение размера')
            else:
                low, high = cell_bounds(self.voxels, cell)
                vertices = [self.local_render_point(tuple(high[a] if corner[a] else low[a]
                                  for a in range(3)))
                            for corner in product((0, 1), repeat=3)]
                if in_front(vertices):
                    overlay=image.copy()
                    brush=ImageDraw.Draw(overlay)
                    for i in range(8):
                        for bit in (1,2,4):
                            j=i^bit
                            if i<j:
                                brush.line([project(vertices[i]),project(vertices[j])],fill='white',width=2)
                    image=Image.blend(image,overlay,0.35)
                if tool in ('1', '0.75', '0.5', '0.25', 'paint', 'erase'):
                    brush_size = self.current_brush_size(tool)
                    if brush_size != (1, 1, 1):
                        pencil = tool not in ('paint', 'erase')
                        axis = next(i for i, n in enumerate(normal) if n)
                        shape = self.current_brush_shape(tool)
                        partial = (pencil and axis == self.pencil_axis and
                                   high[axis] - low[axis] < 1 and
                                   (normal[axis] > 0 and high[axis] < cell[axis] + 1 or
                                    normal[axis] < 0 and low[axis] > cell[axis]))
                        brush_low, brush_high = brush_bounds(cell, normal, brush_size, pencil, partial)
                        self.draw_brush_preview(image, project, in_front, brush_low, brush_high, shape)

        if self.selection_preview is not None:
            (_, transformed, shift), cells = self.selection_preview
            ghost = select_voxels(transformed, {
                tuple(p[i] - shift[i] for i in range(3)) for p in cells
            })
            overlay = image.copy()
            brush = ImageDraw.Draw(overlay)
            faces = []
            for normal, corners, color in surface_faces(ghost):
                points = tuple(self.local_render_point(tuple(p[i] + shift[i] for i in range(3)))
                               for p in corners)
                center = tuple(sum(p[i] for p in points) / 4 for i in range(3))
                if (sum(normal[i] * toward_camera(i, center) for i in range(3)) <= 1e-8
                        or not in_front(points)):
                    continue
                depth = sum(center[i] * view[i] for i in range(3))
                faces.append((depth, points, color))
            for _, points, color in sorted(faces, key=lambda face: face[0]):
                brush.polygon([project(p) for p in points], fill=color, outline='#ffe16b')
            image = Image.blend(image, overlay, 0.68)

        if self.selection_drag_error:
            hint = ' | ' + self.selection_drag_error
        elif self.selection and tool in ('select', 'extrude'):
            action = 'Вытягивание' if tool == 'extrude' else 'Перемещение'
            hint += ' | ' + action + ': тяните за оси X/Y/Z'
        if self.area_start is not None and self.area_end is not None:
            overlay=image.copy()
            brush=ImageDraw.Draw(overlay)
            x0,x1=sorted((self.area_start[0]*quality,self.area_end[0]*quality))
            y0,y1=sorted((self.area_start[1]*quality,self.area_end[1]*quality))
            brush.rectangle((x0,y0,x1,y1),fill='#537bcb',outline='#d0e0ff',width=2)
            image=Image.blend(image,overlay,0.22)
        if quality!=1:
            image=image.resize((cw,ch),Image.Resampling.NEAREST)
        self._image=ImageTk.PhotoImage(image,master=self.canvas)
        if not hasattr(self,'_image_item'):
            self._image_item=self.canvas.create_image(0,0,anchor='nw',image=self._image)
        else:
            self.canvas.itemconfigure(self._image_item,image=self._image)
        self.draw_axes(ch, right, down)
        self.canvas.delete('object_selection')
        if not self.is_edit_mode() and len(self.selected_objects) > 1:
            for index in self.selected_scene_indices():
                if not self.object_is_visible(index):
                    continue
                obj = self.scene_objects[index]
                low = tuple(obj['offset'][i] - self.world_offset[i] - self.physical_size[i]/2 for i in range(3))
                high = tuple(low[i] + physical_size(obj)[i] for i in range(3))
                for axis in range(3):
                    other = [i for i in range(3) if i != axis]
                    for a, b in product((0, 1), repeat=2):
                        start = list(low)
                        start[other[0]] = (low, high)[a][other[0]]
                        start[other[1]] = (low, high)[b][other[1]]
                        end = start.copy()
                        end[axis] = high[axis]
                        if in_front((start, end)):
                            points = [v / quality for p in (start, end) for v in project(tuple(p))]
                            self.canvas.create_line(*points, fill=ACCENT_HOVER, width=1, tags='object_selection')
        self.draw_move_axes(project, in_front, quality)
        self.view_gizmo.draw(right, down, view)
        self.undo_button.state(['!disabled' if self.undo_stack else 'disabled'])
        self.redo_button.state(['!disabled' if self.redo_stack else 'disabled'])
        self.parent._sync_voxel_zoom_range(self)
        self.zoom_slider.set(math.log(self.zoom))
        self.zoom_percent.set(f'{self.zoom:.0%}')
        selected_count = (f'Выделено: {len(self.selection)}' if self.is_edit_mode()
                          else f'Объектов выделено: {len(self.selected_scene_indices())}')
        dimensions = f'{w} × {d} × {h}'
        if self.voxel_scale != (1, 1, 1):
            dimensions += ' → ' + ' × '.join(f'{n:.4g}' for n in self.physical_size)
        self.status.set(f'{dimensions}   │   Вокселей: {self._voxel_count}   │   '
                        f'{selected_count}   │   ЛКМ: инструмент   │   '
                        'СКМ: перемещение   │   ПКМ: вращение   │   Колесо: масштаб' + hint)

