"""`x tests` popup: the timeline's geometry (pure, no Textual)."""
import time

import pytest

from x.commands.tests import timeline as tl

NOW = 1_000_000_000.0  # any instant: the window is [NOW - span, NOW]


def test_a_finished_run_sits_where_it_ran():
    # 1 h over 60 cells: one cell per minute; ran from -30 min to -20 min
    assert tl.bar(NOW - 1800, NOW - 1200, NOW, 3600, 60) == (30, 10, 0)


def test_a_short_run_is_still_one_cell_wide():
    assert tl.bar(NOW - 1800, NOW - 1799, NOW, 3600, 60) == (30, 1, 0)


def test_a_run_in_progress_grows_to_now():
    col, done, grow = tl.bar(NOW - 600, None, NOW, 3600, 60)
    assert (col, done + grow) == (50, 10)
    assert done == 0  # no idea how far it is


def test_a_run_in_progress_with_its_progress():
    assert tl.bar(NOW - 600, None, NOW, 3600, 60, fraction=0.3) == (50, 3, 7)


def test_a_run_that_started_before_the_window_starts_at_its_edge():
    assert tl.bar(NOW - 7200, NOW - 1800, NOW, 3600, 60) == (0, 30, 0)


def test_a_run_that_ended_before_the_window_has_no_bar():
    assert tl.bar(NOW - 7200, NOW - 3700, NOW, 3600, 60) is None


def test_the_bar_never_spills_past_now():
    col, done, grow = tl.bar(NOW - 5, NOW, NOW, 3600, 60)
    assert col + done + grow <= 60 and done + grow >= 1


@pytest.mark.parametrize("text, fraction", [
    ({"progress": "6/17"}, 5 / 17), ({"progress": "44%"}, 0.44), ({}, None),
    ({"progress": "0/4"}, 0.0), ({"progress": "junk"}, None),
])
def test_fraction_from_the_progress(text, fraction):
    assert tl.fraction(text) == (pytest.approx(fraction) if fraction is not None else None)


def test_zoom_steps_through_the_spans_and_stops_at_the_ends():
    assert tl.zoom(3600, -1) == 900 and tl.zoom(900, -1) == 900
    assert tl.zoom(3600, +1) == 3 * 3600 and tl.zoom(86400, +1) == 86400


def test_the_axis_puts_clock_labels_at_their_time():
    lt = time.localtime(NOW)
    # a "now" on a round quarter, local time: the labels fall on known cells
    now = NOW - (lt.tm_min % 15) * 60 - lt.tm_sec
    axis = tl.axis(now, 3600, 60)
    assert len(axis) == 60
    label = time.strftime("%H:%M", time.localtime(now - 1800))
    assert axis[30:35] == label  # -30 min is the middle cell


def test_the_axis_drops_a_label_that_would_not_fit():
    lt = time.localtime(NOW)
    now = NOW - (lt.tm_min % 15) * 60 - lt.tm_sec
    axis = tl.axis(now, 3600, 60)
    # "now" itself is at the last cell: its label has no room and is left out
    assert time.strftime("%H:%M", time.localtime(now)) not in axis
    assert len(axis) == 60


def test_a_label_for_a_run_before_the_window():
    assert tl.before(NOW - 7200, NOW).startswith("◂ ")
