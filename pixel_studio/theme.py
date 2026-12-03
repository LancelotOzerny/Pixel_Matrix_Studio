"""Dark theme for the studio's Tk and ttk controls."""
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


def apply_theme(root):
    root.configure(bg=BG)
    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('.', font=('Segoe UI', 10), background=BG, foreground=TEXT)
    style.configure('TFrame', background=BG)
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
    style.configure('Toolbar.TButton', background=PANEL, bordercolor=PANEL,
                    lightcolor=PANEL, darkcolor=PANEL, padding=(5, 3))
    style.map('Toolbar.TButton', background=[('active', HOVER), ('pressed', RAISED)])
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
