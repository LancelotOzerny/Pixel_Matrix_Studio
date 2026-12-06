"""Welcome page and project browser."""

import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk

from PIL import Image, ImageTk

from pixel_studio.core.localization import tr
from pixel_studio.ui import theme
from pixel_studio.ui.panels.palette import Tooltip
from pixel_studio.ui.panels.tools import load_tool_icon
from .start_art import welcome_art


class StartPage(ttk.Frame):
    NAV_ICONS = {'home': 'home.png', 'projects': 'list.png',
                 'favorites': 'star.png', 'recent': 'recent.png'}

    def __init__(self, master, catalog, create_2d, create_3d, open_dialog, open_path, icon_dir):
        super().__init__(master)
        self.catalog = catalog
        self.open_path = open_path
        self.icon_dir = icon_dir
        self.section = 'home'
        self.columns = 0
        self.query = tk.StringVar(master=self)
        sidebar = ttk.Frame(self, width=170, style='Panel.TFrame', padding=(12, 14))
        sidebar.pack(side='left', fill='y')
        sidebar.pack_propagate(False)
        self.bind('<Configure>', lambda event: sidebar.configure(width=max(170, min(270, event.width // 6))))
        self.brand = ttk.Label(sidebar, text='◆  Pixel Matrix\n     Studio', style='Title.TLabel')
        self.brand.pack(anchor='w', pady=(3, 18))
        self.nav = {}
        for section in self.NAV_ICONS:
            button = ttk.Button(sidebar, compound='left', command=lambda section=section: self._select(section))
            button.pack(fill='x', pady=2)
            self.nav[section] = button
        ttk.Separator(self, orient='vertical', style='Start.TSeparator').pack(side='left', fill='y')

        self.canvas = tk.Canvas(self, bg=theme.BG, highlightthickness=0, yscrollincrement=24)
        scroll = ttk.Scrollbar(self, orient='vertical', command=self.canvas.yview)
        scroll.pack(side='right', fill='y')
        self.canvas.configure(yscrollcommand=scroll.set)
        self.canvas.pack(fill='both', expand=True)
        content = ttk.Frame(self.canvas, padding=(22, 16))
        self.content_id = self.canvas.create_window(0, 0, anchor='nw', window=content)
        content.bind('<Configure>', self._update_scroll_region)
        self.canvas.bind('<Configure>', self._resize)
        master.bind('<MouseWheel>', self._wheel, add='+')
        for event in ('<Button-4>', '<Button-5>'):
            master.bind(event, self._wheel, add='+')

        self.hero = ttk.Frame(content)
        self.hero.columnconfigure(0, weight=1)
        self.hero_title = ttk.Label(self.hero, style='StartTitle.TLabel', justify='left')
        self.hero_title.grid(row=0, column=0, sticky='sw', pady=(8, 4))
        self.subtitle = ttk.Label(self.hero, style='Muted.TLabel', justify='left')
        self.subtitle.grid(row=1, column=0, sticky='nw')
        actions = ttk.Frame(self.hero)
        actions.grid(row=2, column=0, sticky='sw', pady=(18, 12))
        self.new_button = ttk.Menubutton(actions, style='StartAccent.TMenubutton', direction='below')
        self.new_button.pack(side='left', padx=(0, 10))
        self.new_menu = tk.Menu(self.new_button, tearoff=False)
        self.new_menu.add_command(label='2D', command=create_2d)
        self.new_menu.add_command(label='3D', command=create_3d)
        self.new_button.configure(menu=self.new_menu)
        self.open_button = ttk.Button(actions, command=open_dialog, style='StartAction.TButton')
        self.open_button.pack(side='left')
        artwork = welcome_art()
        self.art_image = ImageTk.PhotoImage(artwork, master=self)
        self.small_art_image = ImageTk.PhotoImage(
            artwork.resize((238, 119), Image.Resampling.NEAREST), master=self)
        self.art = ttk.Label(self.hero, image=self.art_image)
        self.art.grid(row=0, column=1, rowspan=3, padx=(12, 0))
        ttk.Separator(self.hero, style='Start.TSeparator').grid(
            row=3, column=0, columnspan=2, sticky='ew', pady=(6, 12))

        toolbar = ttk.Frame(content)
        toolbar.pack(fill='x', pady=(0, 12))
        self.heading = ttk.Label(toolbar, style='Section.TLabel')
        self.heading.grid(row=0, column=0, sticky='w')
        toolbar.columnconfigure(0, weight=1)
        self.filters = ttk.Frame(toolbar)
        self.filters.grid(row=0, column=1, sticky='e')
        self.search_label = ttk.Label(self.filters)
        self.search_label.pack(side='left', padx=(0, 6))
        search = ttk.Entry(self.filters, textvariable=self.query, width=14, style='Start.TEntry')
        search.pack(side='left', padx=(0, 8))
        search.bind('<Escape>', lambda event: self.query.set(''))
        self.query.trace_add('write', lambda *_: self.refresh_projects(reset_scroll=True))
        self.sort = ttk.Combobox(self.filters, state='readonly', width=16, style='Start.TCombobox')
        self.sort.pack(side='left', padx=(0, 8))
        self.sort.bind('<<ComboboxSelected>>', self._sort_changed)
        self.views = {}
        self.view_tips = {}
        for view, icon in (('tiles', '▦'), ('list', '☰')):
            button = ttk.Button(self.filters, text=icon, width=2,
                                command=lambda view=view: self._set_view(view))
            button.pack(side='left', padx=(0, 2))
            self.views[view] = button
            self.view_tips[view] = Tooltip(button, tr(f'home.{view}'))
        self.cards = ttk.Frame(content)
        self.cards.pack(fill='x')
        self.refresh_theme()
        self.refresh_text()

    def refresh_theme(self):
        self.nav_images = {}
        for section, filename in self.NAV_ICONS.items():
            path = self.icon_dir / filename
            normal = load_tool_icon(path, 16, master=self)
            selected = load_tool_icon(path, 16, active=True, master=self)
            self.nav_images[section] = (normal, selected)
            self.nav[section].configure(image=(normal, 'selected', selected))
        star_path = self.icon_dir / self.NAV_ICONS['favorites']
        self.star = self.nav_images['favorites'][0]
        self.favorite_star = load_tool_icon(star_path, 16, tint=theme.FAVORITE_STAR, master=self)
        self.refresh_projects()

    def refresh_text(self):
        for section, button in self.nav.items():
            button.configure(text='  ' + tr(f'home.{section}'))
        self.hero_title.configure(text=tr('home.welcome'))
        self.subtitle.configure(text=tr('home.subtitle'))
        self.open_button.configure(text=tr('menu.open'))
        self.new_button.configure(text=tr('home.create'))
        self.search_label.configure(text=tr('home.search'))
        self.sort.configure(values=[tr(f'home.{key}') for key in self.catalog.SORT_ORDERS])
        self.sort.current(self.catalog.SORT_ORDERS.index(self.catalog.sort))
        for view, tooltip in self.view_tips.items():
            tooltip.text = tr(f'home.{view}')
        self._select(self.section)

    def _select(self, section):
        self.section = section
        for key, button in self.nav.items():
            button.configure(style='Selected.StartNav.TButton' if key == section else 'StartNav.TButton')
            button.state(('selected',) if key == section else ('!selected',))
        if section == 'home':
            self.hero.pack(fill='x', before=self.heading.master)
        else:
            self.hero.pack_forget()
        self.heading.configure(text=tr('home.recent_heading' if section in ('home', 'recent')
                                       else f'home.{section}'))
        self.refresh_projects(reset_scroll=True)

    def _resize(self, event):
        width = event.width
        self.canvas.itemconfigure(self.content_id, width=width)
        if width >= 730:
            artwork = self.art_image if width >= 980 else self.small_art_image
            self.art.configure(image=artwork)
            self.art.grid()
            art_width = artwork.width() + 12
        else:
            self.art.grid_remove()
            art_width = 0
        wrap = max(1, width - art_width - 44)
        self.hero_title.configure(wraplength=wrap)
        self.subtitle.configure(wraplength=wrap)
        self.filters.grid(row=int(width < 780), column=int(width >= 780),
                          sticky='w' if width < 780 else 'e', pady=(6 if width < 780 else 0, 0))
        if self._column_count() != self.columns:
            self.refresh_projects()

    def _column_count(self):
        if self.catalog.view == 'list':
            return 1
        return max(1, (self.canvas.winfo_width() - 44) // 218)

    def _update_scroll_region(self, event):
        self.canvas.configure(scrollregion=self.canvas.bbox(self.content_id))

    def _wheel(self, event):
        if not str(event.widget).startswith(str(self.canvas) + '.') and event.widget != self.canvas:
            return
        steps = -int(event.delta / 120) if event.delta else (-1 if event.num == 4 else 1)
        self.canvas.yview_scroll(steps * 2, 'units')
        return 'break'

    def _save_preferences(self):
        try:
            self.catalog.save()
        except OSError as exc:
            messagebox.showwarning(tr('home.catalog_error'), str(exc), parent=self)
        self.refresh_projects(reset_scroll=True)

    def _sort_changed(self, event):
        self.catalog.sort = self.catalog.SORT_ORDERS[self.sort.current()]
        self._save_preferences()

    def _set_view(self, view):
        self.catalog.view = view
        self._save_preferences()

    def _favorite(self, entry):
        try:
            self.catalog.toggle_favorite(entry)
        except OSError as exc:
            messagebox.showwarning(tr('home.catalog_error'), str(exc), parent=self)
        self.refresh_projects()

    def refresh_projects(self, reset_scroll=False):
        for child in self.cards.winfo_children():
            child.destroy()
        for column in range(self.columns):
            self.cards.columnconfigure(column, weight=0, uniform='')
        self.columns = self._column_count()
        for view, button in self.views.items():
            button.configure(style='Accent.TButton' if view == self.catalog.view else 'TButton')
        for column in range(self.columns):
            self.cards.columnconfigure(column, weight=1, uniform='cards')
        projects = self.catalog.projects(self.section, self.query.get())
        if not projects:
            ttk.Label(self.cards, text=tr('home.no_results' if self.query.get().strip() else 'home.empty'),
                      style='Muted.TLabel', wraplength=350).grid(sticky='w', columnspan=self.columns, pady=12)
        for index, entry in enumerate(projects):
            row, column = divmod(index, self.columns)
            self._make_card(entry).grid(row=row, column=column, sticky='nsew', padx=4, pady=5)
        if reset_scroll:
            self.canvas.yview_moveto(0)

    def _make_card(self, entry):
        compact = self.catalog.view == 'list'
        card = ttk.Frame(self.cards, style='Card.TFrame', padding=7)
        preview = ttk.Frame(card, style='StartPreview.TFrame')
        preview.grid(row=0, column=0, columnspan=1 if compact else 2, sticky='ew')
        # A fixed preview height keeps empty and transparent projects aligned with full thumbnails.
        width, height = (66, 44) if compact else (176, 120)
        image = self.catalog.preview(entry)
        if image is None:
            image = Image.new('RGBA', (width, height))
        image.thumbnail((width, height), Image.Resampling.NEAREST)
        padded = Image.new('RGBA', (width, height))
        padded.paste(image, ((width - image.width) // 2, (height - image.height) // 2))
        thumbnail = ImageTk.PhotoImage(padded, master=self)
        picture = ttk.Label(preview, image=thumbnail, style='StartPreview.TLabel', anchor='center')
        picture.image = thumbnail
        picture.pack(fill='x')
        badge = ttk.Label(preview, text=entry.kind, style='StartBadge.TLabel')
        badge.place(x=0, y=0)

        info = ttk.Frame(card, style='Card.TFrame', borderwidth=0)
        info.grid(row=int(not compact), column=int(compact), sticky='ew', padx=(8 if compact else 0, 0))
        card.columnconfigure(int(compact), weight=1)
        title = ttk.Label(info, text=entry.name, style='CardTitle.TLabel', width=18, anchor='w')
        title.pack(fill='x')
        date = (datetime.fromisoformat(entry.opened).astimezone().strftime('%d.%m.%Y  %H:%M')
                if entry.opened else tr('home.unknown_date'))
        date_label = ttk.Label(info, text=date, style='StartDate.TLabel')
        date_label.pack(anchor='w')
        favorite = ttk.Button(card, image=self.favorite_star if entry.favorite else self.star,
                              style='Card.StartStar.TButton' if compact else 'StartStar.TButton',
                              command=lambda: self._favorite(entry))
        if compact:
            favorite.grid(row=0, column=2, sticky='e')
        else:
            favorite.place(relx=1, x=-8, y=8, anchor='ne')
        for widget in (card, preview, picture, badge, info, title, date_label):
            widget.configure(cursor='hand2')
            widget.bind('<Button-1>', lambda event: self.open_path(entry.path))
        card.configure(takefocus=True)
        card.bind('<Return>', lambda event: self.open_path(entry.path))
        return card
