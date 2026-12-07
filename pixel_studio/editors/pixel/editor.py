"""Pixel operations and bounded history, independent of Tk."""
from dataclasses import replace
from pixel_studio.core.history import DEFAULT_LIMIT, record, step

from pixel_studio.projects.bounds import canvas_bounds, contains, enclosing_canvas

from PIL import Image, ImageDraw

TRANSPARENT = (0, 0, 0, 0)
BLACK = (0, 0, 0, 255)
SHAPE_TOOLS = ('line', 'square', 'circle')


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


def shape_points(tool, start, end):
    if tool == 'line':
        yield from line_points(start, end)
        return
    x, y = start
    side = min(abs(end[0] - x), abs(end[1] - y))
    x0, x1 = (x, x + side) if end[0] >= x else (x - side, x)
    y0, y1 = (y, y + side) if end[1] >= y else (y - side, y)
    if tool == 'square' or x0 == x1:
        yield from line_points((x0, y0), (x1, y0))
        if y0 != y1:
            yield from line_points((x0, y1), (x1, y1))
        for y in range(y0 + 1, y1):
            yield x0, y
            yield x1, y
    else:
        size = x1 - x0 + 1
        mask = Image.new('L', (size, size))
        ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=1)
        for index, value in enumerate(mask.tobytes()):
            if value:
                yield x0 + index % size, y0 + index // size


