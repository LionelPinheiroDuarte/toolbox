"""x svc up, down, open (brief: docs/features/svc.md, slice 3b)."""
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from x.commands.claude.projects import session_name


# --- helpers ---------------------------------------------------------------

@pytest.fixture
def env(tmp_path):
    """An isolated tmux server (its own TMUX_TMPDIR) and a fake $GITHUB."""
    if not shutil.which("tmux"):
        pytest.fail("tmux is not installed: the svc tests need it")
    tmpdir = tempfile.mkdtemp(prefix="xsvc", dir="/tmp")
    github = tmp_path / "github"
    github.mkdir()
    e = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE")}
    e.update(TMUX_TMPDIR=tmpdir, GITHUB=str(github))
    yield e
    subprocess.run(["tmux", "kill-server"], env=e, capture_output=True)
    shutil.rmtree(tmpdir, ignore_errors=True)


def tmux_run(env, *args):
    return subprocess.run(["tmux", *args], env=env, capture_output=True, text=True)


def tmux(env, *args):
    return subprocess.run(["tmux", *args], env=env, capture_output=True, text=True, check=True)


def x_svc(env, *args):
    code = "from x.main import cli; cli()"
    return subprocess.run([sys.executable, "-c", code, "svc", *args], env=env,
                          capture_output=True, text=True, timeout=60)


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


def rows(result):
    return [line.split("\t") for line in result.stdout.splitlines() if line]


LISTENER = """\
import os, signal, socket, sys, time
port, mode, pidfile, record = int(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
open(pidfile, "w").write(str(os.getpid()))
if record != "-":
    open(record, "w").write(os.getcwd() + "\\n" + os.environ.get("SVC_MARK", "") + "\\n")
if mode in ("ignore-int", "ignore-both"):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
if mode == "ignore-both":
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", port))
s.listen()
while True:
    time.sleep(0.1)
"""


class Repo:
    """A project under $GITHUB with a python listener as its `api` service."""

    def __init__(self, env, tmp_path, project="hub"):
        self.env = env
        self.path = Path(env["GITHUB"]) / project
        self.path.mkdir(parents=True, exist_ok=True)
        self.project = project
        self.script = tmp_path / "listener.py"
        self.script.write_text(LISTENER)
        self.pidfile = tmp_path / "listener.pid"
        self.record = tmp_path / "record.txt"
        self.port = free_port()
        self.session = session_name(str(self.path))

    def listener_cmd(self, mode="plain", record=False):
        return " ".join([sys.executable, str(self.script), str(self.port), mode,
                         str(self.pidfile), str(self.record) if record else "-"])

    def declare(self, name="api", cmd=None, extra="", port=None):
        cmd = cmd if cmd is not None else self.listener_cmd()
        port = port if port is not None else self.port
        with open(self.path / ".x-services.toml", "a") as f:
            f.write(f"[{name}]\ncmd = {json.dumps(cmd)}\nport = {port}\n{extra}\n")

    def pid(self):
        assert wait_for(lambda: self.pidfile.exists() and self.pidfile.read_text())
        return int(self.pidfile.read_text())

    def windows(self):
        r = tmux_run(self.env, "list-windows", "-t", f"={self.session}", "-F", "#{window_name}")
        return r.stdout.split() if r.returncode == 0 else []

    def has_session(self):
        return tmux_run(self.env, "has-session", "-t", f"={self.session}").returncode == 0

    def start_session(self):
        tmux(self.env, "new-session", "-d", "-s", self.session, "-n", "claude", "sleep 600")
        tmux(self.env, "set-option", "-g", "remain-on-exit", "on")

    def svc_window(self, name, command):
        tmux(self.env, "new-window", "-d", "-t", self.session + ":", "-n", f"svc:{name}", command)

    def dead(self, name):
        target = f"{self.session}:svc:{name}"
        return wait_for(lambda: tmux_run(self.env, "display-message", "-p", "-t", target,
                                         "#{pane_dead}").stdout.strip() == "1")


@pytest.fixture
def repo(env, tmp_path):
    r = Repo(env, tmp_path)
    yield r
    # a service may ignore every signal: never leave it behind
    if r.pidfile.exists() and r.pidfile.read_text().strip():
        try:
            os.kill(int(r.pidfile.read_text()), signal.SIGKILL)
        except ProcessLookupError:
            pass


# --- up (3b.1 - 3b.6) ------------------------------------------------------

