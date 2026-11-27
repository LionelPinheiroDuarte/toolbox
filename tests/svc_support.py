"""Helpers of the x svc tests (fixtures in conftest.py): the CLI in a
subprocess, tmux on the isolated server, ports, and a repo whose services
are a small python listener."""
import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

from x.commands.claude.projects import session_name


def x(env, *args):
    """The x CLI in a subprocess, under <env>."""
    code = "from x.main import cli; cli()"
    return subprocess.run([sys.executable, "-c", code, *args], env=env,
                          capture_output=True, text=True, timeout=60)


def x_svc(env, *args):
    return x(env, "svc", *args)


def tmux_run(env, *args):
    return subprocess.run(["tmux", *args], env=env, capture_output=True, text=True)


def tmux(env, *args):
    return subprocess.run(["tmux", *args], env=env, capture_output=True, text=True, check=True)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def wait_for(predicate, seconds=5):
    end = time.time() + seconds
    while time.time() < end:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def port_open(port):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
        return True
    except OSError:
        return False


def svc_window(env, session, name, command):
    """A `svc:<name>` window running <command>, made the way `x svc up` makes
    one: remain-on-exit on that window only (set before the command runs, so
    a command that exits at once still leaves it), never globally, which
    would hide a code path that forgets it."""
    wid = tmux(env, "new-window", "-d", "-P", "-F", "#{window_id}", "-t", session + ":",
               "-n", f"svc:{name}", "sleep 600").stdout.strip()
    tmux(env, "set-option", "-w", "-t", wid, "remain-on-exit", "on")
    tmux(env, "respawn-pane", "-k", "-t", wid, command)


def rows(result):
    """`x svc ls`'s lines, split on tabs."""
    return [line.split("\t") for line in result.stdout.splitlines() if line]


# a service: writes its PID (and, with a record file, its cwd and $SVC_MARK),
# may ignore SIGINT and/or SIGHUP, then listens until killed
LISTENER = """\
import os, signal, socket, sys, time
port, mode, pidfile, record = int(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
open(pidfile, "w").write(str(os.getpid()))
if record != "-":
    open(record, "w").write(os.getcwd() + "\\n" + os.environ.get("SVC_MARK", "") + "\\n")
if mode in ("ignore-int", "ignore-both"):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
if mode in ("ignore-hup", "ignore-both"):
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", port))
s.listen()
while True:
    time.sleep(0.1)
"""


class Repo:
    """A project under $GITHUB; its services listen with LISTENER."""

    def __init__(self, env, tmp_path, project="hub"):
        self.env = env
        self.path = Path(env["GITHUB"]) / project
        self.path.mkdir(parents=True, exist_ok=True)
        self.project = project
        self.home = tmp_path / f"files-{project}"
        self.home.mkdir(exist_ok=True)
        self.script = self.home / "listener.py"
        self.script.write_text(LISTENER)
        self.pidfile = self.home / "api.pid"
        self.record = self.home / "record.txt"
        self.port = free_port()
        self.session = session_name(str(self.path))

    def listener_cmd(self, mode="plain", port=None, tag="api", record=False):
        return " ".join([sys.executable, str(self.script), str(port or self.port), mode,
                         str(self.home / f"{tag}.pid"), str(self.record) if record else "-"])

    def declare(self, name="api", cmd=None, extra="", port=None):
        cmd = cmd if cmd is not None else self.listener_cmd(tag=name)
        port = port if port is not None else self.port
        with open(self.path / ".x-services.toml", "a") as f:
            f.write(f"[{name}]\ncmd = {json.dumps(cmd)}\nport = {port}\n{extra}\n")

    def pid(self):
        """The PID of the `api` listener, once it has written it."""
        assert wait_for(lambda: self.pidfile.exists() and self.pidfile.read_text())
        return int(self.pidfile.read_text())

    def kill_listeners(self):
        for pidfile in self.home.glob("*.pid"):
            try:
                os.kill(int(pidfile.read_text()), signal.SIGKILL)
            except (ProcessLookupError, ValueError):
                pass

    def windows(self):
        r = tmux_run(self.env, "list-windows", "-t", f"={self.session}", "-F", "#{window_name}")
        return r.stdout.split() if r.returncode == 0 else []

    def has_session(self):
        return tmux_run(self.env, "has-session", "-t", f"={self.session}").returncode == 0

    def start_session(self):
        """A project session as `x claude projects` makes it (claude window, mark)."""
        tmux(self.env, "new-session", "-d", "-s", self.session, "-n", "claude", "sleep 600")
        tmux(self.env, "set-option", "-t", self.session, "@claude_project", str(self.path))

    def svc_window(self, name, command):
        svc_window(self.env, self.session, name, command)

    def dead(self, name):
        target = f"{self.session}:svc:{name}"
        return wait_for(lambda: tmux_run(self.env, "display-message", "-p", "-t", target,
                                         "#{pane_dead}").stdout.strip() == "1")

    def pane_alive(self, name):
        target = f"{self.session}:svc:{name}"
        return tmux_run(self.env, "display-message", "-p", "-t", target,
                        "#{pane_dead}").stdout.strip() == "0"