class Editor:
    LIMIT = DEFAULT_LIMIT

    def __init__(self, document):
        self.document = document
        self.saved = document
        self.undo_stack = []
        self.redo_stack = []
        self._before = None
        self.selection = None
        self.floating_colors = None
        self.move_offset = (0, 0)

    @property
    def dirty(self):
        return self.document != self.saved

    def begin(self):
        if self._before is None:
            self._before = self.document

    def commit(self):
        if self._before is not None and self.document != self._before:
            record(self.undo_stack, self.redo_stack, self._before, self.LIMIT)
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
        if color[3] and self.document.canvas_mode == 'dynamic':
            points = list(points)
            shift = self._grow_to_include(points)
            if shift is None:
                return
            if shift != (0, 0):
                points = [(x + shift[0], y + shift[1]) for x, y in points]
        doc = self.document
        changed_rows = {}
        palette = doc.palette
        symbol = None
        for x, y in points:
            if 0 <= x < doc.width and 0 <= y < doc.height and doc.palette[doc.pixels[y][x]] != color:
                if symbol is None:
                    palette = dict(doc.palette)
                    symbol = self._symbol(palette, color)
                if y not in changed_rows:
                    changed_rows[y] = list(doc.pixels[y])
                changed_rows[y][x] = symbol
        if not changed_rows:
            return

        rows = list(doc.pixels)
        for y, row in changed_rows.items():
            rows[y] = ''.join(row)
        self.document = replace(doc, palette=palette, pixels=tuple(rows))

    def stroke(self, start, end, color):
        self._apply(line_points(start, end), color)

    def draw_shape(self, tool, start, end, color):
        self._apply(shape_points(tool, start, end), color)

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
        self.floating_colors = None
        self.move_offset = (0, 0)

    def preview_move(self, dx, dy):
        if self.selection is None:
            return
        self.move_offset = (dx, dy)

    def selection_colors(self):
        if self.selection is None:
            return None
        if self.floating_colors is not None:
            return self.floating_colors
        x0, y0, x1, y1 = self.selection
        return tuple(tuple(self.document.palette[self.document.pixels[y][x]] for x in range(x0, x1))
                     for y in range(y0, y1))

    def _grow_to_include(self, points):
        doc = self.document
        x0, y0 = doc.canvas_origin
        current = canvas_bounds('2D', doc.canvas_mode, (doc.width, doc.height), (x0, y0))
        expanded = enclosing_canvas(current, ((x + x0, y + y0) for x, y in points))
        if expanded == current:
            return 0, 0
        try:
            canvas_bounds('2D', doc.canvas_mode, expanded['size'], expanded['origin'])
        except ValueError:
            return None
        self.document = self._reframe(expanded)
        return x0 - expanded['origin'][0], y0 - expanded['origin'][1]

    def _grow_for_colors(self, origin, colors):
        if self.document.canvas_mode != 'dynamic':
            return 0, 0
        return self._grow_to_include(
            (origin[0] + x, origin[1] + y)
            for y, row in enumerate(colors) for x, color in enumerate(row) if color[3])

    def _apply_colors(self, origin, colors, *, overlay=False):
        doc = self.document
        rows = [list(row) for row in doc.pixels]
        palette = dict(doc.palette)
        symbols = {}
        for y, row in enumerate(colors):
            for x, color in enumerate(row):
                px, py = origin[0] + x, origin[1] + y
                if 0 <= px < doc.width and 0 <= py < doc.height and (not overlay or color[3]):
                    if color not in symbols:
                        symbols[color] = self._symbol(palette, color)
                    rows[py][px] = symbols[color]
        self.document = replace(doc, palette=palette, pixels=tuple(''.join(row) for row in rows))

    def delete_selection(self):
        if self.floating_colors is not None:
            self.finish_selection(cancel=True)
            return
        if self.selection is None:
            return
        x0, y0, x1, y1 = self.selection
        self.begin()
        self._apply(((x, y) for y in range(y0, y1) for x in range(x0, x1)), TRANSPARENT)
        self.commit()

    def delete_outside_selection(self):
        if self.selection is None:
            return
        x0, y0, x1, y1 = self.selection
        self.begin()
        self._apply(((x, y) for y in range(self.document.height) for x in range(self.document.width)
                     if not (x0 <= x < x1 and y0 <= y < y1)), TRANSPARENT)
        self.commit()

    def paste_selection(self, colors, origin=None):
        if not colors or not colors[0]:
            return
        width, height = len(colors[0]), len(colors)
        if origin is None:
            if self.selection is None:
                origin = (0, 0)
            else:
                origin = (self.selection[0] + 1, self.selection[1] + 1)
        self.begin()
        shift = self._grow_for_colors(origin, colors)
        if shift is None:
            self.commit()
            return
        origin = (origin[0] + shift[0], origin[1] + shift[1])
        self._apply_colors(origin, colors)
        self.commit()
        self.select(origin, (origin[0] + width - 1, origin[1] + height - 1))

    def float_selection(self, colors):
        if not colors or not colors[0]:
            return
        width, height = len(colors[0]), len(colors)
        if self.selection is None:
            x, y = 0, 0
        else:
            x, y = self.selection[:2]
            dx, dy = self.move_offset
            x, y = x + dx + 1, y + dy + 1
        doc = self.document
        if doc.canvas_mode == 'fixed':
            x = max(0, min(x, doc.width - width))
            y = max(0, min(y, doc.height - height))
        ox, oy = doc.canvas_origin
        self.finish_selection()
        new_x, new_y = self.document.canvas_origin
        x, y = x + ox - new_x, y + oy - new_y
        self.selection = (x, y, x + width, y + height)
        self.floating_colors = colors
        self.move_offset = (0, 0)

    def resize_bounds(self, width, height, anchor, mode):
        doc = self.document
        horizontal, vertical = anchor
        x = {'left': 0, 'center': (doc.width - width + 1) // 2, 'right': doc.width - width}[horizontal]
        y = {'top': 0, 'center': (doc.height - height + 1) // 2, 'bottom': doc.height - height}[vertical]
        ox, oy = doc.canvas_origin
        return canvas_bounds('2D', mode, (width, height), (ox + x, oy + y))

    def cropped_pixel_count(self, bounds):
        doc = self.document
        ox, oy = doc.canvas_origin
        return sum(bool(doc.palette[symbol][3]) and not contains(bounds, (ox + x, oy + y))
                   for y, row in enumerate(doc.pixels) for x, symbol in enumerate(row))

    def _reframe(self, bounds):
        doc = self.document
        ox, oy = doc.canvas_origin
        left, top = bounds['origin']
        width, height = bounds['size']
        metadata = {**doc.metadata, 'canvas_bounds': bounds}
        if (ox, oy, doc.width, doc.height) == (left, top, width, height):
            return replace(doc, metadata=metadata)

        palette = dict(doc.palette)
        transparent = self._symbol(palette, TRANSPARENT)
        blank = transparent * width
        rows = [blank] * height
        start = max(left, ox)
        end = min(left + width, ox + doc.width)
        if start < end:
            prefix, suffix = blank[:start - left], blank[end - left:]
            previous = None
            for y in range(max(top, oy), min(top + height, oy + doc.height)):
                row = doc.pixels[y - oy]
                if row != previous:
                    reframed = prefix + row[start - ox:end - ox] + suffix
                    previous = row
                rows[y - top] = reframed
        return replace(doc, width=width, height=height, palette=palette,
                       pixels=tuple(rows), metadata=metadata)

    def resize_canvas(self, width, height, anchor=("center", "center"), *, mode=None):
        """Resize relative to a 3x3 anchor while preserving world coordinates."""
        doc = self.document
        if mode is None and (width, height) == (doc.width, doc.height):
            return
        try:
            bounds = self.resize_bounds(width, height, anchor, mode or doc.canvas_mode)
        except KeyError as exc:
            raise ValueError('Invalid resize anchor') from exc
        self.finish_selection(cancel=True)
        self.begin()
        self.document = self._reframe(bounds)
        self.commit()

    def finish_selection(self, cancel=False):
        floating = self.floating_colors is not None
        if not cancel and self.selection is not None and (floating or self.move_offset != (0, 0)):
            colors = self.selection_colors()
            x0, y0, x1, y1 = self.selection
            self.begin()
            destination = (x0 + self.move_offset[0], y0 + self.move_offset[1])
            shift = self._grow_for_colors(destination, colors)
            if shift is not None:
                dx, dy = shift
                if not floating:
                    self._apply(((x + dx, y + dy) for y in range(y0, y1) for x in range(x0, x1)),
                                TRANSPARENT)
                self._apply_colors((destination[0] + dx, destination[1] + dy), colors, overlay=floating)
            self.commit()
        elif self._before is not None:
            self._before = None
        self.selection = None
        self.floating_colors = None
        self.move_offset = (0, 0)

    def undo(self):
        if self.floating_colors is not None:
            self.finish_selection(cancel=True)
            return
        self.finish_selection(cancel=True)
        _, self.document = step(self.undo_stack, self.redo_stack, self.document)

    def redo(self):
        self.finish_selection(cancel=True)
        _, self.document = step(self.undo_stack, self.redo_stack, self.document, forward=True)