def test_up_starts_the_service_in_a_window_of_the_projects_session(repo, env):
    # 3b.1
    (repo.path / "sub").mkdir()
    repo.declare(cmd=repo.listener_cmd(record=True),
                 extra='dir = "sub"\nurl = "/docs"\nenv = { SVC_MARK = "marked" }\n')
    repo.start_session()
    r = x_svc(env, "up", "hub", "api")
    assert r.returncode == 0, r.stderr
    assert r.stdout == f"hub/api up http://localhost:{repo.port}/docs\n"
    assert "svc:api" in repo.windows()
    assert port_open(repo.port)
    assert repo.record.read_text().splitlines() == [os.path.realpath(repo.path / "sub"), "marked"]
    ls = x_svc(env, "ls")
    assert rows(ls) == [["hub", "api", str(repo.port), "up"]]


@pytest.mark.parametrize("other_server", [False, True], ids=["no-tmux-server", "no-session"])
def test_up_creates_a_detached_session_when_the_project_has_none(repo, env, other_server):
    # 3b.2
    repo.declare()
    if other_server:
        tmux(env, "new-session", "-d", "-s", "elsewhere", "sleep 600")
    r = x_svc(env, "up", "hub", "api")
    assert r.returncode == 0, r.stderr
    assert repo.has_session()
    assert repo.windows() == ["svc:api"]
    mark = tmux(env, "show-options", "-v", "-t", repo.session, "@claude_project").stdout.strip()
    assert os.path.realpath(mark) == os.path.realpath(repo.path)
    assert port_open(repo.port)


def test_up_on_a_service_already_up_changes_nothing(repo, env):
    # 3b.3
    repo.declare(extra='url = "/x"\n')
    repo.start_session()
    repo.svc_window("api", repo.listener_cmd())
    assert wait_for(lambda: port_open(repo.port))
    r = x_svc(env, "up", "hub", "api")
    assert r.returncode == 0, r.stderr
    assert r.stdout == f"hub/api up http://localhost:{repo.port}/x\n"
    assert repo.windows().count("svc:api") == 1


def test_up_on_a_crashed_service_reruns_it_in_the_same_window(repo, env):
    # 3b.4
    repo.declare()
    repo.start_session()
    repo.svc_window("api", "sh -c 'exit 1'")
    assert repo.dead("api")
    before = tmux(env, "list-windows", "-t", f"={repo.session}", "-F",
                  "#{window_name} #{window_id}").stdout.splitlines()
    r = x_svc(env, "up", "hub", "api")
    assert r.returncode == 0, r.stderr
    after = tmux(env, "list-windows", "-t", f"={repo.session}", "-F",
                 "#{window_name} #{window_id}").stdout.splitlines()
    assert [w for w in after if w.startswith("svc:api ")] == [w for w in before if w.startswith("svc:api ")]
    assert port_open(repo.port)
    assert rows(x_svc(env, "ls")) == [["hub", "api", str(repo.port), "up"]]


def test_up_refuses_a_port_held_by_another_process(repo, env):
    # 3b.5
    held = socket.socket()
    held.bind(("127.0.0.1", 0))
    held.listen()
    port = held.getsockname()[1]
    try:
        repo.declare(port=port)
        r = x_svc(env, "up", "hub", "api")
        assert r.returncode == 1
        assert str(port) in r.stderr
        assert str(os.getpid()) in r.stderr
        assert repo.windows() == []
        assert port_open(port)
    finally:
        held.close()


def test_up_that_never_listens_fails_after_its_timeout_and_leaves_the_window(repo, env):
    # 3b.6
    repo.declare(cmd="sleep 600", extra="timeout = 1\n")
    start = time.time()
    r = x_svc(env, "up", "hub", "api")
    elapsed = time.time() - start
    assert r.returncode == 1
    assert 0.9 <= elapsed < 8
    assert r.stdout == ""
    assert len(r.stderr.strip().splitlines()) == 1
    assert "hub/api" in r.stderr and "starting" in r.stderr
    assert "svc:api" in repo.windows()
    assert rows(x_svc(env, "ls")) == [["hub", "api", str(repo.port), "starting"]]


# --- down (3b.7 - 3b.11) ---------------------------------------------------

def test_down_stops_a_service_that_stops_on_ctrl_c_and_closes_the_window(repo, env):
    # 3b.7
    repo.declare()
    repo.start_session()
    repo.svc_window("api", repo.listener_cmd())
    assert wait_for(lambda: port_open(repo.port))
    r = x_svc(env, "down", "hub", "api")
    assert r.returncode == 0, r.stderr
    assert r.stdout == "hub/api down\n"
    assert "svc:api" not in repo.windows()
    assert not port_open(repo.port)
    assert repo.has_session()  # the claude window is still there


def test_down_on_the_last_window_of_the_session_closes_the_session(repo, env):
    # 3b.7
    repo.declare()
    tmux(env, "new-session", "-d", "-s", repo.session, "-n", "svc:api", repo.listener_cmd())
    tmux(env, "set-option", "-g", "remain-on-exit", "on")
    assert wait_for(lambda: port_open(repo.port))
    r = x_svc(env, "down", "hub", "api")
    assert r.returncode == 0, r.stderr
    assert r.stdout == "hub/api down\n"
    assert not repo.has_session()
    assert not port_open(repo.port)


