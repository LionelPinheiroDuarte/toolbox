"""The `x tests` timeline's geometry: where a run's bar goes and how long it
is, and the clock labels above them. Pure functions, no Textual, so they are
tested on their own.

The window is a sliding one that ends at "now", `span` seconds wide, drawn
over `width` cells. A bar is (first cell, cells done, cells still growing).
"""
import math
import re
import time

SPANS = (900, 3600, 3 * 3600, 86400)  # what + and - step through
DEFAULT_SPAN = 3600
# the axis's label every so often, per span
TICK = {900: 300, 3600: 900, 3 * 3600: 1800, 86400: 3 * 3600}


def zoom(span, step):
    """The next span in or out (step -1 / +1), stopping at the ends."""
    i = SPANS.index(span) if span in SPANS else SPANS.index(DEFAULT_SPAN)
    return SPANS[max(0, min(len(SPANS) - 1, i + step))]


def bar(start, end, now, span, width, fraction=None):
    """(first cell, done cells, growing cells) of a run that started at
    <start> and ended at <end> (None: still running), or None when it ended
    before the window. Always at least one cell wide, never past now. For a
    run in progress, <fraction> (0..1) of the bar is drawn as done."""
    left = now - span
    stop = now if end is None else min(end, now)
    if stop < left:
        return None
    begin = max(start, left)
    col = min(width - 1, int((begin - left) / span * width))
    last = min(width, math.ceil((stop - left) / span * width))
    length = max(1, last - col)
    if end is not None:
        return col, length, 0
    done = round(length * fraction) if fraction is not None else 0
    return col, done, length - done


def fraction(summary):
    """How far a run in progress has got, from its summary's progress: "6/17"
    (the 6th is running, so 5 are done), "44%". None when it does not say."""
    p = (summary or {}).get("progress") or ""
    m = re.fullmatch(r"(\d+)/(\d+)", p)
    if m and int(m.group(2)):
        return max(0, int(m.group(1)) - 1) / int(m.group(2))
    m = re.fullmatch(r"(\d+)%", p)
    if m:
        return int(m.group(1)) / 100
    return None


def axis(now, span, width):
    """<width> characters with a clock label (HH:MM) over the cell of each
    tick of the window, on the local clock. A label that would run past the
    end or into the previous one is left out."""
    step = TICK.get(span, max(60, span // 4))
    left = now - span
    offset = time.localtime(left).tm_gmtoff
    t = math.ceil((left + offset) / step) * step - offset
    cells = [" "] * width
    free = 0  # first cell a label may use
    while t <= now:
        col = int((t - left) / span * width)
        label = time.strftime("%H:%M", time.localtime(t))
        if col >= free and col + len(label) <= width:
            cells[col:col + len(label)] = label
            free = col + len(label) + 1
        t += step
    return "".join(cells)


def before(start, now):
    """The text that stands in for a bar when the run is out of the window."""
    t, today = time.localtime(start), time.localtime(now)
    fmt = "%H:%M" if t[:3] == today[:3] else "%d/%m %H:%M"
    return "◂ " + time.strftime(fmt, t)
