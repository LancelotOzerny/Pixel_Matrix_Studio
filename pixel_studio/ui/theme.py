"""Shared dark and light interface themes."""
import sys
import tkinter as tk
from tkinter import ttk

BG = '#161820'
PANEL = '#1e212b'
RAISED = '#272a35'
HOVER = '#333744'
ACCENT = '#a85e18'
ACCENT_HOVER = '#ff981f'
TEXT = '#f1f2f6'
MUTED = '#aaafbc'
BORDER = '#3a3e4b'
VIEW_BG = '#1b1e27'
FAVORITE_STAR = '#ffcf48'

DARK = {name: globals()[name] for name in
        ('BG', 'PANEL', 'RAISED', 'HOVER', 'ACCENT', 'ACCENT_HOVER',
         'TEXT', 'MUTED', 'BORDER', 'VIEW_BG')}
LIGHT = dict(zip(DARK, ('#f2f4f8', '#e4e8ef', '#ffffff', '#d6dce7',
                       '#a85e18', '#c46b16', '#202735', '#536071',
                       '#b9c3d1', '#eef1f6')))
THEMES = {'dark': DARK, 'light': LIGHT}
CURRENT = 'dark'


def _walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from _walk(child)


def _recolor_native(root, old, new):
    # Only update chrome options matching known tokens. Pixel colors,
    # user-defined grid/background values and project data are not changed.
    mapping = {old[key]: new[key] for key in old}
    for widget in _walk(root):
        if getattr(widget, '_preserve_theme_colors', False):
            continue
        for option in ('background', 'foreground', 'highlightbackground',
                       'highlightcolor', 'activebackground', 'activeforeground',
                       'selectbackground', 'selectforeground', 'insertbackground',
                       'disabledforeground'):
            try:
                value = str(widget.cget(option))
                if value in mapping:
                    widget.configure(**{option: mapping[value]})
            except (tk.TclError, KeyError):
                pass
        if isinstance(widget, tk.Menu):
            end = widget.index('end')
            for index in range((end if end is not None else -1)+1):
                for option in ('background', 'foreground', 'activebackground', 'activeforeground'):
                    try:
                        value = str(widget.entrycget(index, option))
                        if value in mapping:
                            widget.entryconfigure(index, **{option: mapping[value]})
                    except tk.TclError:
                        pass