def test_down_kills_the_window_of_a_service_that_ignores_ctrl_c(repo, env):
    # 3b.8
    repo.declare()
    repo.start_session()
    repo.svc_window("api", repo.listener_cmd("ignore-int"))
    assert wait_for(lambda: port_open(repo.port))
    r = x_svc(env, "down", "hub", "api")
    assert r.returncode == 0, r.stderr
    assert "svc:api" not in repo.windows()
    assert not port_open(repo.port)


def test_down_fails_loudly_on_a_service_that_ignores_ctrl_c_and_hangup(repo, env):
    # 3b.9 (about 10 s by design)
    repo.declare()
    repo.start_session()
    repo.svc_window("api", repo.listener_cmd("ignore-both"))
    assert wait_for(lambda: port_open(repo.port))
    pid = repo.pid()
    r = x_svc(env, "down", "hub", "api")
    assert r.returncode == 1
    assert str(repo.port) in r.stderr
    assert str(pid) in r.stderr
    assert len(r.stderr.strip().splitlines()) == 1
    assert r.stdout == ""


def test_down_on_a_crashed_service_closes_its_window(repo, env):
    # 3b.10
    repo.declare()
    repo.start_session()
    repo.svc_window("api", "sh -c 'exit 1'")
    assert repo.dead("api")
    r = x_svc(env, "down", "hub", "api")
    assert r.returncode == 0, r.stderr
    assert "svc:api" not in repo.windows()


def test_down_on_a_service_that_is_down_does_nothing(repo, env):
    # 3b.10
    repo.declare()
    r = x_svc(env, "down", "hub", "api")
    assert r.returncode == 0, r.stderr
    assert repo.windows() == []
    assert not repo.has_session()


def test_down_refuses_a_port_held_by_another_process(repo, env):
    # 3b.11
    held = socket.socket()
    held.bind(("127.0.0.1", 0))
    held.listen()
    port = held.getsockname()[1]
    try:
        repo.declare(port=port)
        r = x_svc(env, "down", "hub", "api")
        assert r.returncode == 1
        assert r.stderr.strip() != ""
        assert r.stdout == ""
        assert port_open(port)
    finally:
        held.close()


# --- open (3b.12) ----------------------------------------------------------

@pytest.fixture
def xdg(env, tmp_path):
    """A fake xdg-open first on PATH, recording one argument per line."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "xdg.log"
    script = bindir / "xdg-open"
    script.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" >> {log}\n")
    script.chmod(0o755)
    env["PATH"] = f"{bindir}{os.pathsep}{env['PATH']}"
    return log


def test_open_runs_xdg_open_with_the_link_of_an_up_service(repo, env, xdg):
    # 3b.12
    repo.declare(extra='url = "/docs"\n')
    repo.start_session()
    repo.svc_window("api", repo.listener_cmd())
    assert wait_for(lambda: port_open(repo.port))
    r = x_svc(env, "open", "hub", "api")
    assert r.returncode == 0, r.stderr
    assert wait_for(lambda: xdg.exists() and xdg.read_text())
    assert xdg.read_text().splitlines() == [f"http://localhost:{repo.port}/docs"]


def test_open_on_a_service_that_is_down_fails_and_opens_nothing(repo, env, xdg):
    # 3b.12
    repo.declare()
    r = x_svc(env, "open", "hub", "api")
    assert r.returncode == 1
    assert "down" in r.stderr
    assert len(r.stderr.strip().splitlines()) == 1
    time.sleep(0.3)
    assert not xdg.exists()


# --- unknown project, unknown service, invalid service (3b.13) -------------

@pytest.mark.parametrize("verb", ["up", "down", "open"])
@pytest.mark.parametrize("case", ["unknown-project", "no-file", "unknown-service", "invalid-service"])
def test_a_bad_target_fails_on_one_stderr_line_and_touches_nothing(repo, env, verb, case):
    # 3b.13
    if case == "no-file":
        pass
    elif case == "invalid-service":
        (repo.path / ".x-services.toml").write_text('[api]\ncmd = "sleep 600"\n')  # no port
    else:
        repo.declare()
    project, name = {"unknown-project": ("nope", "api"), "no-file": ("hub", "api"),
                     "unknown-service": ("hub", "nope"), "invalid-service": ("hub", "api")}[case]
    r = x_svc(env, verb, project, name)
    assert r.returncode == 1
    assert r.stdout == ""
    assert len(r.stderr.strip().splitlines()) == 1
    assert tmux_run(env, "list-sessions").returncode != 0  # no tmux server, so no window
