"""`x svc`: a project's dev services, declared in its `.x-services.toml`,
each run in a `svc:<name>` window of the project's tmux session (the one
`x claude projects` uses). Brief: docs/features/svc.md.

The state of a service crosses two signals: its window (and whether the
pane's process is alive) and a TCP connect to 127.0.0.1:<port>.
"""
import os
import re
import socket
import subprocess
import sys
from typing import NamedTuple

from x.commands.claude.projects import session_name
from x.commands.svc import config, state
from x.utils.popup import github_dir

PREFIX = "svc:"
LISTENER = re.compile(r'users:\(\("([^"]*)",pid=(\d+)')


class Window(NamedTuple):
    id: str
    life: str      # "alive" or "dead": its pane's process
    started: str   # epoch `x svc up` set, "" for a window it did not start


def windows():
    """{(session, service name): Window} of every `svc:` window; {} when no
    tmux server runs. A session name holds no "|" (tmux would accept one,
    but session_name() comes from a repo directory)."""
    try:
        r = subprocess.run(["tmux", "list-windows", "-a", "-F",
                            "#{pane_dead}|#{window_id}|#{@svc_started}|#{session_name}|#{window_name}"],
                           capture_output=True, text=True)
    except OSError:
        return {}
    found = {}
    for line in r.stdout.splitlines() if r.returncode == 0 else []:
        dead, wid, started, session, window = line.split("|", 4)
        if window.startswith(PREFIX):
            found[(session, window[len(PREFIX):])] = Window(wid, "dead" if dead == "1" else "alive",
                                                           started)
    return found


def port_open(port):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
        return True
    except OSError:
        return False


def listener(port):
    """"<command> <pid>" of the process listening on <port>, from `ss`;
    "" when it does not say (another user's process, ss missing)."""
    try:
        r = subprocess.run(["ss", "-Hltnp", f"sport = :{port}"], capture_output=True, text=True)
    except OSError:
        return ""
    m = LISTENER.search(r.stdout)
    return f"{m.group(1)} {m.group(2)}" if m else ""


def window_of(service, wins):
    """<service>'s Window in <wins>, or None. Its session is the project's,
    named from the repo directory, whose basename is the project."""
    return wins.get((session_name(service.project), service.name))


def status(service, wins):
    """(state, "<command> <pid>" or "") of <service>."""
    w = window_of(service, wins)
    s = state.state(w.life if w else None, port_open(service.port))
    return s, (listener(service.port) if s == "port-taken" else "")


def ls(project=None):
    """One tab-separated line per service on stdout, errors and warnings on
    stderr; the exit code."""
    root = github_dir()
    if project is None:
        services, errors, warnings = config.load_all(root)
    else:
        repo = os.path.join(root, project)
        if not os.path.isfile(os.path.join(repo, config.FILE)):
            print(f"{project}: no {config.FILE} in {repo}", file=sys.stderr)
            return 1
        services, errors = config.load(repo)
        warnings = []
    for line in errors:
        print(line, file=sys.stderr)
    for line in warnings:
        print(f"warning: {line}", file=sys.stderr)
    wins = windows()
    for s in services:
        st, who = status(s, wins)
        fields = [s.project, s.name, str(s.port), st] + ([who] if st == "port-taken" else [])
        print("\t".join(fields))
    return 1 if errors else 0
