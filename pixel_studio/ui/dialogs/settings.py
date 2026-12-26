import tkinter as tk
import webbrowser
from queue import Empty, Queue
from threading import Event, Thread
import time
import json
import random
from dataclasses import replace
from pixel_studio.editor import Editor, BLACK, SHAPE_TOOLS, TRANSPARENT
from pixel_studio.localization import localization, tr
from pixel_studio.palette import PalettePanel, Tooltip, color_hex
from pixel_studio.tool_panel import FloatingToolPanel, ToolIconButton
from pathlib import Path
import sys
from tkinter import colorchooser, filedialog, messagebox, ttk

from pixel_studio.exporter import save_png
from pixel_studio.file_drop import FileDropTarget
from pixel_studio.model import PixelDocument
from pixel_studio.notebook import ClosableNotebook
from pixel_studio.parser import PixelFormatError, load_document, save_document
from pixel_studio.project_format import project_type
from pixel_studio.library import ResourceLibrary
from pixel_studio.history_panel import HistoryPanel
from pixel_studio.shortcuts import canonical, event_binding, event_key, accepts_editor_shortcuts
from pixel_studio.settings import DEFAULT_HOTKEYS, EditorSettings, SettingsStore
from pixel_studio.settings_form import SettingsFormRenderer
from pixel_studio.ai.client import AgentError
from pixel_studio.ai.chatgpt_auth import USAGE_URL
from pixel_studio.ai.chatgpt_provider import ChatGPTPlanProvider
from pixel_studio.ai.providers import (CHATGPT_PLAN, COPILOT_INSTALL, COPILOT_RUNTIME_INSTALL, MODEL_FIELDS, PROVIDERS,
                                      create_provider, launch_copilot_login)
from pixel_studio.settings_schema import FieldType, all_fields, categories
from pixel_studio.sketch import SKETCH_KEY, SketchImage, SketchPanel
from pixel_studio.viewport import PixelViewport
from pixel_studio.theme import apply_theme, BG, PANEL, RAISED, TEXT, MUTED, ACCENT, ACCENT_HOVER, BORDER


