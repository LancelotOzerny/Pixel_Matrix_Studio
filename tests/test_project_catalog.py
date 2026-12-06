import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from tkinter import ttk
from unittest.mock import Mock, patch

from PIL import Image

from pixel_studio.app import PixelStudioApp
from pixel_studio.projects.catalog import ProjectCatalog
from pixel_studio.projects.previews import scene_preview
from pixel_studio.settings import EditorSettings, SettingsStore
from pixel_studio.ui import theme


ROOT = Path(__file__).resolve().parents[1]
PIXEL = dict(width=2, height=2, palette={'r': '#ff0000'}, pixels=['rr', 'rr'])
VOXEL = dict(mode='voxel', size=[1, 1, 1], palette={'b': '#0000ff'},
             layers=[dict(z=0, pixels=['b'])])


class ProjectCatalogTests(unittest.TestCase):
    def test_previews_and_preferences_survive_restart(self):
        with TemporaryDirectory(dir=ROOT) as directory:
            root = Path(directory)
            path = root / 'Плитка.json'
            path.touch()
            catalog = ProjectCatalog(root / 'projects.json')
            render = Mock(return_value=Image.new('RGBA', (2, 2), 'red'))
            catalog.record(path, '2D', render, opened=True)
            catalog.record(path, '2D', render, opened=True)
            render.assert_called_once()
            entry, = catalog.projects('projects', 'ПЛИТКА')
            catalog.toggle_favorite(entry)
            catalog.view = 'list'
            catalog.sort = 'name'
            catalog.save()

            restored = ProjectCatalog(catalog.path)
            self.assertEqual((restored.view, restored.sort), ('list', 'name'))
            favorite, = restored.projects('favorites')
            self.assertIsNotNone(favorite.opened)
            self.assertEqual(restored.preview(favorite).getpixel((0, 0)), (255, 0, 0, 255))
            render.return_value = Image.new('RGBA', (2, 2), 'blue')
            restored.record(path, '2D', render, saved=True)
            updated, = restored.projects('favorites')
            self.assertEqual(updated.opened, favorite.opened)
            self.assertEqual(restored.preview(updated).getpixel((0, 0)), (0, 0, 255, 255))
            path.unlink()
            self.assertIsNone(restored.preview(updated))

    def test_scene_preview_respects_nested_group_visibility(self):
        objects = [dict(model=VOXEL, group=1, offset=[-3, 5, 0])]
        scene = dict(VOXEL, scene_objects=objects, group_parents=[None, 0],
                     group_visibility=[False, True])
        self.assertIsNone(scene_preview(scene).getbbox())
        scene['group_visibility'][0] = True
        self.assertEqual(scene_preview(scene).tobytes(), scene_preview(VOXEL).tobytes())


class StartPageTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(dir=ROOT)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.store = SettingsStore(self.root / 'settings.json')
        self.pixel = self.root / 'Плитка.json'
        self.voxel = self.root / 'Модель.json'
        for path, data in ((self.pixel, PIXEL), (self.voxel, VOXEL)):
            path.write_text(json.dumps(data), encoding='utf-8')
        self.store.save(EditorSettings(recent_files=(str(self.pixel),)))
        with patch('pixel_studio.app.SettingsStore', return_value=self.store):
            self.app = PixelStudioApp()
        self.addCleanup(self.app.destroy)
        self.app.update()
        self.page = self.app.start_page

    def test_start_navigation_search_resize_and_theme(self):
        screen_width, screen_height = self.app.winfo_screenwidth(), self.app.winfo_screenheight()
        width = self.app.winfo_width()
        height = self.app.winfo_height()
        self.assertEqual(width, max(650, int(min(1440, int(screen_width * .94)) * .8)))
        self.assertEqual(height, max(400, int(min(880, int(screen_height * .88)) * .8)))
        self.assertTrue(self.app.geometry().endswith(
            f'+{max(0, (screen_width - width) // 2)}+{max(0, (screen_height - height) // 2)}'))
        self.assertTrue(self.page.winfo_ismapped())
        self.assertFalse(self.app.editor_frame.winfo_ismapped())
        self.assertFalse(self.app.header.winfo_ismapped())
        self.assertTrue(all(button.cget('image') for button in self.page.nav.values()))
        self.assertTrue(self.page.nav['home'].instate(('selected',)))
        self.assertEqual(len(self.page.cards.winfo_children()), 1)
        self.page.query.set('unknown')
        self.assertFalse(self.app.project_catalog.projects('home', self.page.query.get()))
        self.page.query.set('')
        self.app.geometry('650x400')
        self.app.update()
        self.assertEqual(self.page.columns, 1)
        self.assertTrue(self.page.new_button.winfo_ismapped())
        card, = self.page.cards.winfo_children()
        favorite = next(child for child in card.winfo_children() if child.winfo_class() == 'TButton')
        self.assertTrue(favorite.cget('image'))
        favorite.invoke()
        card, = self.page.cards.winfo_children()
        favorite = next(child for child in card.winfo_children() if child.winfo_class() == 'TButton')
        image, = favorite.cget('image')
        self.assertEqual(self.app.tk.call(image, 'get', 8, 8), (255, 207, 72))
        self.assertTrue(self.app.tk.call(image, 'transparency', 'get', 0, 0))
        style = ttk.Style(self.app)
        for star_style in ('StartStar.TButton', 'Card.StartStar.TButton'):
            self.assertEqual(style.lookup(star_style, 'background', ('active',)),
                             style.lookup(star_style, 'background'))
        self.page.sort.current(2)
        self.page.sort.event_generate('<<ComboboxSelected>>')
        self.page.views['list'].invoke()
        self.page.nav['favorites'].invoke()
        self.assertEqual(self.page.section, 'favorites')
        self.assertTrue(self.page.nav['favorites'].instate(('selected',)))
        self.assertFalse(self.page.nav['home'].instate(('selected',)))
        self.app.change_theme('light')
        self.app.update()
        self.assertEqual(self.page.canvas.cget('background'), theme.LIGHT['BG'])
        restored = ProjectCatalog(self.app.project_catalog.path)
        self.assertEqual((restored.view, restored.sort), ('list', 'name'))
        self.assertEqual([entry.path for entry in restored.projects('favorites')], [str(self.pixel)])

    def test_open_old_projects_save_previews_and_return_after_last_tab(self):
        catalog = self.app.project_catalog
        self.page.cards.winfo_children()[0].event_generate('<Button-1>')
        self.app.update()
        self.assertTrue(self.app.editor_frame.winfo_ismapped())
        self.assertTrue(self.app.header.winfo_ismapped())
        self.assertFalse(self.page.winfo_ismapped())
        pixel_tab = self.app.notebook.select()
        pixel_entry, = catalog.projects('projects')
        pixel_before = catalog.preview(pixel_entry).tobytes()
        self.app.viewport.editor.replace_color((255, 0, 0, 255), (0, 255, 0, 255))
        self.assertTrue(self.app.save_file())
        self.assertNotEqual(catalog.preview(catalog.projects('projects')[0]).tobytes(), pixel_before)

        self.app.open_file(self.voxel)
        self.app.update()
        voxel_entry = next(entry for entry in catalog.projects('projects') if entry.kind == '3D')
        voxel_before = catalog.preview(voxel_entry).tobytes()
        self.app.active_voxel.set_text(dict(VOXEL, palette={'b': '#ff0000'}))
        self.assertTrue(self.app.save_file())
        self.app.close_tab(pixel_tab)
        self.assertFalse(self.page.winfo_ismapped())
        self.app.close_tab()
        self.app.update()
        self.assertTrue(self.page.winfo_ismapped())
        self.assertFalse(self.app.header.winfo_ismapped())
        voxel_entry = next(entry for entry in catalog.projects('projects') if entry.kind == '3D')
        self.assertNotEqual(catalog.preview(voxel_entry).tobytes(), voxel_before)
        self.assertEqual(len(self.page.cards.winfo_children()), 2)


    def test_favorite_updates_only_target_card_without_preview_reload(self):
        catalog = self.app.project_catalog
        catalog.record(self.voxel, '3D', lambda: Image.new('RGBA', (2, 2), 'blue'), opened=True)
        self.page.refresh_projects()
        self.app.update()
        cards = tuple(self.page.cards.winfo_children())
        self.assertEqual(len(cards), 2)
        button = next(child for child in cards[0].winfo_children() if child.winfo_class() == 'TButton')
        with patch.object(catalog, 'preview', wraps=catalog.preview) as preview:
            button.invoke()
            self.assertEqual(tuple(self.page.cards.winfo_children()), cards)
            self.assertEqual(len(catalog.projects('favorites')), 1)
            button.invoke()
            self.assertEqual(tuple(self.page.cards.winfo_children()), cards)
            self.assertEqual(len(catalog.projects('favorites')), 0)
            preview.assert_not_called()
        for entry in catalog.projects('projects'):
            catalog.toggle_favorite(entry)
        self.page.nav['favorites'].invoke()
        cards = tuple(self.page.cards.winfo_children())
        button = next(child for child in cards[0].winfo_children() if child.winfo_class() == 'TButton')
        with patch.object(catalog, 'preview', wraps=catalog.preview) as preview:
            button.invoke()
            self.assertEqual(tuple(self.page.cards.winfo_children()), cards[1:])
            self.assertEqual(cards[1].grid_info()['row'], 0)
            self.assertEqual(cards[1].grid_info()['column'], 0)
            preview.assert_not_called()

    def test_hero_separator_padding(self):
        self.assertEqual(int(self.page.hero_separator.pack_info()['pady']), 25)


    def test_editor_window_size_restored_after_return_to_start_page(self):
        self.app.geometry('720x480')
        self.app.update()
        self.app.open_file(self.pixel)
        self.app.update()
        self.app.geometry('920x640')
        self.app.update()
        self.app.close_tab()
        self.app.update()
        self.assertEqual((self.app.winfo_width(), self.app.winfo_height()), (720, 480))
        self.assertEqual(self.store.load().editor_window_size, (920, 640))
        self.app.geometry('760x500')
        self.app.update()
        self.app._create_document(16, 16)
        self.app.update()
        self.assertEqual((self.app.winfo_width(), self.app.winfo_height()), (920, 640))

    def test_saved_editor_window_size_used_on_open(self):
        from dataclasses import replace
        self.app.settings = replace(self.app.settings, editor_window_size=(900, 600))
        self.store.save(self.app.settings)
        self.app.open_file(self.voxel)
        self.app.update()
        self.assertEqual((self.app.winfo_width(), self.app.winfo_height()), (900, 600))
