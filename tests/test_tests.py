"""`x tests`: the log parsers (against real logs in fixtures/tests/), the run
records and the wrapper."""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from x.commands.tests import parse, runs, track

FIXTURES = Path(__file__).parent / "fixtures" / "tests"


def fixture(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


# --- clean -----------------------------------------------------------------

def test_clean_strips_colours_and_cursor_moves():
    assert parse.clean("\x1b[1m\x1b[31m FAIL \x1b[39m\x1b[22m ok\x1b[?2026h") == " FAIL  ok"


def test_clean_treats_a_jump_to_the_first_column_as_a_carriage_return():
    assert parse.clean("Determining...\x1b[999D\x1b[K FAIL a.test.js\n") == " FAIL a.test.js\n"


def test_clean_keeps_what_a_carriage_return_left_on_screen():
    assert parse.clean("RUNS a.test.js\rPASS a.test.js\r\nnext\r\n") == "PASS a.test.js\nnext\n"


# --- sniff -----------------------------------------------------------------

@pytest.mark.parametrize("name, kind", [
    ("jest-fail.log", "jest"), ("jest-pass.log", "jest"), ("jest-tty.log", "jest"),
    ("jest-broken.log", "jest"), ("pytest-fail.log", "pytest"), ("pytest-pass-q.log", "pytest"),
    ("playwright-fail.log", "playwright"), ("maestro-flow-fail.log", "maestro"),
    ("maestro-flow-pass.log", "maestro"), ("e2e-runner.log", "maestro"),
])
def test_sniff_tells_the_tool_from_its_output(name, kind):
    assert parse.sniff(fixture(name)) == kind


def test_sniff_gives_up_on_other_output():
    assert parse.sniff("hello\nworld\n") is None


@pytest.mark.parametrize("argv, kind", [
    (["npx", "jest", "src/album"], "jest"),
    (["jest"], "jest"),
    (["/repo/node_modules/.bin/jest", "--ci"], "jest"),
    (["pytest", "-q"], "pytest"),
    (["python", "-m", "pytest"], "pytest"),
    (["python3", "-m", "pytest", "tests"], "pytest"),
    (["maestro", "test", "e2e/flows/04b-album.yaml"], "maestro"),
    (["npx", "playwright", "test"], "playwright"),
    (["NODE_OPTIONS=--x", "jest"], "jest"),
    (["npm", "test"], None),
    (["scripts/e2e", "--changed"], None),
    (["ls"], None),
])
def test_kind_from_the_command(argv, kind):
    assert parse.kind_of(argv) == kind


# --- jest ------------------------------------------------------------------

def test_jest_failures_and_counts():
    s = parse.parse("jest", fixture("jest-fail.log"), finished=True)
    assert (s["passed"], s["failed"], s["skipped"], s["total"]) == (3, 2, 1, 6)
    assert s["failures"] == ["AlbumScreen › renames an album", "AlbumScreen › deletes after confirm"]


def test_jest_from_a_terminal_reads_the_same():
    s = parse.parse("jest", fixture("jest-tty.log"), finished=True)
    assert (s["passed"], s["failed"], s["total"]) == (3, 2, 6)
    assert s["failures"] == ["AlbumScreen › renames an album", "AlbumScreen › deletes after confirm"]


def test_jest_all_passed():
    s = parse.parse("jest", fixture("jest-pass.log"), finished=True)
    assert (s["passed"], s["failed"], s["total"]) == (2, 0, 2)
    assert s["failures"] == []


def test_jest_suite_that_failed_to_run_is_named_after_its_file():
    s = parse.parse("jest", fixture("jest-broken.log"), finished=True)
    assert s["failures"] == ["./broken.test.js: Test suite failed to run"]


def test_jest_in_progress_counts_the_suites_done():
    text = "PASS ./a.test.js\nFAIL ./b.test.js\n  ● B › breaks\n"
    s = parse.parse("jest", text)
    assert s["failures"] == ["B › breaks"]
    assert s["current"] == "2 suites"


# --- pytest ----------------------------------------------------------------

def test_pytest_failures_errors_and_counts():
    s = parse.parse("pytest", fixture("pytest-fail.log"), finished=True)
    # an error counts as a failure: something to look at
    assert (s["passed"], s["failed"], s["skipped"], s["total"]) == (2, 3, 1, 6)
    assert s["failures"] == [
        "tests/test_signup.py::test_rejects_a_duplicate",
        "tests/test_signup.py::test_limits[2]",
        "tests/test_signup.py::test_error_in_fixture",
    ]


def test_pytest_quiet_summary_line():
    s = parse.parse("pytest", fixture("pytest-pass-q.log"), finished=True)
    assert (s["passed"], s["failed"], s["total"]) == (1, 0, 1)


def test_pytest_in_progress_shows_the_percentage():
    s = parse.parse("pytest", "collected 9 items\n\ntests/a.py ..F.  [ 44%]\n")
    assert s["progress"] == "44%"


# --- playwright ------------------------------------------------------------

def test_playwright_failures_and_counts():
    s = parse.parse("playwright", fixture("playwright-fail.log"), finished=True)
    assert (s["passed"], s["failed"], s["skipped"], s["total"]) == (1, 2, 1, 4)
    assert s["failures"] == ["navigation › switches to French", "footer has the year"]


def test_playwright_in_progress():
    text = ("Running 4 tests using 1 worker\n"
            "  ✓  1 [chromium] › tests/a.spec.js:3:3 › a (13ms)\n"
            "  ✘  2 [chromium] › tests/a.spec.js:4:3 › b (14ms)\n")
    s = parse.parse("playwright", text)
    assert s["progress"] == "2/4"


# --- maestro ---------------------------------------------------------------

def test_maestro_flow_that_failed():
    s = parse.parse("maestro", fixture("maestro-flow-fail.log"), finished=True)
    assert (s["passed"], s["failed"], s["total"]) == (0, 1, 1)
    assert s["failures"] == ["04a Home and launch sheet"]
    assert s["error"] == 'Assertion is false: "Nouvel album" is visible'


def test_maestro_flow_that_passed():
    s = parse.parse("maestro", fixture("maestro-flow-pass.log"), finished=True)
    assert (s["passed"], s["failed"], s["total"]) == (1, 0, 1)


def test_maestro_flow_in_progress_shows_the_flow():
    text = "\n".join(fixture("maestro-flow-pass.log").splitlines()[:6])
    s = parse.parse("maestro", text)
    assert s["current"] == "02b Review measurement steppers"
    assert "passed" not in s


def test_bapix_e2e_runner():
    s = parse.parse("maestro", fixture("e2e-runner.log"), finished=True)
    assert (s["passed"], s["failed"], s["total"]) == (15, 2, 17)
    assert s["failures"] == ["06e-import-damaged", "07a-settings-capture @2.0"]


def test_bapix_e2e_runner_in_progress():
    lines = fixture("e2e-runner.log").splitlines()
    cut = next(i for i, l in enumerate(lines) if l.startswith("6/17 06f-import-replace 1.0 running"))
    s = parse.parse("maestro", "\n".join(lines[:cut + 1]))
    assert s["progress"] == "6/17"
    assert s["current"] == "06f-import-replace"
    assert (s["passed"], s["failed"]) == (4, 1)


# --- the summary line ------------------------------------------------------

@pytest.mark.parametrize("summary, status, text", [
    ({"passed": 40, "failed": 2, "total": 42}, "failed", "2 failed · 40 passed"),
    ({"passed": 87, "failed": 0, "total": 87}, "passed", "87 passed"),
    ({"progress": "6/17", "current": "06f-import-replace"}, "running", "6/17 · 06f-import-replace"),
    ({"current": "2 suites"}, "running", "2 suites"),
    ({}, "failed", ""),
])
def test_summary_line(summary, status, text):
    assert parse.line(summary, status) == text


# --- records ---------------------------------------------------------------

@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(runs, "RUNS", str(tmp_path / "runs"))
    return tmp_path / "runs"


def record(**kw):
    r = {"id": kw.pop("id", runs.new_id()), "repo": "bapix", "kind": "jest", "cmd": ["jest"],
         "by": "me", "started": 1000.0, "pid": 1}
    r.update(kw)
    return r


def test_write_then_load(state):
    runs.write(record(id="a", started=1.0))
    runs.write(record(id="b", started=2.0))
    assert [r["id"] for r in runs.load()] == ["b", "a"]


def test_load_skips_a_broken_record(state):
    runs.write(record(id="a"))
    (state / "b.json").write_text("{not json")
    assert [r["id"] for r in runs.load()] == ["a"]


@pytest.mark.parametrize("fields, alive, status", [
    ({"ended": 2.0, "exit": 0}, False, "passed"),
    ({"ended": 2.0, "exit": 1}, False, "failed"),
    ({"ended": 2.0, "exit": 130}, False, "stopped"),
    ({}, True, "running"),
    ({}, False, "lost"),
])
def test_status(fields, alive, status):
    assert runs.status(record(**fields), alive=lambda pid: alive) == status


def test_prune_drops_old_runs_and_keeps_fifty(state):
    now = 100 * 86400.0
    runs.write(record(id="old", started=now - 8 * 86400, ended=1, exit=0))
    for i in range(52):
        runs.write(record(id=f"r{i:02}", started=now - i, ended=1, exit=0))
    (state / "r51.log").write_text("log")
    runs.prune(now=now)
    ids = {r["id"] for r in runs.load()}
    assert len(ids) == 50 and "old" not in ids and "r50" not in ids
    assert not (state / "r51.log").exists()


def test_prune_never_drops_a_run_in_progress(state):
    now = 100 * 86400.0
    runs.write(record(id="busy", started=now - 9 * 86400, pid=os.getpid()))
    runs.prune(now=now)
    assert [r["id"] for r in runs.load()] == ["busy"]


@pytest.mark.parametrize("seconds, text", [
    (6, "6s"), (48.6, "48s"), (192, "3m12"), (3900, "1h05"),
])
def test_duration(seconds, text):
    assert runs.duration(seconds) == text


# --- the wrapper -----------------------------------------------------------

def run_track(tmp_path, *argv, env=None):
    """`x tests track` in a child process (it is meant to be one), its
    records under tmp_path."""
    e = dict(os.environ, XDG_STATE_HOME=str(tmp_path), **(env or {}))
    e.pop("CLAUDECODE", None)
    e.update(env or {})
    code = ("import sys; from x.commands.tests import track; "
            "sys.exit(track.track(sys.argv[1:]))")
    return subprocess.run([sys.executable, "-c", code, *argv], capture_output=True, text=True,
                          env=e, cwd=tmp_path, timeout=30)


def only_record(tmp_path):
    files = list((tmp_path / "tests" / "runs").glob("*.json"))
    assert len(files) == 1
    return json.loads(files[0].read_text())


def test_track_passes_output_and_exit_code_through(tmp_path):
    p = run_track(tmp_path, sys.executable, "-c", "print('hello'); raise SystemExit(3)")
    assert p.stdout == "hello\n" and p.returncode == 3
    r = only_record(tmp_path)
    assert r["exit"] == 3 and r["ended"] >= r["started"] and r["by"] == "me"
    assert (tmp_path / "tests" / "runs" / f"{r['id']}.log").read_text() == "hello\n"


def test_track_records_the_summary(tmp_path):
    log = FIXTURES / "pytest-fail.log"
    p = run_track(tmp_path, "sh", "-c", f"cat '{log}'; exit 1")
    r = only_record(tmp_path)
    assert p.returncode == 1
    assert r["kind"] == "pytest" and r["summary"]["failed"] == 3


def test_track_knows_claude(tmp_path):
    run_track(tmp_path, "true", env={"CLAUDECODE": "1"})
    assert only_record(tmp_path)["by"] == "claude"


def test_track_command_not_found(tmp_path):
    p = run_track(tmp_path, "no-such-command-x")
    assert p.returncode == 127 and "no-such-command-x" in p.stderr
    assert only_record(tmp_path)["exit"] == 127


def test_track_passes_sigint_on_to_the_command(tmp_path):
    e = dict(os.environ, XDG_STATE_HOME=str(tmp_path))
    code = ("import sys; from x.commands.tests import track; "
            "sys.exit(track.track(sys.argv[1:]))")
    p = subprocess.Popen([sys.executable, "-c", code, "sleep", "30"], env=e, cwd=tmp_path,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 10
    while time.time() < deadline and not list((tmp_path / "tests" / "runs").glob("*.json")):
        time.sleep(0.05)
    time.sleep(0.3)
    p.send_signal(signal.SIGINT)
    assert p.wait(timeout=10) == 128 + signal.SIGINT
    assert only_record(tmp_path)["exit"] == 128 + signal.SIGINT


def test_track_stops_a_command_started_in_the_background(tmp_path):
    """A shell's background job inherits SIGINT ignored: the group must still
    stop on SIGINT, which is what the popup sends."""
    e = dict(os.environ, XDG_STATE_HOME=str(tmp_path))
    code = ("import signal, sys; signal.signal(signal.SIGINT, signal.SIG_IGN); "
            "from x.commands.tests import track; sys.exit(track.track(sys.argv[1:]))")
    p = subprocess.Popen([sys.executable, "-c", code, "sleep", "30"], env=e, cwd=tmp_path,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 10
    while time.time() < deadline:
        recs = list((tmp_path / "tests" / "runs").glob("*.json"))
        if recs and "pgid" in json.loads(recs[0].read_text()):
            break
        time.sleep(0.05)
    time.sleep(0.3)
    os.killpg(only_record(tmp_path)["pgid"], signal.SIGINT)
    assert p.wait(timeout=10) == 128 + signal.SIGINT


def test_track_in_a_terminal_keeps_it_a_terminal(tmp_path):
    """Run under `script` so stdout is a tty: the command must see one too."""
    e = dict(os.environ, XDG_STATE_HOME=str(tmp_path))
    inner = (f"{sys.executable} -c 'import sys; from x.commands.tests import track; "
             f"sys.exit(track.track(sys.argv[1:]))' "
             f"{sys.executable} -c 'import sys; print(sys.stdout.isatty())'")
    subprocess.run(["script", "-qec", inner, "/dev/null"], env=e, cwd=tmp_path,
                   capture_output=True, timeout=30)
    r = only_record(tmp_path)
    assert (tmp_path / "tests" / "runs" / f"{r['id']}.log").read_text().strip() == "True"