class SettingsMixin:
    def change_theme(self, name):
        if name == self.settings.theme:
            return
        settings = replace(self.settings, theme=name)
        try:
            self.settings_store.save(settings)
        except OSError as exc:
            messagebox.showerror(tr('dialogs.settings_save_error'), str(exc), parent=self)
            return
        self.settings = settings
        apply_theme(self, name)
        self._tab_changed()

    def change_language(self, code: str) -> None:
        selected = localization.set_language(code)
        self.settings = replace(self.settings, language=selected)
        try:
            self.settings_store.save(self.settings)
        except OSError:
            pass
        self.title(tr('app.title'))
        self.header.destroy()
        self._make_menu()
        for tool in self.tool_titles:
            self.tool_titles[tool] = tr(f'tools.{tool}')
        self._update_tooltips()
        self.palette_title.configure(text=tr('palette.title'))
        self.sidebar_drag_handle.configure(text='⠿  ' + tr('palette.title'))
        self.palette_local_handle.configure(text='⠿  ' + tr('palette.title'))
        for panel in self.sketch_panels.values():
            panel.refresh_text()
        for _, viewport in self.tabs.values():
            viewport.canvas.itemconfigure('placeholder', text=tr('viewport.placeholder'))
        self.empty_viewport.canvas.itemconfigure('placeholder', text=tr('viewport.placeholder'))
        self.start_page.refresh_text()
        if self.settings_window is not None and self.settings_window.winfo_exists():
            self._close_settings()
            self.show_settings()
        self._tab_changed()

    def _make_settings_ui(self) -> None:
        self.settings_window: tk.Toplevel | None = None
        self.setting_values: dict[str, tk.Variable] = {}
        self._settings_form_renderer: SettingsFormRenderer | None = None
        self._settings_category_content: ttk.Frame | None = None
        self._settings_content_canvas: tk.Canvas | None = None
        self._settings_category_buttons: dict[str, ttk.Button] = {}
        self._settings_hotkeys: dict[str, tk.StringVar] = {}
        self._chatgpt_busy = False
        self._chatgpt_catalog = []
        self._chatgpt_catalog_account = ''
        self._chatgpt_active_id = ''

    def _update_tooltips(self) -> None:
        for tool, tooltip in self.tool_tooltips.items():
            hotkey = self.settings.hotkeys.get(tool, '')
            tooltip.text = f'{self.tool_titles[tool]} ({hotkey})' if hotkey else self.tool_titles[tool]

    def _setting_value(self, field, index: int):
        value = self.settings.get(field.section_code, field.group_code, field.key)
        return value[index] if field.field_type is FieldType.SIZE else value

    def _create_setting_variables(self, window: tk.Toplevel) -> None:
        self.setting_values = {}
        self._settings_theme = tk.StringVar(master=window, value=self.settings.theme)
        self._settings_ai_key = tk.StringVar(master=window, value=self.ai_api_key)
        self._settings_remember_key = tk.BooleanVar(master=window, value=self.ai_remember_key)
        for field in all_fields():
            for index, key in enumerate(field.keys):
                if key in self.setting_values:
                    continue
                value = self._setting_value(field, index)
                variable_type = tk.BooleanVar if field.field_type is FieldType.BOOLEAN else tk.StringVar
                self.setting_values[key] = variable_type(master=window, value=value)
        self._settings_hotkeys = {
            action: self.setting_values[f'hotkeys.{action}']
            for action in DEFAULT_HOTKEYS
        }
        # Compatibility alias for callers that need the checkbox variable directly.
        self._settings_checkerboard = self.setting_values['checkerboard_background']
        self._settings_form_renderer = SettingsFormRenderer(self.setting_values, self._choose_color)

    def _choose_color(self, key: str) -> None:
        current = self.setting_values[key].get().strip()
        try:
            self.winfo_rgb(current)
        except tk.TclError:
            current = getattr(self.settings, key)
        _, color = colorchooser.askcolor(color=current, parent=self.settings_window or self, title=tr('dialogs.choose_color'))
        if color:
            self.setting_values[key].set(color)

    def show_settings(self, category: str = 'appearance') -> None:
        if self.settings_window is not None and self.settings_window.winfo_exists():
            self._show_settings_category(category)
            self.settings_window.deiconify()
            self.settings_window.lift()
            self.settings_window.focus_force()
            return

        window = tk.Toplevel(self)
        self.settings_window = window
        window.title(tr('settings.title'))
        window.geometry('780x500')
        window.minsize(620, 380)
        window.transient(self)
        window.protocol('WM_DELETE_WINDOW', self._close_settings)
        self._create_setting_variables(window)

        main = ttk.Frame(window)
        main.pack(fill='both', expand=True)
        navigation = ttk.Frame(main, style='Panel.TFrame', width=190)
        navigation.pack(side='left', fill='y')
        navigation.pack_propagate(False)
        ttk.Label(navigation, text=tr('settings.categories'), background=PANEL, foreground=ACCENT_HOVER,
                  font=('Segoe UI Semibold', 11)).pack(anchor='w', padx=14, pady=(16, 8))
        category_scroll = ttk.Scrollbar(navigation, orient='vertical')
        category_scroll.pack(side='right', fill='y', pady=(0, 12))
        category_canvas = tk.Canvas(navigation, bg=PANEL, highlightthickness=0,
                                    yscrollcommand=category_scroll.set)
        category_canvas.pack(fill='both', expand=True, padx=(6, 0), pady=(0, 12))
        category_scroll.configure(command=category_canvas.yview)
        category_list = tk.Frame(category_canvas, bg=PANEL)
        category_list_item = category_canvas.create_window((0, 0), window=category_list, anchor='nw')
        category_list.bind('<Configure>', lambda event: category_canvas.configure(scrollregion=category_canvas.bbox('all')))
        category_canvas.bind('<Configure>', lambda event: category_canvas.itemconfigure(category_list_item, width=event.width))
        category_canvas.bind('<MouseWheel>',
                             lambda event: category_canvas.yview_scroll(-1 if event.delta > 0 else 1, 'units'))
        self._settings_category_buttons = {}
        for schema_category in categories():
            button = ttk.Button(category_list, text=tr(schema_category.title_key), style='Toolbar.TButton',
                                command=lambda key=schema_category.key: self._show_settings_category(key))
            button.pack(fill='x', pady=3)
            self._settings_category_buttons[schema_category.key] = button

        ttk.Separator(main, orient='vertical').pack(side='left', fill='y')
        right = ttk.Frame(main, padding=24)
        right.pack(side='left', fill='both', expand=True)
        content_scroll = ttk.Scrollbar(right, orient='vertical')
        content_scroll.pack(side='right', fill='y')
        content_canvas = tk.Canvas(right, bg=BG, highlightthickness=0,
                                   yscrollcommand=content_scroll.set)
        content_canvas.pack(fill='both', expand=True)
        content_scroll.configure(command=content_canvas.yview)
        settings_content = ttk.Frame(content_canvas)
        content_item = content_canvas.create_window((0, 0), window=settings_content, anchor='nw')
        settings_content.bind('<Configure>',
                              lambda event: content_canvas.configure(scrollregion=content_canvas.bbox('all')))
        content_canvas.bind('<Configure>', lambda event: content_canvas.itemconfigure(content_item, width=event.width))
        self._settings_content_canvas = content_canvas
        content_canvas.bind('<MouseWheel>', self._scroll_settings_content)
        window.bind('<MouseWheel>', self._scroll_settings_content, add='+')
        self._settings_category_content = settings_content
        footer = ttk.Frame(right)
        footer.pack(fill='x', pady=(16, 0))
        ttk.Button(footer, text=tr('settings.cancel'), command=self._close_settings).pack(side='right')
        ttk.Button(footer, text=tr('settings.save'), style='Accent.TButton', command=self.save_settings).pack(side='right', padx=(0, 8))
        self._show_settings_category(category)
        window.update_idletasks()
        self._center_settings_window()

    def _center_settings_window(self) -> None:
        window = self.settings_window
        if window is None or not window.winfo_exists():
            return
        window.update_idletasks()
        target_x = self.winfo_rootx() + (self.winfo_width() - window.winfo_width()) // 2
        target_y = self.winfo_rooty() + (self.winfo_height() - window.winfo_height()) // 2
        frame_x = window.winfo_rootx() - window.winfo_x()
        frame_y = window.winfo_rooty() - window.winfo_y()
        window.geometry(f'+{max(0, target_x - frame_x)}+{max(0, target_y - frame_y)}')

    def _scroll_settings_content(self, event):
        canvas = self._settings_content_canvas
        if canvas is None:
            return None
        if canvas.winfo_rootx() <= event.x_root < canvas.winfo_rootx() + canvas.winfo_width() and \
           canvas.winfo_rooty() <= event.y_root < canvas.winfo_rooty() + canvas.winfo_height():
            canvas.yview_scroll(-1 if event.delta > 0 else 1, 'units')
            return 'break'
        return None

    def _show_settings_category(self, category: str) -> None:
        if self._settings_category_content is None or self._settings_form_renderer is None:
            return
        self._settings_form_renderer.flush_multiline()
        self._settings_form_renderer.multiline_widgets.clear()
        for child in self._settings_category_content.winfo_children():
            child.destroy()
        if self._settings_content_canvas is not None:
            self._settings_content_canvas.yview_moveto(0)
        for name, button in self._settings_category_buttons.items():
            button.configure(style='Accent.TButton' if name == category else 'Toolbar.TButton')
        schema_category = next((item for item in categories() if item.key == category), None)
        if schema_category is None:
            return
        content = self._settings_category_content
        ttk.Label(content, text=tr(schema_category.title_key), style='Section.TLabel').pack(anchor='w', pady=(0, 8))
        if category == 'hotkeys':
            ttk.Label(content, text=tr('settings.hotkeys_hint'), style='Muted.TLabel').pack(anchor='w', pady=(0, 14))
        if category == 'ai':
            connection = ttk.LabelFrame(content, text=tr('ai.connection'), padding=10)
            connection.pack(fill='x', pady=(0, 10))
            provider_variable = self.setting_values['ai_provider']
            if provider_variable.get() not in PROVIDERS:
                provider_variable.set('OpenAI')
            provider_name = provider_variable.get()
            ttk.Label(connection, text=tr('settings.items.ai_provider')).pack(anchor='w')
            provider_choice = ttk.Combobox(connection, textvariable=provider_variable, values=PROVIDERS,
                                          state='readonly')
            provider_choice.pack(fill='x', pady=(3, 8))
            provider_choice.bind('<<ComboboxSelected>>', lambda _event: self._show_settings_category('ai'))
            if provider_name == 'OpenAI':
                ttk.Label(connection, text=tr('ai.api_key')).pack(anchor='w')
                ttk.Entry(connection, show='•', textvariable=self._settings_ai_key).pack(fill='x', pady=4)
                remember = ttk.Checkbutton(connection, text=tr('ai.remember_key'),
                                           variable=self._settings_remember_key)
                remember.pack(anchor='w', pady=4)
                if not self.ai_credentials.available:
                    remember.state(['disabled'])
                    ttk.Label(connection, text=tr('ai.key_unavailable'), wraplength=355,
                              style='Muted.TLabel').pack(anchor='w', pady=3)
                ttk.Label(connection, text=tr('ai.api_hint'), wraplength=355,
                          style='Muted.TLabel').pack(anchor='w', pady=3)
                ttk.Button(connection, text=tr('ai.browser'),
                           command=lambda: webbrowser.open('https://platform.openai.com/api-keys')).pack(fill='x', pady=4)
                ttk.Label(connection, text=tr('ai.browser_hint'), wraplength=355,
                          style='Muted.TLabel').pack(anchor='w')
                ttk.Button(connection, text=tr('ai.billing'),
                           command=lambda: webbrowser.open(
                               'https://platform.openai.com/settings/organization/billing/overview')).pack(fill='x', pady=(5, 0))
            elif provider_name == CHATGPT_PLAN:
                self._render_chatgpt_connection(connection)
            elif provider_name == 'GitHub Copilot':
                ttk.Label(connection, text=tr('ai.github_hint'), wraplength=355,
                          style='Muted.TLabel').pack(fill='x', pady=3)
                sdk = ttk.Entry(connection)
                sdk.insert(0, COPILOT_INSTALL)
                sdk.configure(state='readonly')
                sdk.pack(fill='x', pady=4)
                runtime = ttk.Entry(connection)
                runtime.insert(0, COPILOT_RUNTIME_INSTALL)
                runtime.configure(state='readonly')
                runtime.pack(fill='x', pady=(0, 4))
                login = ttk.Button(connection, text=tr('ai.github_login'))
                login.pack(fill='x', pady=4)
                status = ttk.Label(connection, wraplength=355, style='Muted.TLabel')
                status.pack(fill='x')
                login.configure(command=lambda: self._login_github(login, status))
                ttk.Button(connection, text=tr('ai.github_install'), command=lambda: webbrowser.open(
                    'https://docs.github.com/en/copilot/how-tos/copilot-cli/set-up-copilot-cli/install-copilot-cli'
                )).pack(fill='x', pady=4)
            else:
                ttk.Label(connection, text=tr('settings.items.ai_ollama_url')).pack(anchor='w')
                ttk.Entry(connection, textvariable=self.setting_values['ai_ollama_url']).pack(fill='x', pady=4)
                ttk.Label(connection, text=tr('ai.ollama_hint'), wraplength=355,
                          style='Muted.TLabel').pack(fill='x', pady=3)
                ttk.Button(connection, text=tr('ai.ollama_install'), command=lambda: webbrowser.open(
                    'https://ollama.com/download')).pack(fill='x', pady=4)
        if category == 'appearance':
            theme_group = ttk.LabelFrame(content, text='Тема интерфейса', padding=10)
            theme_group.pack(fill='x', pady=(0, 10))
            for name, label in (('dark', 'Тёмная'), ('light', 'Светлая')):
                ttk.Radiobutton(theme_group, text=label, value=name, variable=self._settings_theme).pack(side='left', padx=8)
        for schema_group in schema_category.groups:
            group = ttk.LabelFrame(content, text=tr(schema_group.title_key), padding=10)
            group.pack(fill='x', pady=(0, 10))
            for field in schema_group.fields:
                if category == 'ai':
                    if field.key in ('ai_provider', 'ai_ollama_url'):
                        continue
                    if field.key in MODEL_FIELDS.values():
                        if field.key == MODEL_FIELDS[provider_name]:
                            self._render_ai_model_setting(group, field, provider_name)
                        continue
                    if field.key == 'ai_max_tokens' and provider_name in ('GitHub Copilot', CHATGPT_PLAN):
                        continue  # The Copilot SDK controls the model output limit.
                self._settings_form_renderer.render(group, field)
        if category == 'ai':
            ttk.Button(content, text=tr('ai.restore'), command=self._restore_ai_prompts).pack(anchor='e')
        return
        if category == 'hotkeys':
            self._show_hotkey_settings(self._settings_category_content)
            return
        if category != 'appearance':
            return
        content = self._settings_category_content
        ttk.Label(content, text=tr('settings.appearance'), style='Section.TLabel').pack(anchor='w', pady=(0, 16))
        image = ttk.LabelFrame(content, text=tr('settings.image'), padding=12)
        image.pack(fill='x', pady=(0, 12))
        self._make_color_setting(image, tr('settings.background'), 'background_color')
        ttk.Checkbutton(image, text=tr('settings.checkerboard'),
                        variable=self._settings_checkerboard).pack(anchor='w', pady=(10, 0))
        grid = ttk.LabelFrame(content, text=tr('settings.grid'), padding=12)
        grid.pack(fill='x')
        size_row = ttk.Frame(grid)
        size_row.pack(fill='x', pady=(0, 8))
        ttk.Label(size_row, text=tr('settings.size')).pack(side='left', padx=(0, 12))
        ttk.Spinbox(size_row, from_=1, to=2147483647, width=8,
                    textvariable=self.setting_values['grid_width']).pack(side='left')
        ttk.Label(size_row, text=' × ').pack(side='left')
        ttk.Spinbox(size_row, from_=1, to=2147483647, width=8,
                    textvariable=self.setting_values['grid_height']).pack(side='left')
        ttk.Label(size_row, text=tr('settings.pixels')).pack(side='left')
        self._make_color_setting(grid, tr('settings.line_color'), 'grid_color')

    def _render_ai_model_setting(self, parent, field, provider_name):
        variable = self.setting_values[field.key]
        ttk.Label(parent, text=tr(field.label_key)).pack(anchor='w')
        values = tuple(self._chatgpt_catalog) if provider_name == CHATGPT_PLAN and self._chatgpt_catalog else (field.default,)
        choice = ttk.Combobox(parent, textvariable=variable, values=values)
        choice.pack(fill='x', pady=(3, 5))
        button = ttk.Button(parent, text=tr('ai.load_models'))
        button.pack(fill='x', pady=(0, 4))
        status = ttk.Label(parent, wraplength=355, style='Muted.TLabel')
        status.pack(fill='x', pady=(0, 3))
        hint = {'OpenAI': 'ai.models_hint', CHATGPT_PLAN: 'ai.chatgpt_models_hint',
                'GitHub Copilot': 'ai.github_models_hint',
                'Ollama': 'ai.provider_models_hint'}[provider_name]
        ttk.Label(parent, text=tr(hint), wraplength=355,
                  style='Muted.TLabel').pack(fill='x', pady=(0, 6))
        if provider_name == 'OpenAI' and variable.get().strip() in ('gpt-5-mini', 'gpt-5-mini-2025-08-07'):
            status.configure(text=tr('ai.model_retired'))
        elif provider_name == 'GitHub Copilot':
            ttk.Label(parent, text=tr('ai.github_auto_hint'), wraplength=355,
                      style='Muted.TLabel').pack(fill='x', pady=(0, 6))
        button.configure(command=lambda: self._load_ai_models(choice, button, status, variable, provider_name))
        if provider_name == CHATGPT_PLAN:
            self._chatgpt_model_choice = choice
            self._chatgpt_model_status = status

    def _render_chatgpt_connection(self, parent):
        ttk.Label(parent, text=tr('ai.chatgpt_hint'), wraplength=355,
                  style='Muted.TLabel').pack(fill='x', pady=(0, 5))
        account = tk.StringVar(master=parent)
        picker = ttk.Combobox(parent, textvariable=account, state='readonly')
        picker.pack(fill='x', pady=4)
        login = ttk.Button(parent, text='Continue with ChatGPT')
        login.pack(fill='x', pady=3)
        new = ttk.Button(parent, text=tr('ai.chatgpt_add_account'))
        new.pack(fill='x', pady=3)
        retry_login = ttk.Button(parent, text=tr('ai.chatgpt_retry'))
        logout = ttk.Button(parent, text=tr('ai.chatgpt_sign_out'))
        logout.pack(fill='x', pady=3)
        ttk.Button(parent, text=tr('ai.chatgpt_usage'), command=lambda: webbrowser.open(USAGE_URL)).pack(fill='x', pady=3)
        status = ttk.Label(parent, wraplength=355, style='Muted.TLabel')
        status.pack(fill='x', pady=3)
        profiles = {}
        selected = {'id': '', 'pending': False, 'plan': False, 'connected': False}

        def refresh(info, text=''):
            profiles.clear()
            active = info['active']
            self._chatgpt_active_id = active
            for index, profile in enumerate(info['profiles'], 1):
                name = profile['email'] or tr('ai.chatgpt_account')
                label = f"{index}. {name}" + ('' if profile['connected'] else ' · ' + tr('ai.chatgpt_disconnected'))
                profiles[label] = profile
            picker.configure(values=tuple(profiles), state='readonly' if profiles else 'disabled')
            label = next((name for name, profile in profiles.items() if profile['id'] == active), '')
            account.set(label)
            current = profiles.get(label, {})
            selected.update(id=active, pending=info['pending'], plan=current.get('plan', False),
                            connected=current.get('connected', False))
            login.configure(state='normal')
            new.configure(state='normal' if profiles or info['pending'] else 'disabled')
            if info['pending'] and active:
                retry_login.pack(fill='x', pady=3, before=logout)
                retry_login.configure(state='normal')
            else:
                retry_login.pack_forget()
            logout.configure(state='normal' if current.get('connected') else 'disabled')
            if current.get('connected') and current.get('plan'):
                message = tr('ai.chatgpt_connected')
            elif current.get('connected'):
                message = tr('ai.chatgpt_permission_missing')
            elif info['pending']:
                message = tr('ai.chatgpt_retry_pending')
            else:
                message = tr('ai.chatgpt_no_login')
            if not info['persistent']:
                message += '\n' + tr('ai.chatgpt_session_only')
            status.configure(text=(text + '\n' if text else '') + message)

        def operation(action, profile_id=''):
            if self._chatgpt_busy:
                status.configure(text=tr('ai.chatgpt_busy'))
                if action == 'info':
                    self.after(250, lambda: operation('info') if parent.winfo_exists() else None)
                return
            self._chatgpt_busy = True
            if action == 'logout':
                panel = getattr(self, 'ai_panel', None)
                if panel is not None and panel.job is not None and panel.job.provider == CHATGPT_PLAN:
                    panel._stop_job(tr('ai.cancelled'))
            results = Queue()
            cancel = Event()
            previous = selected['id']
            consent = selected['connected'] and not selected['plan']
            retry = selected['pending'] and not previous
            for button in (login, new, retry_login, logout):
                button.configure(state='disabled')
            picker.configure(state='disabled')
            status.configure(text=tr('ai.chatgpt_browser_wait' if action in ('login', 'new', 'retry') else 'ai.chatgpt_busy'))

            def work():
                notice = ''
                welcome = False
                catalogue = None
                info = None
                try:
                    if action == 'login':
                        result = self.chatgpt_auth.sign_in(cancel, previous, retry_pending=retry, consent=consent)
                        welcome = result['welcome']
                    elif action == 'new':
                        welcome = self.chatgpt_auth.sign_in(cancel)['welcome']
                    elif action == 'retry':
                        welcome = self.chatgpt_auth.sign_in(cancel, retry_pending=True)['welcome']
                    elif action == 'select':
                        self.chatgpt_auth.select(profile_id)
                    elif action == 'logout':
                        if not self.chatgpt_auth.sign_out(previous):
                            notice = tr('ai.chatgpt_revoke_unconfirmed')
                    info = self.chatgpt_auth.info()
                    current = next((p for p in info['profiles'] if p['id'] == info['active']), {})
                    if action in ('login', 'new', 'retry', 'select') and current.get('connected') and current.get('plan'):
                        catalogue = ChatGPTPlanProvider(self.chatgpt_auth, 'auto').model_catalog()
                except (AgentError, OSError) as exc:
                    notice = str(exc)
                except Exception:
                    notice = tr('ai.error')
                if info is None and not cancel.is_set():
                    try:
                        info = self.chatgpt_auth.info()
                    except Exception:
                        pass
                results.put((info, notice, catalogue, welcome))

            def poll():
                present = parent.winfo_exists()
                if not present:
                    cancel.set()
                try:
                    info, notice, catalogue, welcome = results.get_nowait()
                except Empty:
                    self.after(150, poll)
                    return
                self._chatgpt_busy = False
                if not present:
                    return
                if info is None:
                    login.configure(state='normal')
                    new.configure(state='normal')
                    retry_login.configure(state='normal')
                    logout.configure(state='normal' if selected['connected'] else 'disabled')
                    picker.configure(state='readonly' if profiles else 'disabled')
                    status.configure(text=notice or tr('ai.error'))
                    return
                refresh(info, notice)
                if action != 'info' or self._chatgpt_catalog_account != info['active']:
                    if catalogue is not None:
                        self._chatgpt_catalog = (['auto'] + [f'{name} · {slug}' for slug, name in catalogue.items()
                                                           if slug != 'auto']) if catalogue else []
                        self._chatgpt_catalog_account = info['active']
                    else:
                        self._chatgpt_catalog, self._chatgpt_catalog_account = [], ''
                    if (action in ('new', 'retry', 'select', 'logout') or
                            (action == 'login' and info['active'] != previous)):
                        self.setting_values['ai_chatgpt_model'].set('auto')
                    choice = getattr(self, '_chatgpt_model_choice', None)
                    if choice is not None and choice.winfo_exists():
                        choice.configure(values=self._chatgpt_catalog or ('auto',))
                if welcome:
                    messagebox.showinfo('ChatGPT', tr('ai.chatgpt_welcome'), parent=self.settings_window)

            Thread(target=work, daemon=True).start()
            self.after(150, poll)

        login.configure(command=lambda: operation('login'))
        new.configure(command=lambda: operation('new'))
        retry_login.configure(command=lambda: operation('retry'))
        logout.configure(command=lambda: operation('logout'))
        picker.bind('<<ComboboxSelected>>', lambda _event: operation('select', profiles[account.get()]['id']))
        operation('info')

    def _login_github(self, button, status):
        try:
            process = launch_copilot_login()
        except (AgentError, OSError) as exc:
            status.configure(text=str(exc))
            return
        button.state(['disabled'])
        status.configure(text=tr('ai.github_login_wait'))
        window = self.settings_window

        def poll():
            if self.settings_window is not window or not button.winfo_exists():
                return
            result = process.poll()
            if result is None:
                self.after(500, poll)
                return
            if result == 0:
                self._verify_github_login(button, status)
            else:
                button.state(['!disabled'])
                status.configure(text=tr('ai.github_login_error'))

        self.after(500, poll)

    def _verify_github_login(self, button, status):
        # A successful CLI exit is not proof that the SDK can use the account.
        # Run the same auth and model checks as an actual editor request.
        window = self.settings_window
        results = Queue()
        started = time.monotonic()
        current_stage = tr('ai.copilot_prepare')
        status.configure(text=current_stage)

        def verify():
            try:
                provider = create_provider('GitHub Copilot', 'auto')
                models = provider.list_models(progress=lambda stage: results.put(('progress', stage)))
                results.put(('done', len(models)))
            except AgentError as exc:
                results.put(('error', str(exc)))
            except Exception:
                results.put(('error', tr('ai.error')))

        def poll():
            nonlocal current_stage
            if self.settings_window is not window or not button.winfo_exists():
                return
            try:
                while True:
                    kind, value = results.get_nowait()
                    if kind != 'progress':
                        break
                    current_stage = value
            except Empty:
                if time.monotonic() - started >= 230:
                    status.configure(text=tr('ai.request_timeout'))
                    button.state(['!disabled'])
                    return
                status.configure(text=tr('ai.elapsed', status=current_stage,
                                         seconds=int(time.monotonic() - started)))
                self.after(100, poll)
                return
            button.state(['!disabled'])
            if kind == 'done':
                status.configure(text=tr('ai.github_login_ok', count=value) if value
                                 else tr('ai.github_login_no_models'))
            else:
                status.configure(text=value)

        Thread(target=verify, daemon=True).start()
        self.after(100, poll)

    def _load_ai_models(self, choice, button, status, variable, provider_name):
        key = self._settings_ai_key.get().strip()
        url = self.setting_values['ai_ollama_url'].get()
        if provider_name == 'OpenAI' and not key:
            status.configure(text=tr('ai.no_key'))
            return
        if provider_name == CHATGPT_PLAN and self._chatgpt_busy:
            status.configure(text=tr('ai.chatgpt_busy'))
            return
        window = self.settings_window
        try:
            provider = create_provider(provider_name, variable.get().strip() or 'auto', api_key=key,
                                       ollama_url=url, chatgpt_auth=self.chatgpt_auth)
        except AgentError as exc:
            status.configure(text=str(exc))
            return
        results = Queue()
        button.state(['disabled'])
        current_stage = tr('ai.loading_models')
        started = time.monotonic()
        deadline = started + (230 if provider_name == 'GitHub Copilot' else 60 if provider_name == CHATGPT_PLAN else 30)
        status.configure(text=current_stage)

        def load():
            try:
                if provider_name == 'GitHub Copilot':
                    models = provider.list_models(progress=lambda stage: results.put(('progress', stage)))
                    if models:
                        models = ['auto'] + [model for model in models if model != 'auto']
                elif provider_name == CHATGPT_PLAN:
                    catalog = provider.model_catalog()
                    models = (['auto'] + [f'{name} · {slug}' for slug, name in catalog.items() if slug != 'auto']) if catalog else []
                else:
                    models = provider.list_models()
                results.put(('done', models))
            except AgentError as exc:
                results.put(('error', str(exc)))
            except Exception:
                results.put(('error', tr('ai.error')))

        def poll():
            nonlocal current_stage
            if self.settings_window is not window or not choice.winfo_exists():
                return
            try:
                while True:
                    kind, value = results.get_nowait()
                    if kind != 'progress':
                        break
                    current_stage = value
            except Empty:
                if time.monotonic() >= deadline:
                    status.configure(text=tr('ai.request_timeout'))
                    button.state(['!disabled'])
                    return
                status.configure(text=tr('ai.elapsed', status=current_stage,
                                         seconds=int(time.monotonic() - started)))
                self.after(100, poll)
                return
            ok = kind == 'done'
            button.state(['!disabled'])
            if ((provider_name == 'OpenAI' and self._settings_ai_key.get().strip() != key)
                    or (provider_name == 'Ollama' and self.setting_values['ai_ollama_url'].get() != url)
                    or (provider_name == CHATGPT_PLAN and provider.client_id != self._chatgpt_active_id)):
                choice.configure(values=())
                status.configure(text=tr('ai.model_key_changed'))
            elif ok:
                choice.configure(values=value)
                if provider_name == CHATGPT_PLAN:
                    self._chatgpt_catalog = value
                    self._chatgpt_catalog_account = provider.client_id
                    slug = variable.get().rsplit(' · ', 1)[-1]
                    matching = next((model for model in value if model.rsplit(' · ', 1)[-1] == slug), None)
                    if matching:
                        variable.set(matching)
                message = tr('ai.models_loaded', count=len(value))
                if variable.get().strip() not in value:
                    message += '\n' + tr('ai.model_unavailable')
                status.configure(text=message)
            else:
                status.configure(text=value)

        Thread(target=load, daemon=True).start()
        self.after(100, poll)

    def _restore_ai_prompts(self):
        self._settings_form_renderer.multiline_widgets.clear()
        for field in all_fields():
            if field.key in ('ai_prefix', 'ai_suffix'):
                self.setting_values[field.key].set(field.default)
        self._show_settings_category('ai')

    def _show_hotkey_settings(self, content: ttk.Frame) -> None:
        ttk.Label(content, text=tr('settings.hotkeys'), style='Section.TLabel').pack(anchor='w', pady=(0, 8))
        ttk.Label(content, text=tr('settings.hotkeys_hint'),
                  style='Muted.TLabel').pack(anchor='w', pady=(0, 14))
        groups = [
            (tr('settings.system'), [(tr('settings.export_png'), 'export_png')]),
            (tr('settings.view'), [(tr('settings.toggle_checkerboard'), 'toggle_checkerboard'),
                     (tr('settings.fit'), 'fit_image'), (tr('settings.center'), 'center_image'),
                     (tr('settings.zoom_in'), 'zoom_in'), (tr('settings.zoom_out'), 'zoom_out')]),
            (tr('settings.editor'), [(tr('tools.select'), 'select'), (tr('tools.pencil'), 'pencil'),
                          (tr('tools.eraser'), 'eraser'), (tr('tools.fill'), 'fill'),
                          (tr('tools.eyedropper'), 'eyedropper'), (tr('tools.pan'), 'pan')]),
        ]
        for group_name, bindings in groups:
            group = ttk.LabelFrame(content, text=group_name, padding=10)
            group.pack(fill='x', pady=(0, 10))
            for label, action in bindings:
                row = ttk.Frame(group)
                row.pack(fill='x', pady=2)
                ttk.Label(row, text=label).pack(side='left')
                ttk.Entry(row, width=12, justify='center', textvariable=self._settings_hotkeys[action]).pack(side='right')

    def _close_settings(self) -> None:
        if self.settings_window is not None and self.settings_window.winfo_exists():
            self.settings_window.destroy()
        self.settings_window = None
        self._settings_category_content = None
        self._settings_content_canvas = None

    def _configured_values_from_form(self):
        self._settings_form_renderer.flush_multiline()
        settings = self.settings
        for field in all_fields():
            raw_values = [self.setting_values[key].get() for key in field.keys]
            if field.field_type is FieldType.SIZE:
                value = [int(value) for value in raw_values]
            elif field.field_type is FieldType.NUMBER:
                value = int(raw_values[0])
            else:
                value = raw_values[0]
            numeric_values = value if isinstance(value, list) else [value]
            if field.field_type in (FieldType.NUMBER, FieldType.SIZE):
                if field.minimum is not None and any(item < field.minimum for item in numeric_values):
                    raise ValueError
                if field.maximum is not None and any(item > field.maximum for item in numeric_values):
                    raise ValueError
            settings = settings.with_value(field.section_code, field.group_code, field.key, value)
        return settings.values

    def save_settings(self) -> None:
        try:
            settings = EditorSettings(
                background_color=self.setting_values["background_color"].get().strip(),
                grid_width=int(self.setting_values["grid_width"].get()),
                grid_height=int(self.setting_values["grid_height"].get()),
                grid_color=self.setting_values["grid_color"].get().strip(),
                checkerboard_background=self.setting_values['checkerboard_background'].get(),
                recent_files=self.settings.recent_files,
                hotkeys={action: value.get() for action, value in self._settings_hotkeys.items()},
                language=self.settings.language,
                theme=self._settings_theme.get(),
                values=self._configured_values_from_form(),
                editor_window_size=self.settings.editor_window_size,
                editor_window_maximized=self.settings.editor_window_maximized,
            )
        except ValueError:
            messagebox.showerror(tr('dialogs.settings_invalid'), tr('messages.settings_invalid'),
                                 parent=self.settings_window or self)
            return
        key = self._settings_ai_key.get().strip()
        remember = bool(self._settings_remember_key.get() and key)
        settings = settings.with_value('ai', 'credentials', 'remember', remember)
        try:
            if remember and (self.ai_api_key != key or not self.ai_remember_key):
                self.ai_credentials.save(key)
            elif not remember and self.ai_remember_key:
                self.ai_credentials.clear()
        except OSError:
            messagebox.showerror(tr('ai.key_error'), tr('ai.key_unavailable'), parent=self.settings_window or self)
            return
        try:
            self.settings_store.save(settings)
        except OSError as exc:
            messagebox.showerror(tr('dialogs.settings_save_error'), str(exc), parent=self.settings_window or self)
            return
        self.settings = settings
        self.ai_api_key = key
        self.ai_remember_key = remember
        apply_theme(self, settings.theme)
        self.checkerboard_enabled.set(settings.checkerboard_background)
        self._update_tooltips()
        for viewport in [self.empty_viewport, *(tab[1] for tab in self.tabs.values())]:
            viewport.set_background(settings.background_color)
            viewport.set_grid(settings.grid_width, settings.grid_height, settings.grid_color)
            viewport.set_checkerboard(settings.checkerboard_background)
        self._tab_changed()
        self._close_settings()

    def toggle_checkerboard(self) -> None:
        enabled = self.checkerboard_enabled.get()
        self.settings = replace(self.settings, checkerboard_background=enabled)
        for viewport in [self.empty_viewport, *(tab[1] for tab in self.tabs.values())]:
            viewport.set_checkerboard(enabled)
        try:
            self.settings_store.save(self.settings)
        except OSError:
            # The visual toggle still works if a local settings file cannot be written.
            pass

