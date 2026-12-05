"""Shared snapshot history primitives for independent document models."""
DEFAULT_LIMIT = 50


def record(undo, redo, before, limit=DEFAULT_LIMIT):
    """Record one completed command and discard the abandoned redo branch."""
    if limit < 1:
        raise ValueError("History limit must be positive")
    undo.append(before)
    del undo[:-limit]
    redo.clear()


def step(undo, redo, current, *, forward=False):
    """Return (changed, snapshot); callers own snapshot creation and restoration."""
    source, target = (redo, undo) if forward else (undo, redo)
    if not source:
        return False, current
    target.append(current)
    return True, source.pop()
