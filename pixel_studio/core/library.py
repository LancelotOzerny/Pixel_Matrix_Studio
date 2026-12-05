"""Shared persistent resource library, retaining the legacy voxel file format."""
import json
from pathlib import Path
from pixel_studio.parser import save_json


class ResourceLibrary:
    def __init__(self, path):
        self.path = Path(path)
        try:
            self.data = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            self.data = {}
        if not isinstance(self.data, dict):
            self.data = {}
        self._ensure(self.data)
        if not isinstance(self.data.get('2D'), dict):
            self.data['2D'] = {}
        self._ensure(self.data['2D'])

    @staticmethod
    def _ensure(data):
        if not isinstance(data.get('colors'), list):
            data['colors'] = []
        if not isinstance(data.get('templates'), dict):
            data['templates'] = {}

    def for_mode(self, mode):
        if mode == '2D':
            return self.data['2D']
        if mode == '3D':
            return self.data
        raise ValueError('Unknown resource mode')

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        save_json(self.data, self.path)
