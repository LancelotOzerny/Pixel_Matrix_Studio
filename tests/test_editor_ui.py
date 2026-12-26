import json
import math
import sys
from dataclasses import replace
import tkinter as tk
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from pixel_studio.app import PixelStudioApp
from pixel_studio.editor import BLACK, TRANSPARENT
from pixel_studio.settings import SettingsStore
from pixel_studio.parser import load_document


class EditorUITests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory(dir=Path(__file__).resolve().parents[1])
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'source.json'
        self.path.write_text(json.dumps(dict(width=4, height=3, palette={'r': '#FF0000'},
                                            pixels=['rrrr'] * 3, custom={'a': 1})), encoding='utf-8')
        with patch('pixel_studio.app.SettingsStore', return_value=SettingsStore(Path(self.directory.name) / 'settings.json')):
            self.app = PixelStudioApp()
        self.addCleanup(self.app.destroy)
        self.errors = []
        self.app.report_callback_exception = lambda *args: self.errors.append(args)
        self.app.open_file(self.path)
        self.app.update()
        self.view = self.app.viewport
        x0, y0 = self.view.canvas.coords(self.view._image_item)
        self.assertAlmostEqual(x0 + self.app.document.width * self.view.zoom / 2,
                               self.view.canvas.winfo_width() / 2)
        self.assertAlmostEqual(y0 + self.app.document.height * self.view.zoom / 2,
                               self.view.canvas.winfo_height() / 2)
        self.view.canvas.focus_force()
        self.app.update()

    def event(self, x, y):
        x0, y0 = self.view.canvas.coords(self.view._image_item)
        return SimpleNamespace(x=int(x0 + (x + .5) * self.view.zoom),
                               y=int(y0 + (y + .5) * self.view.zoom))

    def drag(self, start, end):
        self.view._press(self.event(*start))
        self.view._motion(self.event(*end))
        self.view._release(self.event(*end))
        self.assertFalse(self.errors)

    def key(self, sequence):
        # Tk cannot synthesize Latin keysyms under every Windows input layout.
        keys = {'<Control-z>': (90, 4), '<Control-Shift-Z>': (90, 5),
                '<Control-s>': (83, 4), '<Control-Shift-S>': (83, 5),
                '<Control-d>': (68, 4)}
        def send():
            if sys.platform == 'win32' and sequence in keys:
                code, state = keys[sequence]
                self.view.canvas.event_generate('<KeyPress>', keycode=code, state=state)
            else:
                self.view.canvas.event_generate(sequence)
        self.view.canvas.focus_force()
        self.app.after(30, send)
        self.app.after(80, self.app.quit)
        self.app.mainloop()
        self.assertFalse(self.errors)

    def test_draw_erase_picker_palette_and_shortcuts(self):
        self.drag((0, 0), (3, 0))
        self.assertEqual([self.app.document.to_image().getpixel((x, 0)) for x in range(4)], [BLACK] * 4)
        self.assertIn('*', self.app.notebook.tab(self.app.notebook.select(), 'text'))
        self.key('<Control-z>')
        self.app.update()
        self.assertFalse(self.view.editor.dirty)
        self.key('<Control-Shift-Z>')
        self.app.update()
        self.assertTrue(self.view.editor.dirty)
        self.app.select_tool('eraser')
        self.drag((1, 0), (1, 2))
        self.app.select_tool('eyedropper')
        self.view._press(self.event(1, 1))
        self.assertEqual(self.app.current_color, TRANSPARENT)
        self.app.select_tool('pencil')
        self.drag((3, 2), (3, 2))
        self.assertEqual(self.app.document.to_image().getpixel((3, 2)), TRANSPARENT)
        self.assertIn(TRANSPARENT, self.app.palette_panel.colors)
        self.app.select_color((255, 0, 0, 255))
        self.drag((1, 1), (1, 1))
        self.assertEqual(self.app.document.to_image().getpixel((1, 1)), (255, 0, 0, 255))

    def test_palette_keeps_unused_colors_and_edits_them(self):
        red = (255, 0, 0, 255)
        self.app.add_palette_color()
        added = self.app.current_color
        self.assertIn(added, self.app.document.palette.values())
        self.assertIn(added, self.app.palette_panel.colors)
        self.app.edit_palette_color(added, (0, 0, 255, 255))
        self.assertIn((0, 0, 255, 255), self.app.document.palette.values())
        self.app.select_tool('eraser')
        self.drag((0, 0), (3, 2))
        self.assertIn(red, self.app.document.palette.values())
        self.assertIn(red, self.app.palette_panel.colors)
        self.app.delete_palette_color(red)
        self.assertNotIn(red, self.app.document.palette.values())
        self.assertNotIn(red, self.app.palette_panel.colors)
        self.app.select_color(TRANSPARENT)
        self.assertTrue(self.app.palette_panel.color_button.instate(['disabled']))

    def test_hex_keyboard_clipboard_in_both_modes(self):
        entry = self.app.palette_panel.hex_entry

        def send(code, key):
            entry.focus_force()
            self.app.update()
            if sys.platform == 'win32':
                entry.event_generate('<KeyPress>', keycode=code, state=4)
            else:
                entry.event_generate(f'<Control-{key}>')
            self.app.update()

        def paste(value):
            self.app.clipboard_clear()
            self.app.clipboard_append(value)
            send(86, 'v')

        self.app.select_color(TRANSPARENT)
        original = self.app.document
        paste('  12aB34  ')
        self.assertEqual(self.app.current_color, (18, 171, 52, 255))
        self.assertEqual(self.app.document, original)
        send(67, 'c')
        self.assertEqual(self.app.clipboard_get(), '#12AB34')
        self.app.open_voxel_mode()
        self.app.update()
        voxel = self.app.active_voxel
        original = voxel.voxels.copy()
        paste('#a3c')
        self.assertEqual(voxel.edit_color, '#aa33cc')
        self.assertEqual(set(voxel.voxels), set(original))
        self.assertEqual(set(voxel.voxels.values()), {'#aa33cc'})
        self.assertNotIn('#93bb26', voxel.voxels.values())
        voxel.history()
        self.assertEqual(voxel.voxels, original)
        send(67, 'c')
        self.assertEqual(self.app.clipboard_get(), '#AA33CC')
        self.assertFalse(self.errors)

    def test_palette_context_edits_clicked_swatch_not_selected(self):
        red = (255, 0, 0, 255)
        blue = (0, 0, 255, 255)
        self.app.add_palette_color()
        other = self.app.current_color
        panel = self.app.palette_panel
        red_x, red_y, _ = next(cell for cell in panel._cells if cell[2] == red)
        with patch('pixel_studio.ui.panels.palette.colorchooser.askcolor',
                   return_value=((0, 0, 255), '#0000ff')), patch.object(
                   tk.Menu, 'tk_popup', lambda menu, *_: menu.invoke(0)):
            panel._context_menu(SimpleNamespace(x=red_x + 2, y=red_y + 2, x_root=0, y_root=0))
        self.assertIn(other, self.app.document.palette.values())
        self.assertNotIn(red, self.app.document.palette.values())
        self.assertEqual(self.app.document.to_image().getpixel((0, 0)), blue)
        self.assertEqual(self.app.current_color, blue)

    def test_voxel_palette_renames_library_color_and_scene_geometry(self):
        self.app.open_voxel_mode()
        self.app.update()
        voxel = self.app.active_voxel
        voxel.library['colors'] = ['#93bb26', '#123456']
        voxel.create_scene_object(0)
        voxel.palette_select((18, 52, 86, 255))
        panel = self.app.palette_panel
        with patch('pixel_studio.ui.panels.palette.colorchooser.askcolor',
                   return_value=((255, 0, 0), '#ff0000')):
            panel._edit_swatch((147, 187, 38, 255))
        self.assertEqual(voxel.library['colors'], ['#ff0000', '#123456'])
        self.assertEqual(voxel.edit_color, '#ff0000')
        self.assertTrue(all(set(obj['voxels'].values()) == {'#ff0000'}
                            for obj in voxel.scene_objects))
        voxel.history()
        self.assertTrue(all(set(obj['voxels'].values()) == {'#93bb26'}
                            for obj in voxel.scene_objects))

    def test_voxel_tool_options_brush_and_existing_extrusion_selection(self):
        self.app.open_voxel_mode()
        self.app.update()
        voxel = self.app.active_voxel
        if not voxel.is_edit_mode():
            voxel.toggle_scene_mode()
        voxel.tool_buttons['pencil'].command()
        options = voxel.tool_options
        self.assertTrue(options.winfo_manager())
        self.assertEqual(voxel.edit_tool.get(), '1')
        options.brush_values[0].set('3')
        options.brush_values[1].set('3')
        options.axis_buttons[0].invoke()
        options.shape_buttons['0.5'].invoke()
        self.assertEqual(voxel.current_brush_size(), (3, 3, 1))
        voxel.apply_at(((0, 0, 0), (0, 0, 1)), voxel.edit_tool.get(), '#ff0000')
        self.assertEqual(len(voxel.voxels.slabs), 9)
        self.assertTrue(all(shape == (0, 2, False) for shape in voxel.voxels.slabs.values()))
        self.assertEqual(len(voxel.undo_stack), 1)
        voxel.select_edit_tool('erase')
        self.assertEqual(voxel.current_brush_size(), (1, 1, 1))
        options.brush_values[2].set('4')
        voxel.select_edit_tool('0.5')
        self.assertEqual(voxel.current_brush_size(), (3, 3, 1))
        self.assertEqual(voxel.pencil_axis, 0)
        voxel.select_edit_tool('select')
        options.selection_buttons['area'].invoke()
        voxel.select_all()
        before = set(voxel.selection)
        voxel.select_edit_tool('extrude')
        with patch.object(voxel, 'start_selection_drag', return_value=False):
            voxel.left_press(SimpleNamespace(x=100, y=100, state=0))
        self.assertEqual(voxel.selection, before)
        self.assertEqual(voxel.selection_mode, 'area')
        self.assertFalse(voxel.selection_stroke)
        self.assertFalse(options.selection_group.winfo_manager())
        voxel.select_edit_tool('0.5')
        self.app.geometry('650x650')
        self.app.update()
        for group in options._groups:
            self.assertLessEqual(group.winfo_x() + group.winfo_width(), options.winfo_width())
        self.app.change_theme('light')
        self.app.update()
        self.assertTrue(options.shape_group.winfo_ismapped())
        self.assertFalse(self.errors)

    def test_overlapping_voxel_brush_stamps_extend_one_stroke(self):
        self.app.open_voxel_mode()
        self.app.update()
        voxel = self.app.active_voxel
        voxel.set_text({'mode': 'voxel', 'size': [5, 3, 1],
                        'palette': {'1': '#112233'}, 'layers': [{'z': 0, 'pixels': ['11111'] * 3}]})
        if not voxel.is_edit_mode():
            voxel.toggle_scene_mode()
        voxel.choose_height('1')
        voxel.set_brush_size((3, 3, 1))
        voxel.stroke_active = True
        voxel.apply_at(((1, 1, 0), (0, 0, 1)), '1', '#ffffff')
        voxel.apply_at(((2, 1, 0), (0, 0, 1)), '1', '#ffffff')
        self.assertEqual(len(voxel.voxels), 27)
        self.assertEqual(len(voxel.undo_stack), 1)
        voxel.apply_at(((2, 1, 1), (0, 0, 1)), '1', '#ffffff')
        self.assertEqual(len(voxel.voxels), 27)
        voxel.stroke_active = False
        voxel.history()
        self.assertEqual(len(voxel.voxels), 15)

    def test_voxel_vertical_slab_rotation_and_project_roundtrip(self):
        self.app.open_voxel_mode()
        self.app.update()
        voxel = self.app.active_voxel
        if not voxel.is_edit_mode():
            voxel.toggle_scene_mode()
        voxel.choose_pencil_axis(1)
        voxel.choose_height('0.25')
        voxel.apply_at(((0, 0, 0), (0, 0, 1)), voxel.edit_tool.get(), '#ff0000')
        self.assertEqual(voxel.voxels.slabs, {(0, 0, 1): (1, 1, False)})
        voxel.toggle_scene_mode()
        voxel.rotate_scene_selection()
        self.assertEqual(voxel.voxels.slabs, {(0, 0, 1): (0, 1, True)})
        voxel.path = self.path.with_name('vertical.json')
        self.assertTrue(voxel.save())
        voxel.set_text(voxel.path.read_text())
        self.assertEqual(voxel.voxels.slabs, {(0, 0, 1): (0, 1, True)})
        voxel.draw()
        self.assertTrue(voxel._faces)
        self.assertFalse(self.errors)

    def test_voxel_hierarchy_multiselect_copy_merge_export_and_delete(self):
        from pixel_studio.voxel import parse_voxels
        self.app.open_voxel_mode()
        self.app.update()
        voxel = self.app.active_voxel
        if voxel.is_edit_mode():
            voxel.toggle_scene_mode()
        voxel.create_scene_object(0)
        voxel.create_scene_object(0)
        voxel.create_scene_object(1)
        self.app.update()
        tree = voxel.hierarchy_tree
        # First group row, three object rows, second group row, one object row.
        def click(row, state=0):
            tree.event_generate('<Button-1>', x=65, y=row * 30 + 15, state=state)
            tree.event_generate('<ButtonRelease-1>', x=65, y=row * 30 + 15, state=state)
            self.app.update()
        click(1)
        click(3, 1)
        self.assertEqual(voxel.selected_objects, {0, 1, 2})
        click(2, 4)
        self.assertEqual(voxel.selected_objects, {0, 2})
        click(5, 4)
        self.assertEqual(voxel.selected_objects, {0, 2, 3})
        voxel.focus_scene_selection(immediate=True)
        voxel.draw()
        self.assertEqual(len(voxel.canvas.find_withtag('object_selection')), 36)
        tree.event_generate('<Button-3>', x=65, y=105, rootx=100, rooty=100)
        self.app.update()
        menu = next(child for child in tree.winfo_children() if isinstance(child, tk.Menu))
        self.assertEqual(voxel.selected_objects, {0, 2, 3})
        labels = [menu.entrycget(i, 'label') for i in range(menu.index('end') + 1)
                  if menu.type(i) != 'separator']
        self.assertIn('Объединить', labels)
        self.assertIn('Экспорт отдельной модели…', labels)
        menu.unpost()
        menu.grab_release()
        export_path = self.path.with_name('selection.json')
        with patch('pixel_studio.editors.voxel.project.filedialog.asksaveasfilename', return_value=str(export_path)):
            self.assertTrue(voxel.export_scene_selection())
        _, exported = parse_voxels(export_path.read_text())
        self.assertEqual(len(exported), 3)
        # Ordinary shortcuts operate on every selected object in one transaction.
        event = lambda key: SimpleNamespace(widget=tree, state=4, keysym=key, keycode=ord(key.upper()))
        voxel.dispatch_key(event('c'))
        voxel.dispatch_key(event('d'))
        self.assertEqual(voxel.selected_objects, {4, 5, 6})
        self.assertEqual([o['group'] for o in voxel.scene_objects[4:]], [0, 0, 1])
        self.assertEqual(len(voxel.scene_objects), 7)
        voxel.history()
        self.assertEqual(voxel.selected_objects, {0, 2, 3})
        voxel.dispatch_key(event('v'))
        self.assertEqual(voxel.selected_objects, {4, 5, 6})
        voxel.history()
        self.assertTrue(voxel.merge_scene_selection())
        self.assertEqual(len(voxel.scene_objects), 2)
        self.assertEqual(len(voxel.voxels), 3)
        voxel.history()
        self.assertEqual(voxel.selected_objects, {0, 2, 3})
        with patch('pixel_studio.editors.voxel.scene.messagebox.askyesno', return_value=True):
            voxel.delete_scene_node()
        self.assertEqual(len(voxel.scene_objects), 1)
        voxel.history()
        self.assertEqual(voxel.selected_objects, {0, 2, 3})
        self.assertFalse(self.errors)

    def test_voxel_object_tools_transform_multiple_and_undo(self):
        self.app.open_voxel_mode()
        self.app.update()
        voxel = self.app.active_voxel
        voxel.set_text({'mode': 'voxel', 'size': [2, 1, 1],
                        'palette': {'1': '#112233'}, 'layers': [{'z': 0, 'pixels': ['11']}]})
        if voxel.is_edit_mode():
            voxel.toggle_scene_mode()
        voxel.create_scene_object(0)
        voxel.select_scene_objects({0, 1}, 0)
        voxel.rotate_button.command()
        self.assertEqual(voxel.object_tool, 'rotate')
        self.assertTrue(all(group in voxel.tool_options._groups for group in voxel.tool_options.rotate_groups))
        self.assertTrue(voxel.rotate_scene_selection(1))
        self.assertEqual(voxel.scene_objects[0]['size'], (1, 1, 2))
        self.assertEqual(voxel.scene_objects[1]['offset'], (0, 0, 0))
        voxel.scale_button.command()
        self.assertIn(voxel.tool_options.scale_group, voxel.tool_options._groups)
        voxel.tool_options.scale_value.set('200')
        voxel.tool_options.scale_axis.set('XYZ')
        voxel.tool_options._apply_scale()
        self.assertEqual(voxel.scene_objects[0]['size'], (1, 1, 2))
        self.assertEqual(voxel.scene_objects[1]['size'], (1, 1, 1))
        self.assertEqual(voxel.scene_objects[0]['scale'], (2, 2, 2))
        self.assertEqual(voxel.scene_objects[1]['scale'], (2, 2, 2))
        self.assertEqual(voxel.selected_objects, {0, 1})
        voxel.history()
        self.assertEqual(voxel.scene_objects[0]['size'], (1, 1, 2))
        voxel.history()
        self.assertEqual(voxel.scene_objects[0]['size'], (2, 1, 1))
        self.assertEqual(voxel.selected_objects, {0, 1})
        self.assertFalse(self.errors)

    def test_nondestructive_scaling_edit_pick_export_save_and_undo(self):
        from pixel_studio.voxel import parse_voxels
        self.app.open_voxel_mode()
        self.app.update()
        voxel = self.app.active_voxel
        voxel.set_text({'mode': 'voxel', 'size': [2, 1, 1],
                        'palette': {'1': '#112233', '2': '#445566'},
                        'heights': {'2': .5}, 'layers': [{'z': 0, 'pixels': ['12']}]})
        if voxel.is_edit_mode():
            voxel.toggle_scene_mode()
        original = voxel.voxels
        self.assertTrue(voxel.scale_scene_selection((.5, .5, .5)))
        self.assertIs(voxel.voxels, original)
        self.assertEqual(voxel.size, (2, 1, 1))
        self.assertEqual(voxel.physical_size, (1, .5, .5))
        self.assertEqual(voxel.scene_objects[0]['scale'], (.5, .5, .5))
        self.assertEqual(voxel.scene_selection_bounds(), ((0, 0, 0), (1, .5, .5)))
        self.assertTrue(voxel.scale_scene_selection((2, 2, 2)))
        self.assertIs(voxel.voxels, original)
        self.assertEqual(voxel.physical_size, (2, 1, 1))
        voxel.history()
        self.assertIs(voxel.voxels, original)
        self.assertEqual(voxel.physical_size, (1, .5, .5))

        # In orthographic top view, the scaled half-voxel is still individually selectable.
        voxel.focus_scene_selection(immediate=True)
        voxel.set_axis_view(2, 1)
        voxel.draw()
        camera,right,down,view,focal,cw,ch,layer,px,py,ortho=voxel._render_camera
        def screen(cell):
            p = voxel.local_render_point(cell)
            rel = tuple(p[i]-camera[i] for i in range(3))
            return (cw/2+px+ortho*sum(rel[i]*right[i] for i in range(3)),
                    ch/2+py+ortho*sum(rel[i]*down[i] for i in range(3)))
        hit = voxel.hit_at(*screen((1.5, .5, .25)))
        self.assertEqual(hit, ((1, 0, 0), (0, 0, 1)))
        self.assertEqual(voxel.pick_scene_object(*screen((1.5, .5, .25))), 0)
        voxel.toggle_scene_mode()
        voxel.apply_at(((0, 0, 0), (-1, 0, 0)), '1', '#ffffff')
        self.assertEqual(voxel.world_offset, (-.5, 0, 0))
        self.assertEqual(voxel.size, (3, 1, 1))
        self.assertEqual(voxel.voxel_scale, (.5, .5, .5))
        self.assertEqual(len(voxel.voxels), 3)
        voxel.toggle_scene_mode()
        voxel.path = self.path.with_name('scaled.json')
        self.assertTrue(voxel.save())
        payload = json.loads(voxel.path.read_text())
        self.assertEqual(payload['scene_objects'][0]['scale'], [.5, .5, .5])
        voxel.set_text(payload)
        self.assertEqual(voxel.world_offset, (-.5, 0, 0))
        self.assertEqual(voxel.voxel_scale, (.5, .5, .5))
        self.assertEqual(len(voxel.voxels), 3)
        for suffix in ('.json', '.obj'):
            path = self.path.with_name('scaled_export' + suffix)
            with patch('pixel_studio.editors.voxel.project.filedialog.asksaveasfilename', return_value=str(path)):
                self.assertTrue(voxel.export_scene_selection())
            if suffix == '.json':
                exported = json.loads(path.read_text())
                self.assertEqual(exported['scene_objects'][0]['scale'], [.5, .5, .5])
                self.assertEqual(len(parse_voxels(exported['scene_objects'][0]['model'])[1]), 3)
            else:
                vertices = [tuple(map(float, line.split()[1:])) for line in path.read_text().splitlines() if line.startswith('v ')]
                self.assertAlmostEqual(max(p[0] for p in vertices)-min(p[0] for p in vertices), 1.5)
                self.assertAlmostEqual(max(p[1] for p in vertices)-min(p[1] for p in vertices), .5)
        self.assertFalse(self.errors)

    def test_voxel_spherical_brush_ui_and_tool_specific_xyz(self):
        self.app.open_voxel_mode()
        self.app.update()
        voxel = self.app.active_voxel
        if not voxel.is_edit_mode():
            voxel.toggle_scene_mode()
        options = voxel.tool_options
        for field in options.brush_values:
            field.set('5')
        options.brush_shape_buttons['sphere'].invoke()
        self.assertEqual(voxel.current_brush_size(), (5, 5, 5))
        self.assertEqual(voxel.current_brush_shape(), 'sphere')
        voxel.apply_at(((0, 0, 0), (0, 0, 1)), '1', '#ffffff')
        self.assertEqual(len(voxel.voxels), 82)
        self.assertEqual(len(voxel.undo_stack), 1)
        voxel.select_edit_tool('erase')
        self.assertEqual(voxel.current_brush_size(), (1, 1, 1))
        self.assertEqual(voxel.current_brush_shape(), 'box')
        options.brush_values[1].set('4')
        voxel.select_edit_tool('1')
        self.assertEqual(voxel.current_brush_size(), (5, 5, 5))
        self.assertEqual(voxel.current_brush_shape(), 'sphere')
        voxel.select_edit_tool('erase')
        self.assertEqual(voxel.current_brush_size(), (1, 4, 1))
        self.assertFalse(self.errors)

    def test_voxel_selection_paste_move_extrude_and_undo(self):
        self.app.open_voxel_mode()
        self.app.update()
        voxel = self.app.active_voxel
        voxel.set_text({'mode': 'voxel', 'size': [2, 1, 1],
                        'palette': {'1': '#112233', '2': '#445566'},
                        'heights': {'1': .5}, 'layers': [{'z': 0, 'pixels': ['12']}]})
        if not voxel.is_edit_mode():
            voxel.toggle_scene_mode()
        voxel.select_all()
        voxel.copy_voxel()
        with patch.object(voxel, 'keyboard_hit', return_value=((0, 0, 0), (0, 0, -1))):
            voxel.paste_voxel()
        self.assertEqual(voxel.selection, {(2, 0, 0), (3, 0, 0)})
        self.assertEqual(voxel.target, (2, .5, .5))
        self.assertEqual(voxel.voxels.heights[(2, 0, 0)], 2)
        voxel.draw()
        self.assertTrue(voxel._move_axes)
        axis, start, tip, ux, uy, pixels = next(item for item in voxel._move_axes if item[0] == 1)
        x, y = start[0] + ux * 40, start[1] + uy * 40
        self.assertTrue(voxel.start_selection_drag(x, y))
        voxel.update_selection_drag(x + ux * pixels, y + uy * pixels)
        self.assertIsNotNone(voxel.selection_preview)
        self.assertEqual(len(voxel.undo_stack), 1)
        voxel.draw()
        voxel.finish_selection_drag(x + ux * pixels, y + uy * pixels)
        self.assertEqual(voxel.selection, {(2, 1, 0), (3, 1, 0)})
        self.assertEqual(len(voxel.undo_stack), 2)
        voxel.select_edit_tool('extrude')
        self.assertTrue(voxel.transform_selection(0, 2))
        self.assertEqual(voxel.selection, {(4, 1, 0), (5, 1, 0)})
        self.assertEqual(voxel.voxels[(4, 1, 0)], '#112233')
        self.assertEqual(voxel.voxels.heights[(4, 1, 0)], 2)
        self.assertEqual(len(voxel.undo_stack), 3)
        voxel.history()
        self.assertEqual(len(voxel.voxels), 4)
        self.assertFalse(self.errors)

    def test_voxel_fixed_selection_move_and_extrude_are_rejected(self):
        self.app.open_voxel_mode()
        self.app.update()
        voxel = self.app.active_voxel
        if not voxel.is_edit_mode():
            voxel.toggle_scene_mode()
        voxel.canvas_bounds = {'mode': 'fixed', 'size': [1, 1, 1], 'origin': [0, 0, 0]}
        voxel.select_all()
        before = dict(voxel.voxels)
        self.assertFalse(voxel.transform_selection(0, -1))
        voxel.select_edit_tool('extrude')
        self.assertFalse(voxel.transform_selection(2, 1))
        self.assertEqual(dict(voxel.voxels), before)
        self.assertFalse(voxel.undo_stack)

    def test_sketch_palette_eyedropper_and_height(self):
        image_path = self.path.with_suffix('.png')
        Image.new('RGB', (40, 30), (12, 34, 56)).save(image_path)
        self.app.geometry('800x720')
        with patch('pixel_studio.app.filedialog.askopenfilename', return_value=image_path):
            self.app.open_sketch()
        self.app.update()
        panel = self.app._shown_sketch
        self.assertEqual(len(self.app.notebook.tabs()), 1)
        self.app.select_color((255, 0, 0, 255))
        self.app.palette_panel.on_eyedropper()
        self.assertEqual(panel.canvas.cget('cursor'), 'crosshair')
        panel.canvas.event_generate('<ButtonPress-1>', x=panel.canvas.winfo_width() // 2,
                                    y=panel.canvas.winfo_height() // 2)
        self.assertEqual(self.app.current_color, (12, 34, 56, 255))
        self.assertEqual(panel.canvas.cget('cursor'), 'fleur')
        initial = panel.winfo_height()
        split = self.app.sketch_split
        x, y = split.sash_coord(0)
        split.sash_place(0, x, y + 25)
        self.app.update()
        self.assertEqual(panel.winfo_height(), initial - 25)

        model = Path(__file__).resolve().parents[1] / 'examples' / 'voxel_chunk.json'
        self.app.open_voxel_mode(model)
        with patch('pixel_studio.app.filedialog.askopenfilename', return_value=image_path):
            self.app.open_sketch()
        self.app.update()
        voxel = self.app.active_voxel
        self.assertTrue(voxel.voxels)
        panel = self.app._shown_sketch
        voxel.select_edit_tool('eyedropper')
        panel.canvas.event_generate('<ButtonPress-1>', x=panel.canvas.winfo_width() // 2,
                                    y=panel.canvas.winfo_height() // 2)
        self.assertEqual(voxel.edit_color, '#0c2238')
        self.app.geometry('650x400')
        self.app.update()
        self.assertGreater(panel.canvas.winfo_height(), 1)
        self.assertTrue(voxel.inspector.winfo_ismapped())
        self.assertGreaterEqual(self.app.palette_controls.winfo_height(), voxel.inspector.winfo_reqheight())
        self.assertFalse(self.errors)

    def test_shapes_preview_and_undo(self):
        self.app._create_document(12, 12)
        self.app.update()
        self.view = self.app.viewport
        for tool in ('line', 'square', 'circle'):
            with self.subTest(tool=tool):
                original = self.app.document
                self.app.select_tool(tool)
                self.view._press(self.event(1, 1))
                self.view._motion(self.event(7, 9))
                self.assertEqual(self.app.document, original)
                self.assertTrue(self.view.canvas.find_withtag('shape_preview'))
                self.view._release(self.event(7, 9))
                image = self.app.document.to_image()
                expected = {'line': (7, 9), 'square': (7, 7), 'circle': (4, 1)}
                self.assertEqual(image.getpixel(expected[tool]), BLACK)
                if tool == 'square':
                    self.assertEqual(image.getpixel((4, 4)), TRANSPARENT)
                elif tool == 'circle':
                    self.assertEqual(image.getpixel((4, 4)), BLACK)
                self.view.editor.undo()
                self.view.refresh()
                self.assertEqual(self.app.document, original)

    def test_stroke_defers_intermediate_redraws_and_flushes_on_release(self):
        self.view._press(self.event(0, 0))
        for x in range(1, 4):
            self.view._motion(self.event(x, 0))
        self.assertIsNotNone(self.view._refresh_id)
        self.view._release(self.event(3, 0))
        self.assertIsNone(self.view._refresh_id)
        self.assertEqual([self.app.document.to_image().getpixel((x, 0)) for x in range(4)], [BLACK] * 4)

    def test_create_document_and_recent_file_menu(self):
        self.app._create_document(2, 3)
        self.assertEqual(self.app.document.width, 2)
        self.assertEqual(self.app.document.height, 3)
        self.assertIsNone(self.app.document.source)
        self.assertEqual(set(self.app.document.to_image().getdata()), {TRANSPARENT})
        paths = []
        for index in range(12):
            path = Path(self.directory.name) / f'recent-{index}.json'
            path.write_text(self.path.read_text(encoding='utf-8'), encoding='utf-8')
            self.app._add_recent_file(path)
            paths.append(path.resolve())
        self.assertEqual(self.app.settings.recent_files, tuple(str(path) for path in reversed(paths[-10:])))
        self.app._populate_recent_menu()
        self.assertEqual(self.app.recent_menu.index('end'), 9)
        self.assertIn('recent-11.json', self.app.recent_menu.entrycget(0, 'label'))
        missing = Path(self.directory.name) / 'missing.json'
        with patch('pixel_studio.app.messagebox.showerror') as show_error:
            self.app.open_recent(missing)
        show_error.assert_called_once()

    def test_ctrl_n_opens_create_dialog(self):
        with patch.object(self.app, 'create_document') as create_document:
            event = SimpleNamespace(widget=self.view.canvas, keysym='n', keycode=78, state=4)
            self.assertEqual(self.app._hotkey_pressed(event), 'break')
        create_document.assert_called_once()

    def test_resize_and_duplicate_document(self):
        self.app.resize_document(6, 4, ('right', 'bottom'))
        self.assertEqual((self.app.document.width, self.app.document.height), (6, 4))
        self.assertEqual(self.app.document.to_image().getpixel((2, 1)), (255, 0, 0, 255))
        self.assertIn('*', self.app.notebook.tab(self.app.notebook.select(), 'text'))
        original = self.app.document
        self.app.duplicate_document()
        duplicate = self.app.document
        self.assertIsNone(duplicate.source)
        self.assertEqual(duplicate.to_image().tobytes(), original.to_image().tobytes())
        self.assertNotEqual(duplicate.name, original.name)

    def test_settings_open_in_separate_window_and_apply_appearance(self):
        self.app.show_settings()
        self.app.update()
        window = self.app.settings_window
        self.assertIsNotNone(window)
        self.assertNotEqual(str(window), str(self.app))
        # X11/Wayland window managers may adjust requested positions for
        # decorations and work areas. Verify approximate centering, not pixels.
        tolerance = 64 if sys.platform.startswith('linux') else 1
        self.assertAlmostEqual(window.winfo_rootx() + window.winfo_width() / 2,
                               self.app.winfo_rootx() + self.app.winfo_width() / 2, delta=tolerance)
        self.assertAlmostEqual(window.winfo_rooty() + window.winfo_height() / 2,
                               self.app.winfo_rooty() + self.app.winfo_height() / 2, delta=tolerance)
        self.assertTrue(self.app.editor_frame.winfo_ismapped())
        self.assertIn('appearance', self.app._settings_category_buttons)
        self.app.setting_values['background_color'].set('#20222E')
        self.app.setting_values['grid_width'].set('4')
        self.app.setting_values['grid_height'].set('5')
        self.app.setting_values['grid_color'].set('#45404A')
        self.app._settings_checkerboard.set(False)
        self.app.save_settings()
        self.assertIsNone(self.app.settings_window)
        self.assertEqual(self.app.settings.background_color, '#20222E')
        self.assertEqual((self.app.settings.grid_width, self.app.settings.grid_height), (4, 5))
        self.assertFalse(self.app.settings.checkerboard_background)
        self.assertFalse(self.app.checkerboard_enabled.get())

    def test_hotkey_settings_and_tooltip(self):
        self.assertEqual(self.app.tool_tooltips['eraser'].text, 'Ластик (E)')
        self.app.show_settings('hotkeys')
        self.app.update()
        self.assertEqual(self.app._settings_hotkeys['toggle_checkerboard'].get(), 'Ctrl+G')
        self.assertEqual(self.app._settings_hotkeys['zoom_in'].get(), 'Ctrl++')
        canvas = self.app._settings_content_canvas
        before = canvas.yview()
        event = SimpleNamespace(x_root=canvas.winfo_rootx() + 10, y_root=canvas.winfo_rooty() + 10, delta=-120)
        self.assertEqual(self.app._scroll_settings_content(event), 'break')
        self.assertGreater(canvas.yview()[0], before[0])
        self.app._settings_hotkeys['eraser'].set('Q')
        self.app.save_settings()
        self.assertEqual(self.app.settings.hotkeys['eraser'], 'Q')
        self.assertEqual(self.app.tool_tooltips['eraser'].text, 'Ластик (Q)')
        self.app.select_tool('pencil')
        event = SimpleNamespace(widget=self.view.canvas, keycode=81, keysym='q', state=0)
        self.assertEqual(self.app._hotkey_pressed(event), 'break')
        self.assertEqual(self.app.active_tool, 'eraser')

    def test_selection_keys_and_single_history_action(self):
        self.app.select_tool('select')
        self.drag((0, 0), (1, 1))
        self.assertEqual(self.view.editor.selection, (0, 0, 2, 2))
        self.drag((0, 0), (2, 1))
        self.assertEqual(self.app.document.to_image().getpixel((0, 0)), (255, 0, 0, 255))
        self.assertEqual(len(self.view.editor.undo_stack), 0)
        self.key('<Escape>')
        self.app.update()
        self.assertFalse(self.view.editor.dirty)
        self.drag((0, 0), (1, 1))
        self.drag((0, 0), (2, 1))
        self.key('<Return>')
        self.app.update()
        self.assertEqual(len(self.view.editor.undo_stack), 1)
        self.assertIsNone(self.view.editor.selection)
        self.app.history_action('undo')
        self.assertFalse(self.view.editor.dirty)
        self.drag((0, 0), (1, 1))
        self.key('<Control-d>')
        self.app.update()
        self.assertIsNone(self.view.editor.selection)

    def test_selection_copy_cut_paste_and_new_canvas(self):
        self.app.select_tool('select')
        self.drag((0, 0), (1, 0))
        self.app.selection_action('copy')
        self.assertEqual(self.app.selection_clipboard[0][0], (255, 0, 0, 255))
        self.app.selection_action('paste')
        self.assertIsNotNone(self.view.editor.selection)
        self.app.selection_action('cut')
        self.assertEqual(self.view.editor.document.to_image().getpixel((1, 1)), TRANSPARENT)
        self.app.selection_action('new_canvas')
        self.assertEqual(self.app.document.width, 2)
        self.assertEqual(self.app.document.height, 1)

    def test_tool_panel_disposal_is_idempotent(self):
        self.app.open_voxel_mode()
        self.app.update()
        voxel = self.app.active_voxel
        panel = voxel.floating_tools
        self.app.set_panel_position('tools', 'right')
        self.app.update()
        panel.destroy()
        panel.destroy()
        self.assertFalse(panel.winfo_exists())
        self.assertFalse(self.errors)

    def test_voxel_tool_grid_creation(self):
        self.app.open_voxel_mode()
        self.app.update()
        voxel = self.app.active_voxel
        self.assertIsNotNone(voxel)
        self.assertFalse(voxel.floating_tools.content.pack_slaves())
        voxel.toggle_scene_mode()
        self.app.update()
        self.assertTrue(voxel.floating_tools.content.grid_slaves())
        self.assertFalse(voxel.floating_tools.content.pack_slaves())
        self.assertFalse(self.errors)

    def test_tools_are_real_dock_panes(self):
        panel = self.app.tool_panel
        for position in ('left', 'right', 'top', 'bottom'):
            self.app.set_panel_position('tools', position)
            self.app.update()
            self.assertIn(str(panel), tuple(map(str, self.app.tool_panes.panes())))
            self.assertEqual(panel.winfo_manager(), 'panedwindow')
            self.assertTrue(panel.winfo_ismapped())
        self.app.set_panel_position('tools', 'floating')
        self.app.update()
        self.assertEqual(panel.winfo_toplevel(), panel)
        self.app.set_panel_position('tools', 'free')
        self.app.update()
        self.assertEqual(panel.winfo_manager(), 'place')
        self.assertTrue(panel.winfo_ismapped())
        self.app.set_panel_position('tools', 'right')
        self.app.open_voxel_mode()
        self.app.update()
        voxel_panel = self.app.active_voxel.floating_tools
        self.assertIn(str(voxel_panel), tuple(map(str, self.app.tool_panes.panes())))
        self.assertNotIn(str(panel), tuple(map(str, self.app.tool_panes.panes())))
        self.assertFalse(self.errors)

    def test_viewport_resize_preserves_camera_offset(self):
        def offset():
            x, y = self.view.canvas.coords(self.view._image_item)
            return (x + self.app.document.width * self.view.zoom / 2 - self.view.canvas.winfo_width() / 2,
                    y + self.app.document.height * self.view.zoom / 2 - self.view.canvas.winfo_height() / 2)

        self.app.geometry('900x650')
        self.app.update()
        for value in offset():
            self.assertAlmostEqual(value, 0)
        self.view._start_pan(SimpleNamespace(x=100, y=100))
        self.view._pan(SimpleNamespace(x=123, y=117))
        self.view._end_pan(SimpleNamespace(x=123, y=117))
        self.app.geometry('1000x700')
        self.app.update()
        for value, expected in zip(offset(), (23, 17)):
            self.assertAlmostEqual(value, expected)
        self.assertFalse(self.errors)

    def test_pan_any_tool_zoom_and_coordinate_mapping(self):
        doc = self.app.document
        for tool in self.app.tool_buttons:
            self.app.select_tool(tool)
            self.view.canvas.event_generate('<ButtonPress-2>', x=120, y=120)
            self.view.canvas.event_generate('<B2-Motion>', x=143, y=137)
            self.view.canvas.event_generate('<ButtonRelease-2>', x=143, y=137)
            self.assertEqual(self.app.document, doc)
        self.app.select_tool('pan')
        self.drag((0, 0), (2, 2))
        self.assertEqual(self.app.document, doc)
        self.app.select_tool('pencil')
        focal = self.event(2, 1)
        self.view._change_zoom(8, (focal.x, focal.y))
        self.assertEqual(self.view.pixel_at(focal), (2, 1))
        self.drag((2, 1), (2, 1))
        self.assertEqual(self.app.document.to_image().getpixel((2, 1)), BLACK)
        self.assertEqual(self.app.document.to_image().getpixel((1, 1)), (255, 0, 0, 255))
        self.assertFalse(self.errors)

    def test_checkerboard_toggle_is_visual_and_persisted(self):
        self.assertTrue(self.app.checkerboard_enabled.get())
        self.assertFalse(self.view.canvas.find_withtag('checker'))
        self.app.select_tool('eraser')
        self.drag((0, 0), (0, 0))
        self.assertTrue(self.view.canvas.find_withtag('checker'))
        pixels_before = self.app.document.pixels
        palette_before = self.app.document.palette
        self.app.checkerboard_enabled.set(False)
        self.app.toggle_checkerboard()
        self.app.update()
        self.assertFalse(self.view.canvas.find_withtag('checker'))
        self.assertEqual(self.app.document.pixels, pixels_before)
        self.assertEqual(self.app.document.palette, palette_before)
        self.assertFalse(self.app.settings_store.load().checkerboard_background)
        self.app.checkerboard_enabled.set(True)
        self.app.toggle_checkerboard()
        self.app.update()
        self.assertTrue(self.view.canvas.find_withtag('checker'))

    def test_save_shortcuts_save_as_undo_and_export(self):
        self.drag((0, 0), (0, 0))
        self.key('<Control-s>')
        self.app.update()
        self.assertFalse(self.view.editor.dirty)
        self.assertEqual(load_document(self.path).to_image().getpixel((0, 0)), BLACK)
        self.drag((1, 0), (1, 0))
        destination = Path(self.directory.name) / 'copy.json'
        with patch('pixel_studio.app.filedialog.asksaveasfilename', return_value=str(destination)):
            self.key('<Control-Shift-S>')
            self.app.update()
        self.assertTrue(destination.exists())
        self.assertEqual(self.app.document.source, destination)
        self.app.history_action('undo')
        self.assertEqual(self.app.document.source, destination)
        self.assertTrue(self.view.editor.dirty)
        self.app.history_action('redo')
        self.assertFalse(self.view.editor.dirty)
        png = Path(self.directory.name) / 'export.png'
        with patch('pixel_studio.app.filedialog.asksaveasfilename', return_value=str(png)):
            self.app.export_png()
        self.assertTrue(png.exists())
        self.assertFalse(self.errors)

    def test_close_cancel_save_failure_and_exit(self):
        self.drag((0, 0), (0, 0))
        with patch('pixel_studio.app.messagebox.askyesnocancel', return_value=None):
            self.app.close_tab()
        self.assertEqual(len(self.app.tabs), 1)
        with patch('pixel_studio.app.messagebox.askyesnocancel', return_value=True), \
             patch('pixel_studio.app.save_document', side_effect=OSError('disk full')), \
             patch('pixel_studio.app.messagebox.showerror'):
            self.app.close_tab()
        self.assertEqual(len(self.app.tabs), 1)
        self.assertTrue(self.view.editor.dirty)
        with patch('pixel_studio.app.messagebox.askyesnocancel', return_value=True):
            self.app.close_tab()
        self.assertFalse(self.app.tabs)
        self.assertEqual(load_document(self.path).to_image().getpixel((0, 0)), BLACK)
        self.app.open_file(self.path)
        self.view = self.app.viewport
        self.drag((1, 1), (1, 1))
        with patch('pixel_studio.app.messagebox.askyesnocancel', return_value=None), patch.object(self.app, 'destroy') as destroy:
            self.app.request_exit()
            destroy.assert_not_called()

    def test_tabs_independent_history_and_fill(self):
        self.drag((0, 0), (3, 0))
        first = self.app.notebook.select()
        other = Path(self.directory.name) / 'second.json'
        other.write_bytes(self.path.read_bytes())
        self.app.open_file(other)
        self.app.update()
        self.view = self.app.viewport
        self.app.select_tool('fill')
        self.view._press(self.event(2, 1))
        self.assertTrue(self.view.editor.dirty)
        self.app.history_action('undo')
        self.assertFalse(self.view.editor.dirty)
        self.app.notebook.select(first)
        self.app.update()
        self.assertTrue(self.app.viewport.editor.dirty)
        self.assertIn(BLACK, self.app.palette_panel.colors)
        self.assertFalse(self.errors)

    def test_unsaved_document_dialog_cancel_and_save(self):
        self.view.editor.document = replace(self.view.editor.document, source=None)
        self.view.editor.saved = self.view.editor.document
        self.view.refresh()
        self.drag((0, 0), (0, 0))
        with patch('pixel_studio.app.filedialog.asksaveasfilename', return_value=''):
            self.assertFalse(self.app.save_file())
        self.assertTrue(self.view.editor.dirty)
        destination = Path(self.directory.name) / 'new.json'
        with patch('pixel_studio.app.filedialog.asksaveasfilename', return_value=str(destination)):
            self.assertTrue(self.app.save_file())
        self.assertEqual(self.app.document.source, destination)
        self.assertFalse(self.view.editor.dirty)

    def test_palette_click_and_middle_pan_during_stroke(self):
        red_x, red_y, _ = self.app.palette_panel._cells[1]
        self.app.palette_panel._choose(SimpleNamespace(x=red_x + 2, y=red_y + 2))
        self.assertEqual(self.app.current_color, (255, 0, 0, 255))
        transparent_x, transparent_y, _ = self.app.palette_panel._cells[0]
        self.app.palette_panel._choose(SimpleNamespace(x=transparent_x + 2, y=transparent_y + 2))
        self.assertEqual(self.app.current_color, TRANSPARENT)
        self.app.select_color(BLACK)
        self.view._press(self.event(0, 0))
        before = self.app.document
        self.view._start_pan(SimpleNamespace(x=10, y=10))
        self.view._pan(SimpleNamespace(x=30, y=30))
        self.view._end_pan(SimpleNamespace(x=30, y=30))
        self.view._release(self.event(3, 2))
        self.assertEqual(self.app.document, before)
        self.assertEqual(len(self.view.editor.undo_stack), 1)

    def test_palette_add_tile_adds_and_selects_a_color(self):
        colors_before = len(self.app.palette_panel.colors)
        add_x, add_y, add_tile = self.app.palette_panel._cells[-1]
        self.assertIs(add_tile, self.app.palette_panel.ADD_COLOR)
        self.app.palette_panel._choose(SimpleNamespace(x=add_x + 2, y=add_y + 2))
        self.assertEqual(len(self.app.palette_panel.colors), colors_before + 1)
        self.assertIn(self.app.current_color, self.app.palette_panel.colors)

    def test_palette_eyedropper_edits_selected_color_without_switching_tool(self):
        self.app.select_tool('pencil')
        self.drag((0, 0), (0, 0))
        self.app.select_color((255, 0, 0, 255))
        self.app.activate_eyedropper()
        self.assertEqual(self.app.active_tool, 'pencil')
        self.view._press(self.event(0, 0))
        self.assertEqual(self.app.current_color, BLACK)
        self.assertNotIn((255, 0, 0, 255), self.app.document.palette.values())

    def test_language_fallback_refreshes_interface_without_restart(self):
        self.app.change_language('missing-language')
        self.app.update()
        self.assertEqual(self.app.settings.language, 'ru')
        self.assertTrue(self.app.header.winfo_exists())
        self.assertFalse(self.errors)

    def test_palette_panel_starts_at_200px_and_is_limited_to_300px(self):
        self.app.update_idletasks()
        self.assertLessEqual(self.app.palette_panel.winfo_width(), 205)
        self.app.editor_panes.sash_place(0, 100, 0)
        self.app._limit_palette_width()
        self.app.update_idletasks()
        self.assertLessEqual(self.app.palette_panel.winfo_width(), 305)


    def test_shared_history_window_and_scene_undo(self):
        self.drag((0, 0), (1, 0))
        self.app.show_history()
        self.app.history_window.refresh()
        self.assertEqual(self.app.history_window.listbox.size(), 2)
        self.app.history_window.listbox.selection_clear(0, tk.END)
        self.app.history_window.listbox.selection_set(0)
        self.app.history_window.jump()
        self.assertFalse(self.view.editor.dirty)
        self.app.history_window.destroy()

        self.app.open_voxel_mode()
        self.app.update()
        voxel = self.app.active_voxel
        before = len(voxel.scene_objects)
        voxel.create_scene_object(0)
        self.assertEqual(len(voxel.scene_objects), before + 1)
        self.app.history_action('undo')
        self.assertEqual(len(voxel.scene_objects), before)
        self.app.history_action('redo')
        self.assertEqual(len(voxel.scene_objects), before + 1)
        old = voxel.world_offset
        voxel.move_scene_selection((1, 0, 0))
        self.app.history_action('undo')
        self.assertEqual(voxel.world_offset, old)
        self.assertFalse(self.errors)

    def test_dynamic_pixel_stroke_and_resize_preserve_world_camera(self):
        self.app.resize_document(4, 3, mode='dynamic')
        original = self.event(0, 0)
        outside = self.event(-2, -1)
        self.view._press(original)
        self.view._motion(outside)
        self.view._release(outside)
        doc = self.app.document
        self.assertEqual(doc.canvas_origin, (-2, -1))
        self.assertEqual(self.view.pixel_at(original), (2, 1))
        self.assertEqual(self.view.pixel_at(outside), (0, 0))
        self.assertEqual(doc.to_image().getpixel((0, 0)), BLACK)
        zoom = self.view.zoom
        self.app.resize_document(12, 8, ('right', 'bottom'), mode='fixed')
        self.assertEqual(self.view.pixel_at(original), (8, 5))
        self.assertEqual(self.view.zoom, zoom)
        self.assertFalse(self.errors)

    def test_free_grid_is_world_aligned_and_covers_the_view(self):
        self.app.resize_document(4, 3, mode='dynamic')
        view = self.view
        view.set_grid(4, 3, '#aaa')

        def lines():
            return [view.canvas.coords(item) for item in view.canvas.find_withtag('grid')]

        initial = lines()
        self.assertIn([initial[0][0], 0, initial[0][0], view.canvas.winfo_height()], initial)
        self.assertTrue(any(x0 == 0 and x1 == view.canvas.winfo_width() and y0 == y1
                            for x0, y0, x1, y1 in initial))

        outside = self.event(-2, -1)
        view._press(outside)
        view._release(outside)
        self.assertEqual(self.app.document.canvas_origin, (-2, -1))
        self.assertEqual(lines(), initial)

        view._start_pan(SimpleNamespace(x=100, y=100))
        view._pan(SimpleNamespace(x=137, y=125))
        view._end_pan(SimpleNamespace(x=137, y=125))
        self.assertNotEqual(lines(), initial)
        view._change_zoom(2)
        self.app.geometry('950x660')
        self.app.update()

        x, y = view.canvas.coords(view._image_item)
        ox, oy = self.app.document.canvas_origin
        world_x, world_y = x - ox * view.zoom, y - oy * view.zoom
        for x0, y0, x1, y1 in lines():
            if x0 == x1:
                self.assertAlmostEqual((x0 - world_x) / (4 * view.zoom),
                                       round((x0 - world_x) / (4 * view.zoom)))
                self.assertEqual((y0, y1), (0, view.canvas.winfo_height()))
            else:
                self.assertAlmostEqual((y0 - world_y) / (3 * view.zoom),
                                       round((y0 - world_y) / (3 * view.zoom)))
                self.assertEqual((x0, x1), (0, view.canvas.winfo_width()))

    def test_large_stroke_reuses_checker_grid_and_rgba_cache(self):
        self.app._create_project('2D', 'dynamic', (200, 518))
        self.app.geometry('1200x850')
        self.app.update()
        self.view = view = self.app.viewport
        view._change_zoom(3)
        checker = view.canvas.find_withtag('checker')
        grid = view.canvas.find_withtag('grid')
        preview = view._preview
        rows = view.editor.document.pixels
        self.assertEqual(len(checker), 1)
        with patch.object(type(view.editor.document), 'to_image', side_effect=AssertionError('full rebuild')):
            self.drag((98, 259), (104, 259))
            self.app.select_tool('eraser')
            self.drag((98, 259), (98, 259))
        self.assertIs(view._preview, preview)
        self.assertEqual(view.canvas.find_withtag('checker'), checker)
        self.assertEqual(view.canvas.find_withtag('grid'), grid)
        self.assertIs(view.editor.document.pixels[260], rows[260])
        self.assertEqual(view._original.getpixel((104, 259)), BLACK)
        self.assertEqual(view._original.getpixel((98, 259)), TRANSPARENT)
        left, top, _, _ = view._visible_box
        self.assertTrue(view.tk.getboolean(view.tk.call(
            str(preview), 'transparency', 'get', (98 - left) * view.zoom, (259 - top) * view.zoom)))

    def test_stroke_updates_memory_and_writes_json_on_save(self):
        before = self.path.read_bytes()
        from pixel_studio import app
        with patch.object(app, 'save_document', wraps=app.save_document) as persist:
            self.drag((0, 0), (3, 0))
            persist.assert_not_called()
            self.assertEqual(self.path.read_bytes(), before)
            self.assertTrue(self.app.save_file())
            persist.assert_called_once()
        self.assertEqual(load_document(self.path).to_image().getpixel((3, 0)), BLACK)

    def test_pixel_crop_confirmation_can_cancel(self):
        from tkinter import ttk
        from pixel_studio.localization import tr

        before = self.app.document
        self.app.show_resize_dialog()
        dialog = next(widget for widget in self.app.winfo_children() if isinstance(widget, tk.Toplevel))
        form = dialog.winfo_children()[0]
        for field in (widget for widget in form.winfo_children() if isinstance(widget, ttk.Spinbox)):
            field.delete(0, 'end')
            field.insert(0, '1')
        buttons = form.grid_slaves(row=4)[0]
        apply = next(button for button in buttons.winfo_children() if button.cget('text') == tr('image.apply'))
        with patch('pixel_studio.editors.pixel.controller.messagebox.askyesno',
                   side_effect=(False, True)) as confirm:
            apply.invoke()
            self.assertEqual(self.app.document, before)
            self.assertTrue(dialog.winfo_exists())
            apply.invoke()
        self.assertEqual(confirm.call_count, 2)
        self.assertEqual((self.app.document.width, self.app.document.height), (1, 1))
        self.app.history_action('undo')
        self.assertEqual(self.app.document, before)

    def test_voxel_fixed_limits_edits_and_free_expands_scene(self):
        self.app._create_project('3D', 'fixed', (1, 1, 1))
        voxel = self.app.active_voxel
        if not voxel.is_edit_mode():
            voxel.toggle_scene_mode()
        voxel.apply_at(((0, 0, 0), (-1, 0, 0)), '0.5', '#ff0000')
        voxel.move_scene_selection((1, 0, 0))
        voxel.create_scene_object(0)
        self.assertEqual(len(voxel.scene_geometry()), 1)
        self.assertFalse(voxel.undo_stack)

        def camera():
            return (tuple(t + n for t, n in zip(voxel.target, voxel.world_offset)),
                    voxel.zoom, voxel.camera_distance, voxel.angle, voxel.elevation)

        before = camera()
        voxel.show_bounds_dialog()
        dialog = next(widget for widget in self.app.winfo_children() if hasattr(widget, 'mode_buttons'))
        dialog.mode_buttons['dynamic'].invoke()
        dialog.submit()
        voxel.apply_at(((0, 0, 0), (-1, 0, 0)), '0.5', '#ff0000')
        self.assertEqual(voxel.canvas_bounds['origin'], [-1, 0, 0])
        self.assertEqual(voxel.canvas_bounds['size'], [2, 1, 1])
        self.assertEqual(voxel.scene_geometry().heights[(-1, 0, 0)], 2)
        self.assertEqual(camera(), before)

        voxel.show_bounds_dialog()
        dialog = next(widget for widget in self.app.winfo_children() if hasattr(widget, 'mode_buttons'))
        dialog.mode_buttons['fixed'].invoke()
        dialog.dimensions[0].set('1')
        with patch('pixel_studio.editors.voxel.project.messagebox.askyesno',
                   side_effect=(False, True)) as confirm:
            dialog.submit()
            self.assertEqual(len(voxel.scene_geometry()), 2)
            dialog.submit()
        self.assertEqual(confirm.call_count, 2)
        self.assertEqual(voxel.canvas_bounds['mode'], 'fixed')
        self.assertEqual(list(voxel.scene_geometry()), [(-1, 0, 0)])
        self.assertEqual(camera(), before)

        voxel.path = self.path.with_name('scene.json')
        self.assertTrue(voxel.save())
        old_bounds = voxel.canvas_bounds
        saved = json.loads(voxel.path.read_text(encoding='utf-8'))
        voxel.history()
        self.assertEqual(voxel.canvas_bounds['mode'], 'dynamic')
        self.assertEqual(len(voxel.scene_geometry()), 2)
        self.assertEqual(camera(), before)
        voxel.set_text(saved)
        self.assertEqual(voxel.canvas_bounds, old_bounds)
        self.assertEqual(voxel.scene_geometry().heights[(-1, 0, 0)], 2)
        self.assertFalse(self.errors)

    def test_voxel_zoom_out_expands_with_geometry_without_recentering(self):
        self.app._create_project('3D', 'dynamic', (16, 16, 16))
        self.app.update()
        voxel = self.app.active_voxel
        if not voxel.is_edit_mode():
            voxel.toggle_scene_mode()
        target = voxel.target
        self.assertEqual(voxel.view_radius, 16)
        voxel.scale(0.01)
        self.assertAlmostEqual(voxel.view_distance, 16)

        for x in range(8):
            voxel.apply_at(((x, 0, 0), (1, 0, 0)), '1', '#ff0000')
        self.assertEqual(voxel.view_radius, 18)
        self.assertAlmostEqual(voxel.view_distance, 16)
        voxel.scale(0.01)
        self.assertAlmostEqual(voxel.view_distance, 18)
        self.assertEqual(voxel.target, target)

        for x in range(8, 30):
            voxel.apply_at(((x, 0, 0), (1, 0, 0)), '1', '#ff0000')
        if voxel._pending_draw is not None:
            voxel.after_cancel(voxel._pending_draw)
        voxel.draw()
        self.assertAlmostEqual(float(self.app.zoom_scale.cget('from')),
                               math.log(voxel.minimum_zoom))
        voxel.set_zoom(self.app.zoom_scale.cget('from'))
        self.assertEqual(voxel.view_radius, 50)
        self.assertAlmostEqual(voxel.view_distance, 50)
        self.assertEqual(voxel.target, target)

    def test_fixed_voxel_zoom_uses_configured_size_before_edit(self):
        self.app._create_project('3D', 'fixed', (24, 4, 4))
        self.app.update()
        voxel = self.app.active_voxel
        self.assertEqual(len(voxel.voxels), 1)
        self.assertEqual(voxel.view_radius, 48)
        self.assertEqual(voxel.target, (12, 2, 2))
        voxel.scale(0.01)
        self.assertAlmostEqual(voxel.view_distance, 48)
        self.app.update()
        if voxel._pending_draw is not None:
            voxel.after_cancel(voxel._pending_draw)
        voxel.draw()
        from PIL import ImageColor
        from pixel_studio.theme import ACCENT
        self.assertIn(ImageColor.getrgb(ACCENT), voxel._scene_cache[1].getdata())

    def test_fixed_bounds_draw_partial_edges_when_camera_is_inside(self):
        from unittest.mock import Mock

        self.app._create_project('3D', 'fixed', (4, 4, 4))
        self.app.update()
        voxel = self.app.active_voxel
        painter = Mock()
        projected = []
        def project(point):
            projected.append(point)
            return point[1], point[2]
        voxel.draw_canvas_bounds(painter, project, (1, 1, 1), (1, 0, 0))
        self.assertEqual(painter.line.call_count, 8)
        self.assertTrue(all(x <= 0.9 + 1e-9 for x, _, _ in projected))
        self.assertTrue(any(abs(x - 0.9) < 1e-9 for x, _, _ in projected))


if __name__ == '__main__':
    unittest.main()