def apply_theme(root, name=None):
    global CURRENT
    name = CURRENT if name is None else name
    if name not in THEMES:
        raise ValueError('Unknown theme')
    old, new = THEMES[CURRENT], THEMES[name]
    # Legacy modules import constants directly. Refresh only bindings that
    # still refer to the prior theme tokens, so future widgets use new colors.
    for module_name, module in tuple(sys.modules.items()):
        if module_name.startswith('pixel_studio.') and module is not None:
            namespace = vars(module)
            for key, value in new.items():
                if key in namespace and namespace[key] == old[key]:
                    namespace[key] = value
    globals().update(new)
    CURRENT = name
    _recolor_native(root, old, new)
    root.option_add('*Menu.background', RAISED)
    root.option_add('*Menu.foreground', TEXT)
    root.option_add('*Listbox.background', RAISED)
    root.option_add('*Listbox.foreground', TEXT)
    root.option_add('*Listbox.selectBackground', ACCENT)
    root.option_add('*Listbox.selectForeground', '#ffffff')
    root.option_add('*Toplevel.background', BG)

    root.configure(bg=BG)
    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('.', font=('Segoe UI', 10), background=BG, foreground=TEXT)
    style.configure('TFrame', background=BG)
    style.configure('Treeview', background=RAISED, fieldbackground=RAISED, foreground=TEXT, bordercolor=BORDER)
    style.map('Treeview', background=[('selected', ACCENT)], foreground=[('selected', '#ffffff')])
    style.configure('Treeview.Heading', background=PANEL, foreground=TEXT)
    style.configure('Panel.TFrame', background=PANEL)
    style.configure('Header.TFrame', background=PANEL)
    style.configure('TLabel', background=BG, foreground=TEXT)
    style.configure('Muted.TLabel', background=BG, foreground=MUTED)
    style.configure('Status.TLabel', background=PANEL, foreground=TEXT, padding=(12, 8))
    style.configure('Card.TFrame', background=VIEW_BG, borderwidth=1, relief='solid',
                    bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER)
    style.configure('Card.TLabel', background=VIEW_BG, foreground=TEXT)
    style.configure('CardTitle.TLabel', background=VIEW_BG, foreground=TEXT,
                    font=('Segoe UI Semibold', 11))
    style.configure('Title.TLabel', background=PANEL, foreground=TEXT, font=('Segoe UI Semibold', 13))
    style.configure('Section.TLabel', background=BG, foreground=TEXT, font=('Segoe UI Semibold', 17))
    style.configure('TButton', background=RAISED, foreground=TEXT, bordercolor=BORDER,
                    lightcolor=BORDER, darkcolor=BORDER, padding=(11, 6), relief='solid',
                    borderwidth=1)
    style.map('TButton', background=[('pressed', ACCENT), ('active', HOVER)],
              foreground=[('disabled', '#737987')])
    style.configure('Accent.TButton', background=ACCENT, foreground='#fff6e8',
                    bordercolor=ACCENT, padding=(12, 8))
    style.map('Accent.TButton', background=[('active', ACCENT_HOVER), ('pressed', ACCENT)])
    style.configure('StartTitle.TLabel', font=('Segoe UI Semibold', 21))
    style.configure('Start.TSeparator', background=BORDER)
    for widget in ('TEntry', 'TCombobox'):
        style.configure(f'Start.{widget}', lightcolor=BORDER, darkcolor=BORDER)
    style.configure('StartDate.TLabel', background=VIEW_BG, foreground=MUTED)
    style.configure('StartPreview.TFrame', background=RAISED)
    style.configure('StartPreview.TLabel', background=RAISED)
    style.configure('StartBadge.TLabel', background=ACCENT, foreground='#ffffff',
                    font=('Segoe UI Semibold', 9), padding=(6, 2))
    style.configure('StartNav.TButton', anchor='w', background=PANEL, bordercolor=PANEL,
                    lightcolor=PANEL, darkcolor=PANEL, padding=(9, 8))
    style.configure('Selected.StartNav.TButton', background=ACCENT, foreground='#ffffff',
                    bordercolor=ACCENT, lightcolor=ACCENT, darkcolor=ACCENT)
    style.configure('StartAction.TButton', font=('Segoe UI Semibold', 11), padding=(15, 9))
    style.configure('StartAccent.TMenubutton', background=ACCENT, foreground='#ffffff',
                    arrowcolor='#ffffff', bordercolor=ACCENT, lightcolor=ACCENT, darkcolor=ACCENT,
                    font=('Segoe UI Semibold', 11), padding=(15, 9))
    style.map('StartAccent.TMenubutton', background=[('active', ACCENT_HOVER)])
    for star_style, background in (('StartStar.TButton', RAISED), ('Card.StartStar.TButton', VIEW_BG)):
        style.configure(star_style, background=background, bordercolor=background,
                        lightcolor=background, darkcolor=background, padding=(4, 3), borderwidth=0)
        style.map(star_style, background=[('active', background), ('pressed', background)])
    style.configure('Toolbar.TButton', background=PANEL, bordercolor=PANEL,
                    lightcolor=PANEL, darkcolor=PANEL, padding=(5, 3))
    style.map('Toolbar.TButton', background=[('active', HOVER), ('pressed', RAISED)])
    style.configure('ToolOption.TButton', padding=(4, 2))
    style.configure('Selected.ToolOption.TButton', background=ACCENT, foreground='#ffffff',
                    bordercolor=ACCENT, lightcolor=ACCENT, darkcolor=ACCENT, padding=(4, 2))
    style.map('Selected.ToolOption.TButton', background=[('active', ACCENT_HOVER), ('pressed', ACCENT)])
    style.configure('Inspector.TButton', background=RAISED, padding=(7, 6))
    style.configure('Selected.Inspector.TButton', background=PANEL, bordercolor=ACCENT_HOVER,
                    lightcolor=ACCENT_HOVER, darkcolor=ACCENT_HOVER, padding=(7, 6))
    for name, background in (('TCheckbutton', BG), ('Card.TCheckbutton', VIEW_BG)):
        style.configure(name, background=background, indicatorbackground=RAISED,
                        indicatorforeground=TEXT, bordercolor=BORDER)
        style.map(name, background=[('active', background)],
                  indicatorbackground=[('selected', ACCENT_HOVER), ('active', HOVER)])
    style.configure('TCombobox', fieldbackground=RAISED, bordercolor=BORDER,
                    arrowcolor=TEXT, foreground=TEXT, padding=4)
    style.map('TCombobox', fieldbackground=[('readonly', RAISED)],
              selectbackground=[('readonly', RAISED)], selectforeground=[('readonly', TEXT)])
    style.configure('Horizontal.TScale', background=TEXT, troughcolor=BORDER,
                    bordercolor=PANEL, lightcolor=TEXT, darkcolor=TEXT,
                    sliderlength=12, sliderthickness=12, gripcount=0, borderwidth=0)
    style.configure('Vertical.TScrollbar', background=HOVER, troughcolor=VIEW_BG,
                    lightcolor=HOVER, darkcolor=HOVER, bordercolor=VIEW_BG,
                    arrowcolor=MUTED, arrowsize=11, gripcount=0)
    style.configure('TEntry', fieldbackground=RAISED, foreground=TEXT, insertcolor=TEXT,
                    bordercolor=BORDER, padding=5)
    style.configure('TSpinbox', fieldbackground=RAISED, foreground=TEXT, arrowsize=12,
                    bordercolor=BORDER, padding=4)
    style.configure('ProjectChoice.TButton', padding=(12, 9), lightcolor=BORDER,
                    darkcolor=BORDER, anchor='center')
    style.configure('Selected.ProjectChoice.TButton', background=ACCENT, foreground='#ffffff',
                    bordercolor=ACCENT, lightcolor=ACCENT, darkcolor=ACCENT)
    style.map('Selected.ProjectChoice.TButton', background=[('pressed', ACCENT), ('active', ACCENT)])
    style.configure('Project.TSpinbox', fieldbackground=RAISED, background=RAISED,
                    bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER,
                    arrowcolor=TEXT, insertcolor=TEXT, padding=6)
    style.map('Project.TSpinbox',
              fieldbackground=[('disabled', PANEL)],
              background=[('disabled', PANEL)],
              foreground=[('disabled', MUTED)],
              arrowcolor=[('disabled', MUTED)],
              bordercolor=[('disabled', BORDER), ('focus', ACCENT_HOVER)],
              lightcolor=[('disabled', BORDER), ('focus', ACCENT_HOVER)],
              darkcolor=[('disabled', BORDER), ('focus', ACCENT_HOVER)])
    style.configure('TLabelframe', background=BG, bordercolor=BORDER, relief='solid')
    style.configure('TLabelframe.Label', background=BG, foreground=ACCENT_HOVER,
                    font=('Segoe UI Semibold', 10))
    style.configure('Studio.TNotebook', background=BG, borderwidth=0, bordercolor=BG,
                    lightcolor=BG, darkcolor=BG, tabmargins=(1, 0, 0, 0))
    style.configure('Studio.TNotebook.Tab', padding=(10, 7), background=RAISED,
                    foreground=MUTED, bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER)
    style.map('Studio.TNotebook.Tab', background=[('selected', ACCENT), ('active', HOVER)],
              bordercolor=[('selected', ACCENT_HOVER)],
              lightcolor=[('selected', ACCENT_HOVER)], darkcolor=[('selected', ACCENT_HOVER)],
              foreground=[('selected', '#ffffff'), ('active', TEXT)])

    for widget in _walk(root):
        refresh = getattr(widget, 'refresh_theme', None)
        if callable(refresh):
            refresh()
