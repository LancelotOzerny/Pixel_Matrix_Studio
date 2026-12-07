"""Local index of project files and their cached previews."""

import json
import os
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from PIL import Image

from .serialization import save_json


@dataclass(frozen=True)
class ProjectEntry:
    path: str
    kind: str
    opened: str | None = None
    favorite: bool = False
    preview_stamp: int | None = None

    @property
    def name(self):
        return Path(self.path).name


class ProjectCatalog:
    SORT_ORDERS = ('newest', 'oldest', 'name', 'kind')
    VIEWS = ('tiles', 'list')

    def __init__(self, path: Path):
        self.path = path
        self.entries = {}
        self.sort = 'newest'
        self.view = 'tiles'
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        if data.get('sort') in self.SORT_ORDERS:
            self.sort = data['sort']
        if data.get('view') in self.VIEWS:
            self.view = data['view']
        rows = data.get('projects')
        for row in rows if isinstance(rows, list) else ():
            try:
                entry = ProjectEntry(**row)
                if (not isinstance(entry.path, str) or not Path(entry.path).is_absolute()
                        or entry.kind not in ('2D', '3D') or type(entry.favorite) is not bool
                        or (entry.preview_stamp is not None and type(entry.preview_stamp) is not int)):
                    continue
                if entry.opened is not None:
                    datetime.fromisoformat(entry.opened)
                self.entries[self._key(entry.path)] = entry
            except (TypeError, ValueError):
                continue

    @staticmethod
    def _key(path):
        return os.path.normcase(str(Path(path).resolve()))

    def contains(self, path):
        return self._key(path) in self.entries

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        save_json(dict(sort=self.sort, view=self.view,
                       projects=[asdict(entry) for entry in self.entries.values()]), self.path)

    def record(self, path, kind, preview, *, opened=False, saved=False):
        path = Path(path).resolve()
        key = self._key(path)
        previous = self.entries.get(key)
        entry = previous or ProjectEntry(str(path), kind)
        entry = replace(entry, kind=kind)
        if opened or (saved and previous is None):
            entry = replace(entry, opened=datetime.now().astimezone().isoformat())
        try:
            stamp = path.stat().st_mtime_ns
            if (saved or previous is None or previous.kind != kind or entry.preview_stamp != stamp
                    or not self._preview_path(entry).is_file()):
                self._write_preview(entry, preview())
                entry = replace(entry, preview_stamp=stamp)
        except (OSError, ValueError, TypeError, KeyError, IndexError):
            # A preview failure must not invalidate an opened or saved project.
            entry = replace(entry, preview_stamp=None)
        self.entries[key] = entry
        self.save()

    def toggle_favorite(self, entry):
        key = self._key(entry.path)
        current = self.entries[key]
        updated = replace(current, favorite=not current.favorite)
        self.entries[key] = updated
        try:
            self.save()
        except OSError:
            self.entries[key] = current
            raise
        return updated

    def projects(self, section, query=''):
        query = query.strip().casefold()
        entries = list(self.entries.values())
        if section in ('home', 'recent'):
            entries = sorted(entries, key=self._opened, reverse=True)[:10]
        entries = [entry for entry in entries if query in entry.name.casefold()
                   and (section != 'favorites' or entry.favorite)]
        if self.sort in ('newest', 'oldest'):
            return sorted(entries, key=self._opened, reverse=self.sort == 'newest')
        return sorted(entries, key=lambda entry: (entry.kind if self.sort == 'kind' else '',
                                                 entry.name.casefold(), entry.path))

    @staticmethod
    def _opened(entry):
        return datetime.fromisoformat(entry.opened).timestamp() if entry.opened else 0

    def _preview_path(self, entry):
        digest = sha256(os.path.normcase(entry.path).encode('utf-8')).hexdigest()
        return self.path.parent / 'project_previews' / f'{digest}.png'

    def _write_preview(self, entry, image):
        path = self._preview_path(entry)
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, suffix='.png', delete=False) as stream:
            temporary = Path(stream.name)
        try:
            image.save(temporary)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

    def preview(self, entry):
        try:
            if entry.preview_stamp != Path(entry.path).stat().st_mtime_ns:
                return None
            with Image.open(self._preview_path(entry)) as image:
                return image.convert('RGBA')
        except (OSError, ValueError):
            return None
