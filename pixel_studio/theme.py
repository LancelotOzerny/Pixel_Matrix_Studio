"""Visual-only dark adventure theme for the existing Tk/ttk controls."""
from tkinter import ttk

BG = '#171923'
PANEL = '#20222e'
RAISED = '#292b39'
HOVER = '#393747'
ACCENT = '#b87c39'
ACCENT_HOVER = '#d49b51'
TEXT = '#eee8dc'
MUTED = '#ada9a5'
BORDER = '#45404a'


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
    style.configure('Status.TLabel', background=PANEL, foreground=MUTED, padding=(12, 7))
    style.configure('Title.TLabel', background=PANEL, foreground=TEXT, font=('Segoe UI Semibold', 13))
    style.configure('Section.TLabel', background=BG, foreground=TEXT, font=('Segoe UI Semibold', 17))
    style.configure('TButton', background=RAISED, foreground=TEXT, bordercolor=BORDER,
                    lightcolor=RAISED, darkcolor=RAISED, padding=(12, 8), relief='flat')
    style.map('TButton', background=[('pressed', ACCENT), ('active', HOVER)],
              foreground=[('disabled', MUTED)])
    style.configure('Accent.TButton', background=ACCENT, foreground='#fff6e8',
                    bordercolor=ACCENT, padding=(12, 8))
    style.map('Accent.TButton', background=[('active', ACCENT_HOVER), ('pressed', ACCENT)])
    style.configure('Toolbar.TButton', background=PANEL, bordercolor=PANEL, padding=(10, 6))
    style.map('Toolbar.TButton', background=[('active', HOVER), ('pressed', RAISED)])
    style.configure('TEntry', fieldbackground=RAISED, foreground=TEXT, insertcolor=TEXT,
                    bordercolor=BORDER, padding=5)
    style.configure('TSpinbox', fieldbackground=RAISED, foreground=TEXT, arrowsize=12,
                    bordercolor=BORDER, padding=4)
    style.configure('TLabelframe', background=BG, bordercolor=BORDER, relief='solid')
    style.configure('TLabelframe.Label', background=BG, foreground=ACCENT_HOVER,
                    font=('Segoe UI Semibold', 10))
    style.configure('Studio.TNotebook', background=BG, borderwidth=0, bordercolor=BG,
                    lightcolor=BG, darkcolor=BG, tabmargins=(8, 8, 0, 0))
    style.configure('Studio.TNotebook.Tab', padding=(15, 8), background=RAISED,
                    foreground=MUTED, bordercolor=BORDER, lightcolor=RAISED)
    style.map('Studio.TNotebook.Tab', background=[('selected', ACCENT), ('active', HOVER)],
              foreground=[('selected', '#ffffff'), ('active', TEXT)])
