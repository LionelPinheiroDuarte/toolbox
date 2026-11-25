"""The test runs `x tests track` records: one JSON file per run in
$XDG_STATE_HOME/tests/runs/, its log beside it (<id>.log).

One file per run rather than one shared list: a run is written at its start
and again at its end, and several can be in progress at once. Each file is
replaced atomically, so no lock is needed and a reader never sees half a
record.
"""
import json
import os
import secrets
import signal
import time

from x.utils.popup import HOME

RUNS = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.join(HOME, ".local", "state"),
                    "tests", "runs")
MAX_AGE = 7 * 86400
KEEP = 50
# exit codes of a run stopped on purpose: ctrl-c (SIGINT), kill (SIGTERM)
STOPPED = {128 + signal.SIGINT, 128 + signal.SIGTERM}


def new_id(now=None):
    now = time.time() if now is None else now
    return time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + "-" + secrets.token_hex(2)


def path(run_id, ext="json"):
    return os.path.join(RUNS, f"{run_id}.{ext}")


def write(run):
    os.makedirs(RUNS, exist_ok=True)
    tmp = path(run["id"], "json.tmp")
    with open(tmp, "w") as f:
        json.dump(run, f, ensure_ascii=False)
    os.replace(tmp, path(run["id"]))


def load():
    """Every recorded run, newest first; a file that does not read is skipped."""
    try:
        names = [n for n in os.listdir(RUNS) if n.endswith(".json")]
    except OSError:
        return []
    out = []
    for name in names:
        try:
            with open(os.path.join(RUNS, name)) as f:
                run = json.load(f)
            if isinstance(run, dict) and "id" in run:
                out.append(run)
        except (OSError, ValueError):
            continue
    return sorted(out, key=lambda r: r.get("started", 0), reverse=True)


def read_log(run_id):
    try:
        with open(path(run_id, "log"), "rb") as f:
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


def pid_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (OSError, TypeError):
        return False
    return True


def status(run, alive=pid_alive):
    """running, passed, failed, stopped (ctrl-c, the popup's stop), or lost: no
    end recorded and the wrapper is gone (SIGKILL, terminal closed). A CI
    run (source "ci") carries its own."""
    if run.get("source") == "ci":
        return run.get("status", "lost")
    if run.get("ended") is None:
        return "running" if alive(run.get("pid")) else "lost"
    code = run.get("exit")
    if code == 0:
        return "passed"
    return "stopped" if code in STOPPED else "failed"


def prune(now=None, alive=pid_alive):
    """Drop finished runs older than MAX_AGE, and all but the KEEP newest.
    A run in progress is never dropped."""
    now = time.time() if now is None else now
    kept = 0
    for run in load():
        busy = status(run, alive) == "running"
        too_old = now - run.get("started", 0) > MAX_AGE
        if busy or (not too_old and kept < KEEP):
            kept += 1
            continue
        for ext in ("json", "log"):
            try:
                os.remove(path(run["id"], ext))
            except OSError:
                pass


def duration(seconds):
    """6s, 48s, 3m12, 1h05."""
    s = int(seconds)
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m{s % 60:02}"
    return f"{s // 3600}h{s % 3600 // 60:02}"
