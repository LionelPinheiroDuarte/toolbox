"""`x tests` popup, headless (Textual's Pilot): rows, detail, zoom, filter,
stop. Skipped where Textual is not installed (it is an optional extra)."""
import asyncio
import os
import signal

import pytest

pytest.importorskip("textual")

import json  # noqa: E402
from pathlib import Path  # noqa: E402

from x.commands.tests import app as app_mod  # noqa: E402
from x.commands.tests import ci, runs  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures" / "tests"

NOW = 1_000_000_000.0


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(runs, "RUNS", str(tmp_path / "runs"))
    monkeypatch.setattr(ci, "CACHE", str(tmp_path / "ci.json"))
    return tmp_path


class FakeGh:
    """Stands in for subprocess.run: records the calls, succeeds."""
    def __init__(self):
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append(argv)
        return type("P", (), {"returncode": 0, "stdout": "", "stderr": ""})()


def record(run_id, **kw):
    r = {"id": run_id, "repo": "bapix", "dir": "/tmp", "branch": "feat/album", "kind": "jest",
         "cmd": ["npx", "jest"], "by": "me", "started": NOW - 1800, "pid": 1}
    r.update(kw)
    runs.write(r)
    return r


def play(coro_fn, size=(120, 36), **kw):
    kw.setdefault("ci_refresh", None)  # no gh in tests, unless asked for
    kw.setdefault("ci_jobs", None)

    async def main():
        app = app_mod.TestsApp(now=lambda: NOW, **kw)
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
    gh = FakeGh()

    async def check(app, pilot):
        await pilot.press("r")
        await pilot.pause()
        argv = gh.calls[-1]
        assert argv[:2] == ["tmux", "new-window"] and argv[argv.index("-c") + 1] == "/repo/bapix"
        assert argv[-1].startswith("x tests track -- npx jest 'src/a b';")
    play(check, gh=gh)


def test_empty_says_how_runs_get_there(state):
    async def check(app, pilot):
        assert "No test run recorded yet" in text_of(app, "#detail")
    play(check)


# --- CI ----------------------------------------------------------------------

def ci_run(i, status="failed", started=NOW - 900, ended=NOW - 800):
    return {"id": f"ci-me/bapix-{i}", "source": "ci", "kind": "CI", "repo": "bapix",
            "nwo": "me/bapix", "run_id": i, "workflow": "CI", "branch": "main",
            "title": "commit 1", "event": "push", "url": f"https://github.com/me/bapix/{i}",
            "status": status, "started": started,
            "ended": None if status == "running" else ended}


def with_cache(*ci_runs, fetched=NOW):
    ci.write_cache(list(ci_runs), {}, now=fetched)


def test_ci_runs_sit_with_the_local_ones_and_tab_splits_them(state):
    record("local", started=NOW - 1000, ended=NOW - 990, exit=0)
    with_cache(ci_run(1, started=NOW - 900))

    async def check(app, pilot):
        rows = lambda: [str(k.value) for k in app.query_one("#runs").rows]  # noqa: E731
        assert rows() == ["local", "ci-me/bapix-1"]
        await pilot.press("tab")  # local
        assert rows() == ["local"]
        await pilot.press("tab")  # CI
        assert rows() == ["ci-me/bapix-1"]
        await pilot.press("tab")  # all again
        assert len(rows()) == 2
    play(check)


def test_the_jobs_of_the_selected_ci_run(state):
    with_cache(ci_run(1))
    jobs = json.loads((FIXTURES / "gh-jobs-failed.json").read_text())

    async def check(app, pilot):
        await pilot.pause(0.3)
        await pilot.pause()
        text = str(app.query_one("#detail").render())
        assert "commit 1" in text and "https://github.com/me/bapix/1" in text
        assert "● Lint · Typecheck · Test" in text
    play(check, ci_jobs=lambda run: jobs)


def test_rerun_a_failed_ci_run_asks_first(state):
    with_cache(ci_run(7))
    gh = FakeGh()

    async def check(app, pilot):
        await pilot.press("r")
        await pilot.pause()
        await pilot.press("n")
        await pilot.pause()
        assert gh.calls == []
        await pilot.press("r", "y")
        await pilot.pause(0.3)
        assert gh.calls == [["gh", "run", "rerun", "7", "--failed", "-R", "me/bapix"]]
    play(check, gh=gh)


def test_a_passed_ci_run_is_not_run_again(state):
    with_cache(ci_run(7, status="passed"))
    gh = FakeGh()

    async def check(app, pilot):
        await pilot.press("r")
        await pilot.pause()
        assert gh.calls == [] and len(app.screen_stack) == 1  # no question either
    play(check, gh=gh)


def test_stop_a_ci_run_cancels_it(state):
    with_cache(ci_run(9, status="running", started=NOW - 60))
    gh = FakeGh()

    async def check(app, pilot):
        await pilot.press("x")
        await pilot.pause(0.3)
        assert gh.calls == [["gh", "run", "cancel", "9", "-R", "me/bapix"]]
    play(check, gh=gh)


def test_o_opens_the_ci_run_on_github(state):
    with_cache(ci_run(5))
    gh = FakeGh()

    async def check(app, pilot):
        await pilot.press("o")
        await pilot.pause()
        assert gh.calls == [["gh", "run", "view", "5", "-R", "me/bapix", "--web"]]
    play(check, gh=gh)


def test_ci_is_fetched_when_the_cache_is_old_not_when_fresh(state):
    calls = []

    def refresh(repos):
        calls.append(repos)
        ci.write_cache([], {}, now=NOW)

    async def check(app, pilot):
        await pilot.pause(0.3)
        assert calls == [["bapix"]]  # no cache yet: fetched once, with what discover gave
        app.tick_ci()  # the cache is fresh now
        await pilot.pause(0.3)
        assert len(calls) == 1
    play(check, ci_refresh=refresh, ci_discover=lambda: ["bapix"])


def test_the_ci_tab_says_what_is_watched_when_empty(state):
    async def check(app, pilot):
        await pilot.pause(0.3)
        await pilot.press("tab", "tab")
        text = str(app.query_one("#detail").render())
        assert "No CI run in the last 24 h" in text and "bapix" in text
    play(check, ci_refresh=lambda repos: ci.write_cache([], {}, now=NOW),
         ci_discover=lambda: [{"repo": "bapix", "nwo": "me/bapix", "workflows": ["CI"]}])
