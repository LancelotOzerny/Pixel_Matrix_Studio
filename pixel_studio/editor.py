"""Pixel operations and bounded history, independent of Tk."""
from dataclasses import replace

TRANSPARENT = (0, 0, 0, 0)
BLACK = (0, 0, 0, 255)


def line_points(start, end):
    x, y = start
    x1, y1 = end
    dx, dy = abs(x1 - x), -abs(y1 - y)
    sx, sy = (1 if x < x1 else -1), (1 if y < y1 else -1)
    error = dx + dy
    while True:
        yield x, y
        if (x, y) == (x1, y1):
            break
        twice = 2 * error
        if twice >= dy:
            error += dy
            x += sx
        if twice <= dx:
            error += dx
            y += sy


class Editor:
    LIMIT = 50

    def __init__(self, document):
        self.document = document
        self.saved = document
        self.undo_stack = []
        self.redo_stack = []
        self._before = None
        self.selection = None
        self.move_offset = (0, 0)

    @property
    def dirty(self):
        return self.document != self.saved

    def begin(self):
        if self._before is None:
            self._before = self.document

    def commit(self):
        if self._before is not None and self.document != self._before:
            self.undo_stack.append(self._before)
            del self.undo_stack[:-self.LIMIT]
            self.redo_stack.clear()
        self._before = None

    def _symbol(self, palette, color):
        for symbol, value in palette.items():
            if value == color:
                return symbol
        # Single Unicode characters keep the existing row-string format compatible.
        for code in range(33, 0x110000):
            if 0xD800 <= code <= 0xDFFF:
                continue
            symbol = chr(code)
            if symbol not in palette:
                palette[symbol] = color
                return symbol
        raise ValueError("Palette exhausted")

    def _apply(self, points, color):
        doc = self.document
        coordinates = [(x, y) for x, y in points if 0 <= x < doc.width and 0 <= y < doc.height]
        if not any(doc.palette[doc.pixels[y][x]] != color for x, y in coordinates):
            return
        rows = [list(row) for row in doc.pixels]
        palette = dict(doc.palette)
        symbol = None
        for x, y in coordinates:
            if palette[rows[y][x]] != color:
                if symbol is None:
                    symbol = self._symbol(palette, color)
                rows[y][x] = symbol
        self.document = replace(doc, palette=palette, pixels=tuple(''.join(row) for row in rows))

    def stroke(self, start, end, color):
        self._apply(line_points(start, end), color)

    def ensure_color(self, color):
        palette = dict(self.document.palette)
        self._symbol(palette, color)
        if palette != self.document.palette:
            self.document = replace(self.document, palette=palette)

    def replace_color(self, source, target):
        if source == TRANSPARENT or source == target:
            return
        palette = {symbol: target if color == source else color
                   for symbol, color in self.document.palette.items()}
        if palette != self.document.palette:
            self.document = replace(self.document, palette=palette)

    def remove_color(self, color):
        if color == TRANSPARENT:
            return
        document = self.document
        removed = {symbol for symbol, value in document.palette.items() if value == color}
        if not removed:
            return
        palette = dict(document.palette)
        transparent_symbol = self._symbol(palette, TRANSPARENT)
        for symbol in removed:
            if symbol != transparent_symbol:
                del palette[symbol]
        pixels = tuple(''.join(transparent_symbol if symbol in removed else symbol for symbol in row)
                       for row in document.pixels)
        self.document = replace(document, palette=palette, pixels=pixels)

    def fill(self, x, y, color):
        doc = self.document
        if not (0 <= x < doc.width and 0 <= y < doc.height):
            return
        target = doc.palette[doc.pixels[y][x]]
        if target == color:
            return
        # Iterative scanline fill: bounded memory, no recursion limit.
        rows = [list(row) for row in doc.pixels]
        palette = dict(doc.palette)
        symbol = self._symbol(palette, color)
        stack = [(x, y)]
        while stack:
            x, y = stack.pop()
            if palette[rows[y][x]] != target:
                continue
            left = x
            while left > 0 and palette[rows[y][left - 1]] == target:
                left -= 1
            right = x
            while right + 1 < doc.width and palette[rows[y][right + 1]] == target:
                right += 1
            rows[y][left:right + 1] = [symbol] * (right - left + 1)
            for ny in (y - 1, y + 1):
                if 0 <= ny < doc.height:
                    in_run = False
                    for nx in range(left, right + 1):
                        matches = palette[rows[ny][nx]] == target
                        if matches and not in_run:
                            stack.append((nx, ny))
                        in_run = matches
        self.document = replace(doc, palette=palette, pixels=tuple(''.join(row) for row in rows))

    def select(self, start, end):
        doc = self.document
        x0, x1 = sorted((max(0, min(doc.width - 1, start[0])), max(0, min(doc.width - 1, end[0]))))
        y0, y1 = sorted((max(0, min(doc.height - 1, start[1])), max(0, min(doc.height - 1, end[1]))))
        self.selection = (x0, y0, x1 + 1, y1 + 1)
        self.move_offset = (0, 0)

    def preview_move(self, dx, dy):
        if self.selection is None:
            return
        self.begin()
        self.document = self._before
        self.move_offset = (dx, dy)
        if (dx, dy) == (0, 0):
            return
        doc = self._before
        x0, y0, x1, y1 = self.selection
        self._apply(((x, y) for y in range(y0, y1) for x in range(x0, x1)), TRANSPARENT)
        rows = [list(row) for row in self.document.pixels]
        for y in range(y0, y1):
            for x in range(x0, x1):
                nx, ny = x + dx, y + dy
                if 0 <= nx < doc.width and 0 <= ny < doc.height:
                    rows[ny][nx] = doc.pixels[y][x]
        self.document = replace(self.document, pixels=tuple(''.join(row) for row in rows))

    def finish_selection(self, cancel=False):
        if cancel and self._before is not None:
            self.document = self._before
            self._before = None
        else:
            self.commit()
        self.selection = None
        self.move_offset = (0, 0)

    def undo(self):
        self.finish_selection(cancel=True)
        if self.undo_stack:
            self.redo_stack.append(self.document)
            self.document = self.undo_stack.pop()

    def redo(self):
        self.finish_selection(cancel=True)
        if self.redo_stack:
            self.undo_stack.append(self.document)
            self.document = self.redo_stack.pop()
