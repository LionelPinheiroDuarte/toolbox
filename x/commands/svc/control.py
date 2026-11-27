"""`x svc up`, `down` and `open` (decisions 8 and 12 of docs/features/svc.md).

Nothing here ever signals a PID: a port held by a process we did not start
is refused, and `down` only acts on our own window (C-c, then kill-window).
"""
import os
import subprocess
import sys
import time

from x.commands.claude.projects import session_name
from x.commands.svc import PREFIX, config, listener, port_open, status, windows
from x.utils.popup import github_dir, run, tmux

# holds a new window while remain-on-exit is set on it, so a command that
# dies at once still leaves its window, with the error, to read
PLACEHOLDER = "sleep 2147483647"
STOP_WAIT = 5


def _fail(message):
    print(message, file=sys.stderr)
    return 1


def _find(project, name):
    """(service, repo, None), or (None, None, the one line to print)."""
    repo = os.path.join(github_dir(), project)
    if not os.path.isfile(os.path.join(repo, config.FILE)):
        return None, None, f"{project}: no {config.FILE} in {repo}"
    services, errors = config.load(repo)
    for s in services:
        if s.name == name:
            return s, os.path.realpath(repo), None
    for e in errors:  # "<file>: <name>.<field>: …" or "<file>: <name>: …"
        if f": {name}." in e or f": {name}: " in e:
            return None, None, e
    return None, None, f"{project}: no service {name} in {config.FILE}"


SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


def _wait(predicate, seconds, label=None):
    """True once <predicate> holds, False past <seconds>. With a label and a
    terminal (the popup's ctrl-u), a spinner on stderr meanwhile."""
    spin = label and sys.stderr.isatty()
    end, i = time.monotonic() + seconds, 0
    try:
        while not predicate():
            if time.monotonic() >= end:
                return False
            if spin:
                print(f"\r{SPINNER[i % len(SPINNER)]} {label}", end="", file=sys.stderr, flush=True)
                i += 1
            time.sleep(0.1)
        return True
    finally:
        if spin:
            print("\r\033[K", end="", file=sys.stderr, flush=True)


def _window(session, name):
    """The id of <session>'s `svc:<name>` window, or None. By id, since a
    target like hub:svc:api would split on the second colon."""
    out = run("tmux", "list-windows", "-t", f"={session}", "-F", "#{window_id}|#{window_name}") or ""
    for line in out.splitlines():
        wid, _, wname = line.partition("|")
        if wname == PREFIX + name:
            return wid
    return None


def _new_window(repo, session, s):
    """A `svc:` window in the project's session, created (detached, with the
    @claude_project mark of `x claude projects`) when it does not exist."""
    common = ["-d", "-P", "-F", "#{window_id}", "-n", PREFIX + s.name, "-c", s.dir]
    if tmux("has-session", "-t", f"={session}"):
        wid = run("tmux", "new-window", *common, "-t", f"={session}:", PLACEHOLDER)
    else:
        wid = run("tmux", "new-session", *common, "-s", session, PLACEHOLDER)
        # set-option takes no "=" exact-match prefix; the name was just created
        tmux("set-option", "-t", session, "@claude_project", repo)
    if wid:
        tmux("set-option", "-w", "-t", wid, "remain-on-exit", "on")
    return wid


def _link(s):
    return f"http://localhost:{s.port}{s.url}"


def _taken(label, s, who):
    return _fail(f"{label}: port {s.port} is held by {who or 'a process x did not start'}; refused")


def up(project, name):
    s, repo, error = _find(project, name)
    if error:
        return _fail(error)
    label = f"{s.project}/{s.name}"
    st, who = status(s, windows())
    if st == "port-taken":
        return _taken(label, s, who)
    if st in ("down", "crashed"):
        session = session_name(repo)
        wid = _new_window(repo, session, s) if st == "down" else _window(session, s.name)
        env = [a for k, v in s.env.items() for a in ("-e", f"{k}={v}")]
        if not wid or not tmux("respawn-pane", "-k", "-t", wid, "-c", s.dir, *env, s.cmd):
            return _fail(f"{label}: tmux could not start the window {PREFIX}{s.name}")
        # the age the popup shows
        tmux("set-option", "-w", "-t", wid, "@svc_started", str(int(time.time())))
    # starting: no new process, wait for the port as after a start
    if not _wait(lambda: port_open(s.port), s.timeout, f"{label} :{s.port}"):
        return _fail(f"{label}: still starting after {s.timeout} s, "
                     f"window {PREFIX}{s.name} left running")
    print(f"{label} up {_link(s)}")
    return 0


def down(project, name):
    s, repo, error = _find(project, name)
    if error:
        return _fail(error)
    label = f"{s.project}/{s.name}"
    st, who = status(s, windows())
    if st == "port-taken":
        return _taken(label, s, who)
    if st != "down":
        wid = _window(session_name(repo), s.name)
        if st in ("up", "starting"):
            tmux("send-keys", "-t", wid, "C-c")
            _wait(lambda: not port_open(s.port), STOP_WAIT)
        # SIGHUP to the pane's process group; the last window takes its session along
        tmux("kill-window", "-t", wid)
        if not _wait(lambda: not port_open(s.port), STOP_WAIT):
            return _fail(f"{label}: port {s.port} still open after C-c and kill-window, "
                         f"held by {listener(s.port) or 'an unknown process'}")
    print(f"{label} down")
    return 0


def open_link(project, name):
    s, _, error = _find(project, name)
    if error:
        return _fail(error)
    st, _ = status(s, windows())
    if st != "up":
        return _fail(f"{s.project}/{s.name} is {st}: nothing to open")
    subprocess.Popen(["xdg-open", _link(s)], stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    return 0
