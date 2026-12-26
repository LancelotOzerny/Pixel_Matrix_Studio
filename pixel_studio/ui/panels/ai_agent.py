"""Docked chat panel. Tk is accessed only on the UI thread."""
from dataclasses import dataclass, field, replace
from copy import deepcopy
from queue import Empty, Queue
from threading import Event, Thread
import time
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

from pixel_studio import theme
from pixel_studio.ai.client import AgentError
from pixel_studio.ai.providers import CHATGPT_PLAN, MODEL_FIELDS, create_provider, create_session
from pixel_studio.ai.chatgpt_auth import USAGE_URL
from pixel_studio.ai.draft import ProjectDraft
from pixel_studio.core.localization import tr
from pixel_studio.palette import Tooltip


@dataclass
class Conversation:
    messages: list = field(default_factory=list)
    history: list = field(default_factory=list)
    attachments: list = field(default_factory=list)
    pending: ProjectDraft | None = None
    preview: Image.Image | None = None
    status: str = ''
    prompt: str = ''



@dataclass
class AgentJob:
    tab: str
    cancel: Event
    deadline: float
    started: float = field(default_factory=time.monotonic)
    prompt: str = ''
    provider: str = ''
    checkpoint: tuple[ProjectDraft, Image.Image] | None = None


class AgentPanel(ttk.Frame):
    def __init__(self, master, app, hide):
        super().__init__(master, style='Card.TFrame', padding=8, width=320)
        self.app = app
        self.conversations = {}
        self.tab = None
        self.job = None
        self.events = Queue()
        self._photos = []
        self._preview_photo = None
        self._preview_source = None
        self._wrap_labels = []
        header = ttk.Frame(self, style='Card.TFrame', relief='flat')
        header.pack(fill='x')
        ttk.Label(header, text='✦  ' + tr('ai.title'), style='CardTitle.TLabel').pack(side='left')
        ttk.Button(header, text='×', width=2, style='Toolbar.TButton', command=hide).pack(side='right')
        ttk.Button(header, text='⚙', width=2, style='Toolbar.TButton',
                   command=lambda: app.show_settings('ai')).pack(side='right')
        self.new_button = ttk.Button(header, text='+', width=2, style='Toolbar.TButton', command=self.new_chat)
        self.new_button.pack(side='right')
        ttk.Separator(self).pack(fill='x', pady=(6, 8))
        self.model_label = ttk.Label(self, style='Card.TLabel', anchor='w', padding=5, relief='solid')
        self.model_label.pack(fill='x', pady=(0, 6))
        self.usage_button = ttk.Button(self, text=tr('ai.chatgpt_usage'), style='Toolbar.TButton',
                                       command=lambda: webbrowser.open(USAGE_URL))
        context_label = ttk.Label(self, text=tr('ai.context') + ' · автоматически', style='Card.TLabel')
        context_label.pack(anchor='w', pady=(0, 4))
        Tooltip(context_label, tr('ai.read_context'))

        # Pack controls first (bottom) so that they remain accessible in small windows.
        bottom = ttk.Frame(self, style='Card.TFrame', relief='flat')
        bottom.pack(side='bottom', fill='x')
        self.input = tk.Text(bottom, height=3, width=20, wrap='word', bg=theme.RAISED,
                             fg=theme.TEXT, insertbackground=theme.TEXT, relief='flat',
                             font=('Segoe UI', 10), padx=7, pady=6, undo=True)
        self.input.pack(fill='x', pady=(4, 5))
        for key in ('Return', 'KP_Enter'):
            self.input.bind(f'<{key}>', self._send_key)
            self.input.bind(f'<Control-{key}>', self._send_key)
            self.input.bind(f'<Shift-{key}>', self._newline_key)
        self.input.bind('<FocusIn>', self._clear_placeholder)
        self.input.bind('<FocusOut>', self._show_placeholder)
        self._placeholder = False
        toolbar = ttk.Frame(bottom, style='Card.TFrame', relief='flat')
        toolbar.pack(fill='x')
        self.reference_button = ttk.Button(toolbar, text='＋ ' + tr('ai.reference'), style='Toolbar.TButton',
                                           command=self.attach_reference)
        self.reference_button.pack(side='left')
        self.screenshot_button = ttk.Button(toolbar, text='▣ ' + tr('ai.screenshot'), style='Toolbar.TButton',
                                            command=self.attach_screenshot)
        self.screenshot_button.pack(side='left')
        self.send_button = ttk.Button(toolbar, text='↑', width=3, style='Accent.TButton', command=self.send)
        self.send_button.pack(side='right')
        Tooltip(self.send_button, tr('ai.keyboard_hint'))
        self.attachment_row = ttk.Frame(bottom, style='Card.TFrame', relief='flat')
        self.attachment_row.pack(fill='x', pady=(3, 0))
        self.attachment_label = ttk.Label(self.attachment_row, style='Card.TLabel')
        self.attachment_label.pack(side='left')
        self.clear_button = ttk.Button(self.attachment_row, text='×', width=2, style='Toolbar.TButton',
                                       command=self.clear_attachments)
        self.status_label = ttk.Label(bottom, style='Card.TLabel', wraplength=276)
        self.status_label.pack(fill='x', pady=3)

        self.preview_card = ttk.Frame(self, style='Card.TFrame', padding=5)
        ttk.Label(self.preview_card, text=tr('ai.preview'), style='CardTitle.TLabel').pack(anchor='w')
        self.preview_label = ttk.Label(self.preview_card, style='Card.TLabel', anchor='center')
        self.preview_label.pack(fill='x', pady=4)
        actions = ttk.Frame(self.preview_card, style='Card.TFrame', relief='flat')
        actions.pack(fill='x')
        self.apply_button = ttk.Button(actions, text=tr('ai.apply'), style='Accent.TButton', command=self.apply)
        self.apply_button.pack(side='left', fill='x', expand=True, padx=(0, 3))
        self.reject_button = ttk.Button(actions, text=tr('ai.reject'), command=self.reject)
        self.reject_button.pack(side='left', fill='x', expand=True)

        chat = ttk.Frame(self, style='Card.TFrame', relief='flat')
        chat.pack(fill='both', expand=True)
        self.canvas = tk.Canvas(chat, bg=theme.VIEW_BG, highlightthickness=0, width=276, height=80)
        scrollbar = ttk.Scrollbar(chat, orient='vertical', command=self.canvas.yview)
        scrollbar.pack(side='right', fill='y')
        self.canvas.pack(fill='both', expand=True)
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.messages = ttk.Frame(self.canvas, style='Card.TFrame', relief='flat')
        self.message_window = self.canvas.create_window((0, 0), window=self.messages, anchor='nw')
        self.messages.bind('<Configure>', lambda _event: self.canvas.configure(scrollregion=self.canvas.bbox('all')))
        self.canvas.bind('<Configure>', self._resize_chat)
        self.canvas.bind('<MouseWheel>', self._scroll)
        self.canvas.bind('<Button-4>', self._scroll)
        self.canvas.bind('<Button-5>', self._scroll)
        self.pack_propagate(False)
        self._poll_id = self.after(80, self._poll)
        self.bind('<Destroy>', self._destroy_panel, add='+')
        self.refresh()

    def _destroy_panel(self, event):
        if event.widget is self:
            if self.job is not None:
                self.job.cancel.set()
            if self._poll_id is not None:
                try:
                    self.after_cancel(self._poll_id)
                except tk.TclError:
                    pass
                self._poll_id = None

    def _resize_chat(self, event):
        self.canvas.itemconfigure(self.message_window, width=event.width)
        for label in self._wrap_labels:
            label.configure(wraplength=max(70, event.width - 35))

    def _scroll(self, event):
        self.canvas.yview_scroll(-1 if getattr(event, 'num', None) == 4 or event.delta > 0 else 1, 'units')
        return 'break'

    def _show_placeholder(self, _event=None):
        if not self.input.get('1.0', 'end-1c').strip():
            self.input.insert('1.0', tr('ai.prompt'))
            self.input.configure(fg=theme.MUTED)
            self._placeholder = True

    def _clear_placeholder(self, _event=None):
        if self._placeholder:
            self.input.delete('1.0', 'end')
            self.input.configure(fg=theme.TEXT)
            self._placeholder = False

    def _prompt(self):
        return '' if self._placeholder else self.input.get('1.0', 'end-1c').strip()

    def _send_key(self, _event):
        # Enter must never cancel an active request; cancellation stays on the stop button.
        if self.job is None:
            self.send()
        return 'break'

    def _newline_key(self, _event):
        self._clear_placeholder()
        if self.input.tag_ranges('sel'):
            self.input.delete('sel.first', 'sel.last')
        self.input.insert('insert', '\n')
        return 'break'

    def _session(self):
        return self.conversations.get(self.tab)

    def _option(self, name):
        return self.app.settings.get('ai', 'agent', name)

    def refresh(self):
        key = self.app.notebook.select()
        available = set(self.app.tabs) | set(self.app.voxel_tabs)
        previous = self._session()
        if previous is not None and key != self.tab:
            previous.prompt = self._prompt()
        for old in set(self.conversations) - available:
            self.conversations.pop(old, None)
            if self.job is not None and self.job.tab == old:
                self.job.cancel.set()
                self.job = None
        changed_tab = key != self.tab
        self.tab = key if key in available else None
        if self.tab is not None:
            self.conversations.setdefault(self.tab, Conversation())
        session = self._session()
        if changed_tab:
            self._clear_placeholder()
            self.input.delete('1.0', 'end')
            if session and session.prompt:
                self.input.insert('1.0', session.prompt)
            else:
                self._show_placeholder()
        provider_name = self._option('ai_provider')
        model = self._option(MODEL_FIELDS.get(provider_name, 'ai_model'))
        label = 'OpenAI API' if provider_name == 'OpenAI' else (
            tr('ai.chatgpt_plan_label') if provider_name == CHATGPT_PLAN else provider_name)
        if provider_name == CHATGPT_PLAN:
            self.usage_button.pack(fill='x', pady=(0, 4), after=self.model_label)
        else:
            self.usage_button.pack_forget()
        self.model_label.configure(text=f'{label} · {"3D" if self.app.active_voxel else "2D"} · {model}')
        self._render_messages(session)
        self._last_rendered_entries = self._rendered_entries()
        self._update_controls()

    def _render_messages(self, session):
        for child in self.messages.winfo_children():
            child.destroy()
        self._photos.clear()
        self._wrap_labels.clear()
        entries = list(session.messages) if session else []
        if session:
            entries.extend(('image', image) for image in session.attachments)
        if not entries:
            entries = [('hint', tr('ai.empty') if session else tr('ai.no_project'))]
        for role, value in entries[-60:]:
            bubble = tk.Frame(self.messages, bg=theme.RAISED if role == 'user' else theme.VIEW_BG,
                              padx=7, pady=5)
            bubble.pack(fill='x', padx=(20, 1) if role == 'user' else (1, 16), pady=4)
            bubble.bind('<MouseWheel>', self._scroll)
            bubble.bind('<Button-4>', self._scroll)
            bubble.bind('<Button-5>', self._scroll)
            if role == 'assistant' or role.startswith('assistant:'):
                label = role.partition(':')[2] or 'ChatGPT'
                title = tk.Label(bubble, text='✦ ' + label, bg=theme.VIEW_BG, fg=theme.MUTED, anchor='w')
                title.pack(fill='x')
            if isinstance(value, Image.Image):
                image = value.copy()
                image.thumbnail((220, 140), Image.Resampling.NEAREST)
                photo = ImageTk.PhotoImage(image, master=self)
                self._photos.append(photo)
                label = tk.Label(bubble, image=photo, bg=theme.VIEW_BG)
            else:
                label = tk.Label(bubble, text=value, justify='left', anchor='w',
                                 bg=theme.RAISED if role == 'user' else theme.VIEW_BG,
                                 fg=theme.MUTED if role == 'hint' else theme.TEXT,
                                 wraplength=max(70, self.canvas.winfo_width() - 35))
                self._wrap_labels.append(label)
            label.pack(fill='x')
            for event in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
                label.bind(event, self._scroll)
        self.update_idletasks()
        self.canvas.configure(scrollregion=self.canvas.bbox('all'))
        self.canvas.yview_moveto(1)

    def _update_controls(self):
        session = self._session()
        running = self.job is not None
        local_running = running and self.job.tab == self.tab
        pending = session and session.pending is not None
        state = 'normal' if session and not running else 'disabled'
        self.send_button.configure(text='■' if local_running else '↑',
                                   state='normal' if local_running else state)
        self.reference_button.configure(state=state)
        self.screenshot_button.configure(state=state)
        self.new_button.configure(state='normal' if session and not running else 'disabled')
        self.apply_button.configure(state=state)
        self.reject_button.configure(state=state)
        count = len(session.attachments) if session else 0
        self.attachment_label.configure(text=tr('ai.attachments', count=count) if count else '')
        if count:
            self.clear_button.pack(side='right')
        else:
            self.clear_button.pack_forget()
        self._display_status()
        if pending and session.preview is not None:
            if self._preview_source is not session.preview:
                preview = session.preview.copy()
                preview.thumbnail((250, 105), Image.Resampling.NEAREST)
                self._preview_photo = ImageTk.PhotoImage(preview, master=self)
                self._preview_source = session.preview
                self.preview_label.configure(image=self._preview_photo)
            if not self.preview_card.winfo_manager():
                self.preview_card.pack(side='bottom', fill='x', pady=4, before=self.canvas.master)
        else:
            self.preview_card.pack_forget()
            self.preview_label.configure(image='')
            self._preview_photo = None
            self._preview_source = None

    def _display_status(self):
        session = self._session()
        text = session.status if session else tr('ai.no_project')
        if self.job is not None and self.job.tab == self.tab:
            text = tr('ai.elapsed', status=text, seconds=int(time.monotonic() - self.job.started))
        if self.status_label.cget('text') != text:
            self.status_label.configure(text=text)

    def _capture(self):
        voxel = self.app.active_voxel
        if voxel is not None:
            return ProjectDraft(scene=voxel.scene_snapshot(), selection={'object_index': voxel.active_object, 'local_cells': sorted(voxel.selection)})
        if self.app.document is not None:
            editor = self.app.viewport.editor
            if editor.move_offset != (0, 0):
                raise ValueError('Завершите перемещение выделения перед запросом.')
            return ProjectDraft(document=editor.document, selection={'region_xyxy_exclusive': editor.selection})
        raise ValueError(tr('ai.no_project'))

    def new_chat(self):
        session = self._session()
        if session is None or self.job is not None:
            return
        if session.pending and not messagebox.askyesno(tr('ai.title'), tr('ai.confirm_new'), parent=self.app):
            return
        self.conversations[self.tab] = Conversation()
        self._clear_placeholder()
        self.input.delete('1.0', 'end')
        self._show_placeholder()
        self.refresh()

    def _attach(self, image, message=None):
        session = self._session()
        if session is None or self.job is not None:
            return
        if len(session.attachments) >= 4:
            session.status = 'Не более 4 вложений на запрос.'
        else:
            session.attachments.append(image)
            session.status = message or tr('ai.screenshot_attached')
        self.refresh()

    def attach_screenshot(self):
        try:
            session = self._session()
            draft = session.pending if session and session.pending is not None else self._capture()
            self._attach(draft.screenshot())
        except (ValueError, OSError) as exc:
            self._set_status(str(exc))

    def attach_reference(self):
        path = filedialog.askopenfilename(parent=self.app, filetypes=[('Images', '*.png *.jpg *.jpeg *.webp *.bmp')])
        if path:
            try:
                with Image.open(path) as source:
                    if source.width * source.height > 16_000_000:
                        raise ValueError('Image too large.')
                    image = source.convert('RGBA')
                image.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
                self._attach(image, tr('ai.reference_attached'))
            except (OSError, ValueError, Image.DecompressionBombError):
                self._set_status(tr('ai.attachment_error'))

    def clear_attachments(self):
        session = self._session()
        if session:
            session.attachments.clear()
            session.status = ''
            self.refresh()

    def _set_status(self, text):
        session = self._session()
        if session:
            session.status = text
            self._update_controls()

    def send(self):
        if self.job:
            if self.job.tab == self.tab:
                self._stop_job(tr('ai.cancelled'))
            return
        session = self._session()
        if not session:
            return
        prompt = self._prompt()
        if not prompt and not session.attachments:
            return
        # Treat only an explicit, standalone approval typed by the user as
        # the same action as the Apply button. Never let the model approve.
        if not session.attachments and ' '.join(prompt.casefold().rstrip('.!').split()) in (
                'примени изменения', 'применить изменения', 'примени черновик',
                'применить черновик', 'apply changes', 'apply draft'):
            self._clear_placeholder()
            self.input.delete('1.0', 'end')
            session.messages.append(('user', prompt))
            if session.pending is None:
                session.status = tr('ai.no_pending')
            else:
                self.apply()
            session.messages.append(('hint', session.status))
            session.messages = session.messages[-60:]
            self.refresh()
            return
        provider_name = str(self._option('ai_provider'))
        if provider_name == 'OpenAI' and not self.app.ai_api_key:
            self._set_status(tr('ai.no_key'))
            self.app.show_settings('ai')
            return
        try:
            draft = self._capture()
            if session.pending is not None:
                if session.pending.original != draft.original:
                    self._set_status(tr('ai.changed'))
                    return
                draft = deepcopy(session.pending)
            provider = create_provider(provider_name, str(self._option(MODEL_FIELDS[provider_name])),
                                       api_key=self.app.ai_api_key, max_tokens=int(self._option('ai_max_tokens')),
                                       ollama_url=str(self._option('ai_ollama_url')),
                                       chatgpt_auth=self.app.chatgpt_auth)
            worker = create_session(provider, max_calls=int(self._option('ai_max_calls')))
            prefix, suffix = str(self._option('ai_prefix')), str(self._option('ai_suffix'))
        except (ValueError, TypeError, KeyError, AgentError) as exc:
            self._set_status(str(exc))
            return
        prompt = prompt or 'Проанализируй приложенное изображение.'
        key = self.tab
        cancel = Event()
        job = AgentJob(key, cancel, time.monotonic() + worker.timeout + 20, prompt=prompt, provider=provider_name)
        initial_revision = draft.revision
        self.job = job
        attachments = list(session.attachments)
        history = list(session.history[-20:])
        session.attachments.clear()
        session.messages.extend(('image', image) for image in attachments)
        session.messages.append(('user', prompt))
        session.messages = session.messages[-60:]
        session.status = tr('ai.request')
        self._clear_placeholder()
        self.input.delete('1.0', 'end')
        self.refresh()

        def publish_image(image):
            # Capture a detached snapshot of exactly what was rendered. The
            # worker may continue editing or hang after the preview is sent.
            snapshot = deepcopy(draft) if draft.revision != initial_revision and draft.changed else None
            self.events.put((job, 'image', (image, snapshot)))

        def run():
            try:
                result = worker.run(draft, history, prompt, attachments, prefix, suffix, cancel,
                                    lambda status: self.events.put((job, 'progress', status)),
                                    publish_image)
                preview = draft.screenshot() if draft.changed else None
                self.events.put((job, 'done', (prompt, result, draft, preview, provider.label)))
            except Exception as exc:
                checkpoint = None
                if not cancel.is_set() and draft.revision != initial_revision and draft.changed:
                    try:
                        snapshot = deepcopy(draft)
                        checkpoint = (snapshot, snapshot.screenshot())
                    except Exception:
                        # If rendering the latest revision fails, the UI can
                        # still recover the last successfully rendered snapshot.
                        pass
                self.events.put((job, 'error', (str(exc)[:500], checkpoint)))

        Thread(target=run, daemon=True).start()

    def _stop_job(self, status, *, show_error=False):
        if self.job is None:
            return
        job, self.job = self.job, None
        job.cancel.set()
        session = self.conversations.get(job.tab)
        if session is not None:
            session.status = status
            if show_error:
                self._record_failure(job, session, status)
        self._update_controls()

    def _record_failure(self, job, session, error, checkpoint=None):
        session.status = error
        session.messages.append(('hint', tr('ai.error') + ': ' + error))
        recovered = checkpoint or job.checkpoint
        if recovered is not None:
            session.pending, session.preview = recovered
            session.status = tr('ai.partial_draft')
            session.messages.append(('hint', session.status))
        elif session.pending is not None:
            session.status = tr('ai.previous_draft')
            session.messages.append(('hint', session.status))
        # A follow-up such as "Repeat" needs the failed request, not a fictional
        # successful assistant response. Keep the actual outcome in context.
        if job.prompt:
            outcome = tr('ai.failed_history')
            if session.pending is not None:
                outcome += ' ' + session.status
            session.history.extend([{'role': 'user', 'content': job.prompt},
                                    {'role': 'assistant', 'content': outcome}])
            session.history = session.history[-20:]
        session.messages = session.messages[-60:]

    def _poll(self):
        changed = False
        try:
            try:
                while True:
                    job, kind, value = self.events.get_nowait()
                    # A cancelled/timed-out worker can finish after a retry in the same project.
                    # Only events from the current job may alter the user's conversation.
                    if job is not self.job or job.cancel.is_set():
                        continue
                    changed = True
                    session = self.conversations.get(job.tab)
                    if kind in ('done', 'error'):
                        self.job = None
                    if session is None:
                        continue
                    if kind == 'progress':
                        tool_key = 'ai.tool_screenshot' if value == 'create_screenshot' else 'ai.tool_' + value
                        translated = tr(tool_key)
                        session.status = value if translated == tool_key else translated
                    elif kind == 'image':
                        image, snapshot = value
                        session.messages.append(('image', image))
                        if snapshot is not None:
                            job.checkpoint = (snapshot, image)
                    elif kind == 'error':
                        error, checkpoint = value
                        self._record_failure(job, session, error, checkpoint)
                    elif kind == 'done':
                        prompt, result, draft, preview, label = value
                        session.messages.append(('assistant:' + label, result))
                        session.history.extend([{'role': 'user', 'content': prompt},
                                                {'role': 'assistant', 'content': result}])
                        session.pending = draft if draft.changed else None
                        session.preview = preview
                        session.status = tr('ai.pending') if session.pending else ''
                        session.history = session.history[-20:]
                    session.messages = session.messages[-60:]
            except Empty:
                pass
            # Independent of the SDK/network worker: even an unresponsive native
            # dependency must not leave the editor stuck in the running state.
            if self.job is not None and time.monotonic() >= self.job.deadline:
                self._stop_job(tr('ai.request_timeout'), show_error=True)
                changed = True
            if changed:
                self._update_controls()
            self._display_status()
            if self._rendered_entries() != getattr(self, '_last_rendered_entries', None):
                self._render_messages(self._session())
                self._last_rendered_entries = self._rendered_entries()
        finally:
            # Keep polling even if a single UI redraw fails.
            if self.winfo_exists():
                self._poll_id = self.after(100, self._poll)

    def _rendered_entries(self):
        session = self._session()
        return (self.tab, len(session.messages) if session else 0,
                id(session.messages[-1]) if session and session.messages else None,
                len(session.attachments) if session else 0)

    def apply(self):
        session = self._session()
        if not session or session.pending is None or self.job is not None:
            return
        draft = session.pending
        try:
            current = self._capture()
            if current.original != draft.original:
                self._set_status(tr('ai.changed'))
                return
            voxel = self.app.active_voxel
            if voxel is not None:
                voxel.record_scene_history()
                voxel.restore_scene_snapshot(draft.scene)
            else:
                viewport = self.app.viewport
                editor = viewport.editor
                editor.finish_selection(cancel=True)
                editor.begin()
                metadata = dict(editor.document.metadata)
                if 'canvas_bounds' in draft.document.metadata:
                    metadata['canvas_bounds'] = draft.document.metadata['canvas_bounds']
                editor.document = replace(draft.document, source=editor.document.source,
                                          name=editor.document.name, metadata=metadata)
                editor.commit()
                viewport.refresh()
            session.status = tr('ai.applied')
            session.history.append({'role': 'user', 'content': 'Черновик применён.'})
            session.pending = None
            session.preview = None
            self.refresh()
        except (ValueError, OSError) as exc:
            self._set_status(str(exc))

    def reject(self):
        session = self._session()
        if session and self.job is None:
            session.pending = None
            session.preview = None
            session.status = tr('ai.rejected')
            session.history.append({'role': 'user', 'content': 'Черновик отклонён. Проект не изменён.'})
            self.refresh()
