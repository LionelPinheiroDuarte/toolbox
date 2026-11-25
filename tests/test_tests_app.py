"""`x tests` popup, headless (Textual's Pilot): rows, detail, zoom, filter,
stop. Skipped where Textual is not installed (it is an optional extra)."""
import asyncio
import os
import signal

import pytest

pytest.importorskip("textual")

from x.commands.tests import app as app_mod  # noqa: E402
from x.commands.tests import runs  # noqa: E402

NOW = 1_000_000_000.0


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(runs, "RUNS", str(tmp_path / "runs"))
    return tmp_path


def record(run_id, **kw):
    r = {"id": run_id, "repo": "bapix", "dir": "/tmp", "branch": "feat/album", "kind": "jest",
         "cmd": ["npx", "jest"], "by": "me", "started": NOW - 1800, "pid": 1}
    r.update(kw)
    runs.write(r)
    return r


def play(coro_fn, size=(120, 36)):
    async def main():
        app = app_mod.TestsApp(now=lambda: NOW)
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            await coro_fn(app, pilot)
    asyncio.run(main())


def text_of(app, selector):
    return str(app.query_one(selector).render())


def test_rows_oldest_first_and_the_newest_selected(state):
    record("a", started=NOW - 1800, ended=NOW - 1750, exit=0, summary={"passed": 3, "total": 3})
    record("b", started=NOW - 600, ended=NOW - 552, exit=1,
           summary={"passed": 40, "failed": 2, "total": 42,
                    "failures": ["AlbumScreen › renames an album", "AlbumScreen › deletes"]})

    async def check(app, pilot):
        table = app.query_one("#runs")
        assert [str(k.value) for k in table.rows] == ["a", "b"]
        assert table.cursor_row == 1
        detail = text_of(app, "#detail")
        assert "2 failed · 40 passed" in detail
        assert "● AlbumScreen › renames an album" in detail
        await pilot.press("up")
        assert "3 passed" in text_of(app, "#detail")
    play(check)


def test_the_bar_sits_on_the_timeline(state):
    record("a", started=NOW - 1800, ended=NOW - 1200, exit=0)

    async def check(app, pilot):
        cell = app.query_one("#runs").get_row("a")[3]
        width = app.timeline_width()
        # -30 min to -20 min in a 1 h window: from the middle, a sixth wide
        assert cell.plain.index("█") == width // 2
        assert cell.plain.count("█") == pytest.approx(width / 6, abs=1)
    play(check)


def test_zoom_changes_the_window(state):
    record("a", started=NOW - 1800, ended=NOW - 1200, exit=0)

    async def check(app, pilot):
        await pilot.press("+")
        assert app.span == 900
        # out of a 15 min window: the start time stands in for the bar
        assert app.query_one("#runs").get_row("a")[3].plain.startswith("◂ ")
        await pilot.press("-", "-")
        assert app.span == 3 * 3600
    play(check)


def test_filter_keeps_the_matching_runs(state):
    record("a", repo="hub", kind="pytest", ended=NOW - 1700, exit=0)
    record("b", repo="bapix", ended=NOW - 1700, exit=0)

    async def check(app, pilot):
        await pilot.press("slash", "h", "u", "b")
        await pilot.pause()
        assert [str(k.value) for k in app.query_one("#runs").rows] == ["a"]
        await pilot.press("escape")
        await pilot.pause()
        assert len(app.query_one("#runs").rows) == 2
        assert app.is_running  # escape left the filter, not the popup
    play(check)


def test_stop_asks_first_for_a_run_claude_started(state, monkeypatch):
    record("a", started=NOW - 60, by="claude", pid=os.getpid(), pgid=4242)
    sent = []
    monkeypatch.setattr(app_mod.os, "killpg", lambda pg, sig: sent.append((pg, sig)))

    async def check(app, pilot):
        await pilot.press("x")
        await pilot.pause()
        assert sent == []  # not before the answer
        await pilot.press("n")
        await pilot.pause()
        assert sent == []
        await pilot.press("x", "y")
        await pilot.pause()
        assert sent == [(4242, signal.SIGINT)]
    play(check)


def test_stop_my_own_run_right_away(state, monkeypatch):
    record("a", started=NOW - 60, pid=os.getpid(), pgid=4242)
    sent = []
    monkeypatch.setattr(app_mod.os, "killpg", lambda pg, sig: sent.append((pg, sig)))

    async def check(app, pilot):
        await pilot.press("x")
        await pilot.pause()
        assert sent == [(4242, signal.SIGINT)]
    play(check)


def test_rerun_opens_a_tmux_window_in_the_run_folder(state, monkeypatch):
    record("a", ended=NOW - 1700, exit=1, dir="/repo/bapix", cmd=["npx", "jest", "src/a b"])
    monkeypatch.setenv("TMUX", "/tmp/tmux-1000/default,1,0")
    calls = []
    monkeypatch.setattr(app_mod.subprocess, "run", lambda argv, **k: calls.append(argv))

    async def check(app, pilot):
        await pilot.press("r")
        await pilot.pause()
        argv = calls[-1]
        assert argv[:2] == ["tmux", "new-window"] and argv[argv.index("-c") + 1] == "/repo/bapix"
        assert argv[-1].startswith("x tests track -- npx jest 'src/a b';")
    play(check)


def test_empty_says_how_runs_get_there(state):
    async def check(app, pilot):
        assert "No test run recorded yet" in text_of(app, "#detail")
    play(check)
