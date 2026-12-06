"""Validated, named workspace configurations independent of Tk."""
import json
from copy import deepcopy
from pathlib import Path
from pixel_studio.projects.serialization import save_json

POSITIONS = ('left', 'right', 'top', 'bottom', 'hidden', 'floating')
DEFAULT = {'sidebar': 'right', 'hierarchy': 'right', 'tools': True,
           'widths': {'2D': 200, '3D': 320}, 'height': 220, 'hierarchy_width': 220, 'hierarchy_height': 220,
           'geometry': {}, 'sketch_tabbed': False,
           'sketch_target': 'sidebar', 'sketch_position': 'bottom',
           'sketch_width': 300, 'sketch_height': 260,
           'hierarchy_target': 'editor', 'hierarchy_relative': 'tab',
           'history': 'hidden', 'history_width': 300, 'history_height': 240,
           'history_target': 'editor', 'history_relative': 'tab',
           'tool_target': 'editor', 'tool_anchor': 'free', 'tool_xy': {'2D': [11, 16], '3D': [11, 16]}}

def normalize(raw):
    raw = raw if isinstance(raw, dict) else {}
    result = deepcopy(DEFAULT)
    for key in ('sidebar', 'hierarchy', 'history'):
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
    for key in ('hierarchy_width', 'hierarchy_height', 'history_width', 'history_height'):
        if type(raw.get(key)) is int:
            result[key] = max(120, min(1600, raw[key]))
    if type(raw.get('sketch_tabbed')) is bool:
        result['sketch_tabbed'] = raw['sketch_tabbed']
    # Migrate the original sketch grouping preference.
    if raw.get('sketch_target') in ('sidebar', 'editor'):
        result['sketch_target'] = raw['sketch_target']
    if raw.get('sketch_position') in (*POSITIONS, 'tab'):
        result['sketch_position'] = raw['sketch_position']
    elif result['sketch_tabbed']:
        result['sketch_position'] = 'tab'
    if result['sketch_position'] in ('floating', 'hidden'):
        result['sketch_target'] = 'editor'
    elif result['sketch_position'] == 'tab':
        result['sketch_target'] = 'sidebar'
    result['sketch_tabbed'] = result['sketch_position'] == 'tab'
    for key in ('sketch_width', 'sketch_height'):
        if type(raw.get(key)) is int:
            result[key] = max(120, min(1600, raw[key]))
    if raw.get('hierarchy_target') in ('editor', 'sidebar'):
        result['hierarchy_target'] = raw['hierarchy_target']
    if raw.get('hierarchy_relative') in ('left', 'right', 'top', 'bottom', 'tab'):
        result['hierarchy_relative'] = raw['hierarchy_relative']
    if result['hierarchy'] == 'hidden':
        result['hierarchy_target'] = 'editor'
    if raw.get('history_target') in ('editor', 'sidebar') and result['history'] != 'hidden':
        result['history_target'] = raw['history_target']
    if raw.get('history_relative') in ('left', 'right', 'top', 'bottom', 'tab'):
        result['history_relative'] = raw['history_relative']
    if raw.get('tool_target') in ('editor', 'sidebar'):
        result['tool_target'] = raw['tool_target']
    if raw.get('tool_anchor') in ('free', 'left', 'right', 'top', 'bottom', 'floating', 'tab'):
        result['tool_anchor'] = raw['tool_anchor']
    if isinstance(raw.get('tool_xy'), dict):
        for mode in ('2D', '3D'):
            xy = raw['tool_xy'].get(mode)
            if isinstance(xy, list) and len(xy) == 2 and all(type(v) is int for v in xy):
                result['tool_xy'][mode] = [max(0, min(16000, v)) for v in xy]
    geometry = raw.get('geometry')
    if isinstance(geometry, dict):
        import re
        for key in ('sidebar', 'hierarchy', 'sketch', 'history', 'tools'):
            value = geometry.get(key)
            if isinstance(value, str) and re.fullmatch(r'\d{1,5}x\d{1,5}(?:\+-?|- )\d{1,6}(?:\+-?|- )\d{1,6}'.replace(' ', ''), value):
                result['geometry'][key] = value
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
