"""Validated, named workspace configurations independent of Tk."""
import json
from copy import deepcopy
from pathlib import Path
from pixel_studio.projects.serialization import save_json

POSITIONS = ('left', 'right', 'top', 'bottom', 'hidden')
DEFAULT = {'sidebar': 'right', 'hierarchy': 'right', 'tools': True,
           'widths': {'2D': 200, '3D': 320}, 'height': 220}

def normalize(raw):
    raw = raw if isinstance(raw, dict) else {}
    result = deepcopy(DEFAULT)
    for key in ('sidebar', 'hierarchy'):
        if raw.get(key) in POSITIONS:
            result[key] = raw[key]
    if type(raw.get('tools')) is bool:
        result['tools'] = raw['tools']
    widths = raw.get('widths')
    if isinstance(widths, dict):
        for mode in result['widths']:
            if type(widths.get(mode)) is int:
                result['widths'][mode] = max(180, min(1600, widths[mode]))
    if type(raw.get('height')) is int:
        result['height'] = max(120, min(1200, raw['height']))
    return result

class WorkspaceStore:
    def __init__(self, path):
        self.path = Path(path)
        self.active = 'Default'
        self.layouts = {'Default': deepcopy(DEFAULT)}
        try:
            raw = json.loads(self.path.read_text(encoding='utf-8'))
            for name, layout in raw.get('layouts', {}).items():
                if isinstance(name, str) and name.strip() and isinstance(layout, dict):
                    self.layouts[name] = normalize(layout)
            if raw.get('active') in self.layouts:
                self.active = raw['active']
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    def current(self):
        return deepcopy(self.layouts[self.active])

    def persist(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        save_json({'active': self.active, 'layouts': self.layouts}, self.path)

    def update(self, layout):
        self.layouts[self.active] = normalize(layout)
        self.persist()

    def save_as(self, name, layout):
        name = name.strip()
        if not name or name == 'Default' or name in self.layouts:
            raise ValueError('Workspace name must be new and nonempty')
        self.layouts[name] = normalize(layout)
        self.active = name
        self.persist()

    def select(self, name):
        if name not in self.layouts:
            raise ValueError('Unknown workspace')
        self.active = name
        self.persist()
        return self.current()

    def reset(self):
        self.layouts['Default'] = deepcopy(DEFAULT)
        return self.select('Default')

    def delete(self, name):
        if name == 'Default' or name not in self.layouts:
            raise ValueError('Cannot delete this workspace')
        del self.layouts[name]
        if self.active == name:
            self.active = 'Default'
        self.persist()
        return self.current()
