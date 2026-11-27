"""The popup's entries, preview and actions, and `x claude projects` around svc
windows (brief: docs/features/svc.md, slice 3c, rows 3c.1 - 3c.10).

Same approach as test_svc_up_down.py: subprocesses running the CLI against an
isolated tmux server (its own TMUX_TMPDIR) and real free ports.
"""
import json
import os
import re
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
from x.utils.popup import plain


# --- helpers ---------------------------------------------------------------

@pytest.fixture
def env(tmp_path):
    """An isolated tmux server (its own TMUX_TMPDIR), a fake $GITHUB, and a
    state directory of its own (opening or killing a project saves a list)."""
    if not shutil.which("tmux"):
        pytest.fail("tmux is not installed: the svc tests need it")
    tmpdir = tempfile.mkdtemp(prefix="xsvc", dir="/tmp")
    github = tmp_path / "github"
    github.mkdir()
    # opening a project starts `claude` in its window: never the real one here
    bindir = tmp_path / "fake-bin"
    bindir.mkdir()
    (bindir / "claude").write_text("#!/bin/sh\nexec sleep 600\n")
    (bindir / "claude").chmod(0o755)
    e = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE")}
    e.update(TMUX_TMPDIR=tmpdir, GITHUB=str(github), XDG_STATE_HOME=str(tmp_path / "state"),
             PATH=f"{bindir}{os.pathsep}{os.environ['PATH']}")
    yield e
    subprocess.run(["tmux", "kill-server"], env=e, capture_output=True)
    shutil.rmtree(tmpdir, ignore_errors=True)


def tmux_run(env, *args):
    return subprocess.run(["tmux", *args], env=env, capture_output=True, text=True)


def tmux(env, *args):
    return subprocess.run(["tmux", *args], env=env, capture_output=True, text=True, check=True)


def x(env, *args):
    code = "from x.main import cli; cli()"
    return subprocess.run([sys.executable, "-c", code, *args], env=env,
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


LISTENER = """\
import os, signal, socket, sys, time
port, mode, pidfile = int(sys.argv[1]), sys.argv[2], sys.argv[3]
open(pidfile, "w").write(str(os.getpid()))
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
    """A project under $GITHUB; its services listen with a python script."""

    def __init__(self, env, tmp_path, project="hub"):
        self.env = env
        self.path = Path(env["GITHUB"]) / project
        self.path.mkdir(parents=True, exist_ok=True)
        self.project = project
        self.home = tmp_path / f"files-{project}"
        self.home.mkdir(exist_ok=True)
        self.script = self.home / "listener.py"
        self.script.write_text(LISTENER)
        self.port = free_port()
        self.session = session_name(str(self.path))

    def listener_cmd(self, mode="plain", port=None, tag="api"):
        return " ".join([sys.executable, str(self.script), str(port or self.port), mode,
                         str(self.home / f"{tag}.pid")])

    def declare(self, name="api", cmd=None, extra="", port=None):
        cmd = cmd if cmd is not None else self.listener_cmd(tag=name)
        port = port if port is not None else self.port
        with open(self.path / ".x-services.toml", "a") as f:
            f.write(f"[{name}]\ncmd = {json.dumps(cmd)}\nport = {port}\n{extra}\n")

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
        tmux(self.env, "set-option", "-g", "remain-on-exit", "on")

    def svc_window(self, name, command):
        tmux(self.env, "new-window", "-d", "-t", self.session + ":", "-n", f"svc:{name}", command)

    def dead(self, name):
        target = f"{self.session}:svc:{name}"
        return wait_for(lambda: tmux_run(self.env, "display-message", "-p", "-t", target,
                                         "#{pane_dead}").stdout.strip() == "1")

    def pane_alive(self, name):
        target = f"{self.session}:svc:{name}"
        return tmux_run(self.env, "display-message", "-p", "-t", target,
                        "#{pane_dead}").stdout.strip() == "0"


@pytest.fixture
def repos(env, tmp_path):
    made = []

    def make(project="hub"):
        r = Repo(env, tmp_path, project)
        made.append(r)
        return r

    yield make
    for r in made:  # a service may ignore every signal: never leave it behind
        r.kill_listeners()


@pytest.fixture
def repo(repos):
    return repos("hub")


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


@pytest.fixture
def held_port():
    """A port held by this very process (a listener outside tmux)."""
    held = socket.socket()
    held.bind(("127.0.0.1", 0))
    held.listen()
    yield held.getsockname()[1]
    held.close()


def entries(env, *args):
    """The fzf lines of `x svc entries`: five fields each, colours removed."""
    r = x(env, "svc", "entries", *args)
    assert r.returncode == 0, r.stderr
    lines = [plain(line).split("\t") for line in r.stdout.split("\n") if line]
    for fields in lines:
        assert len(fields) == 5, fields
    return lines


def headers(lines):
    return [f[0].strip() for f in lines if f[0].strip() and not any(f[1:])]


def service_rows(lines):
    return [f for f in lines if f[2]]


def row_text(fields):
    """The visible row, spaces squeezed: '● api :8000 up < 1 min'."""
    return " ".join(fields[1].split())


# --- entries (3c.1 - 3c.5) -------------------------------------------------

def test_entries_lists_a_header_per_project_and_a_row_per_service_in_file_order(repo, env, held_port):
    # 3c.1
    up_port, starting_port, crashed_port = free_port(), free_port(), free_port()
    down_port = free_port()
    repo.declare("down", port=down_port)
    repo.declare("up", port=up_port, cmd=repo.listener_cmd(port=up_port, tag="up"))
    repo.declare("starting", port=starting_port, cmd="sleep 600", extra="timeout = 1\n")
    repo.declare("crashed", port=crashed_port, cmd="sh -c 'exit 1'", extra="timeout = 1\n")
    repo.declare("taken", port=held_port)
    assert x(env, "svc", "up", "hub", "up").returncode == 0
    assert x(env, "svc", "up", "hub", "starting").returncode == 1
    assert x(env, "svc", "up", "hub", "crashed").returncode == 1
    assert repo.dead("crashed")

    lines = entries(env)

    assert headers(lines) == ["hub"]
    assert lines[0][0].strip() == "hub"
    rows = service_rows(lines)
    assert [f[2:] for f in rows] == [
        ["hub", "down", "down"],
        ["hub", "up", "up"],
        ["hub", "starting", "starting"],
        ["hub", "crashed", "crashed"],
        ["hub", "taken", "port-taken"],
    ]
    texts = [row_text(f) for f in rows]
    assert texts[0] == f"down :{down_port} down"
    assert texts[1].startswith(f"● up :{up_port} up")
    assert texts[2].startswith(f"◐ starting :{starting_port} starting")
    assert texts[3].startswith(f"✗ crashed :{crashed_port} crashed")
    assert texts[4].startswith(f"○ taken :{held_port} port taken")


def test_entries_shows_an_age_for_a_started_service_and_none_for_a_down_one(repo, env):
    # 3c.2
    other = free_port()
    repo.declare("api")
    repo.declare("idle", port=other)
    assert x(env, "svc", "up", "hub", "api").returncode == 0

    texts = [row_text(f) for f in service_rows(entries(env))]

    assert texts == [f"● api :{repo.port} up < 1 min", f"idle :{other} down"]


def test_entries_shows_the_command_and_pid_of_a_port_taken_row(repo, env, held_port):
    # 3c.3
    repo.declare("api", port=held_port)

    (row,) = service_rows(entries(env))

    assert row[4] == "port-taken"
    assert re.fullmatch(rf"○ api :{held_port} port taken \(\S+ {os.getpid()}\)", row_text(row))


@pytest.mark.parametrize("current", ["repo", "subdirectory"])
def test_entries_puts_the_current_project_first_then_the_running_ones_then_the_rest(
        repos, env, current):
    # 3c.4
    alpha, beta, delta, gamma = (repos(p) for p in ("alpha", "beta", "delta", "gamma"))
    for r in (alpha, beta, delta, gamma):
        r.declare()
    assert x(env, "svc", "up", "beta", "api").returncode == 0
    (gamma.path / "src").mkdir()
    path = gamma.path if current == "repo" else gamma.path / "src"

    lines = entries(env, "--current", str(path))

    assert headers(lines) == ["gamma", "beta", "alpha", "delta"]


def test_entries_without_current_puts_running_projects_before_the_others(repos, env):
    # 3c.4
    alpha, beta = repos("alpha"), repos("beta")
    alpha.declare()
    beta.declare()
    assert x(env, "svc", "up", "beta", "api").returncode == 0

    assert headers(entries(env)) == ["beta", "alpha"]


def test_entries_puts_file_errors_and_warnings_above_the_projects_with_an_empty_key(repos, env):
    # 3c.5
    a, b, c = repos("a"), repos("b"), repos("c")
    a.declare("api", port=9100)
    b.declare("api", port=9100)  # the same port as a/api: a warning
    (c.path / ".x-services.toml").write_text('[api]\ncmd = "sleep 600"\n')  # no port: an error

    lines = entries(env)

    notes = [f for f in lines if f[0] == "" and f[1] != "" and not f[2]]
    assert len(notes) == 2
    for f in notes:
        assert f[2:] == ["", "", ""]
    error = next(f for f in notes if "9100" not in f[1])
    assert str(c.path / ".x-services.toml") in error[1]
    warning = next(f for f in notes if f is not error)
    assert "9100" in warning[1] and "a/api" in warning[1] and "b/api" in warning[1]
    first_header = next(i for i, f in enumerate(lines) if f[0].strip() and not any(f[1:]))
    assert all(lines.index(f) < first_header for f in notes)
    assert headers(lines) == ["a", "b"]


def test_entries_says_so_when_no_repo_has_a_services_file(repos, env):
    # 3c.5
    repos("hub")

    lines = entries(env)

    assert len(lines) == 1
    assert lines[0][0] == "" and lines[0][2:] == ["", "", ""]
    assert ".x-services.toml" in lines[0][1]


# --- preview (3c.6) --------------------------------------------------------

def test_preview_shows_command_directory_port_state_link_and_the_last_output(repo, env):
    # 3c.6
    (repo.path / "run-it.sh").write_text(f"echo hello-from-svc\nexec {repo.listener_cmd()}\n")
    repo.declare(cmd="sh run-it.sh", extra='url = "/docs"\n')
    assert x(env, "svc", "up", "hub", "api").returncode == 0

    r = x(env, "svc", "preview", "hub", "api")

    assert r.returncode == 0, r.stderr
    text = plain(r.stdout)
    assert "sh run-it.sh" in text
    assert os.path.realpath(repo.path) in text
    assert str(repo.port) in text
    assert re.search(r"\bup\b", text)
    assert f"http://localhost:{repo.port}/docs" in text
    assert "hello-from-svc" in text


def test_preview_of_a_down_service_has_no_link(repo, env):
    # 3c.6
    repo.declare(cmd="sh run-it.sh")

    r = x(env, "svc", "preview", "hub", "api")

    assert r.returncode == 0, r.stderr
    text = plain(r.stdout)
    assert "sh run-it.sh" in text
    assert str(repo.port) in text
    assert "down" in text
    assert "http://" not in text


# --- act (3c.7) ------------------------------------------------------------

def test_act_enter_on_a_down_service_starts_it(repo, env):
    # 3c.7
    repo.declare()

    r = x(env, "svc", "act", "enter", "hub", "api")

    assert r.returncode == 0, r.stderr
    assert "svc:api" in repo.windows()
    assert port_open(repo.port)


def test_act_enter_on_an_up_service_opens_its_link(repo, env, xdg):
    # 3c.7
    repo.declare(extra='url = "/docs"\n')
    assert x(env, "svc", "up", "hub", "api").returncode == 0

    r = x(env, "svc", "act", "enter", "hub", "api")

    assert r.returncode == 0, r.stderr
    assert wait_for(lambda: xdg.exists() and xdg.read_text())
    assert xdg.read_text().splitlines() == [f"http://localhost:{repo.port}/docs"]
    assert repo.windows().count("svc:api") == 1


def test_act_down_stops_the_service(repo, env):
    # 3c.7
    repo.declare()
    assert x(env, "svc", "up", "hub", "api").returncode == 0

    r = x(env, "svc", "act", "down", "hub", "api")

    assert r.returncode == 0, r.stderr
    assert "svc:api" not in repo.windows()
    assert not port_open(repo.port)


# --- x claude projects (3c.8 - 3c.10) --------------------------------------

def git_init(path):
    subprocess.run(["git", "init", "-q", str(path)], check=True)


def test_projects_preview_names_the_svc_windows_and_keeps_them_out_of_the_window_list(repo, env):
    # 3c.8
    git_init(repo.path)
    repo.start_session()
    repo.svc_window("api", repo.listener_cmd())
    repo.svc_window("web", "sh -c 'exit 1'")
    assert wait_for(lambda: port_open(repo.port))
    assert repo.dead("web")

    r = x(env, "claude", "projects", "preview", str(repo.path), repo.session, "open")

    assert r.returncode == 0, r.stderr
    lines = plain(r.stdout).splitlines()
    (services,) = [l for l in lines if "services" in l]
    assert "api" in services and "web" in services
    assert re.search(r"web\W*✗", services)
    assert services.count("✗") == 1
    (windows,) = [l for l in lines if "fenêtres" in l]
    assert "claude" in windows
    assert "svc:" not in windows and "api" not in windows and "web" not in windows


def test_projects_preview_has_no_such_line_without_svc_windows(repo, env):
    # 3c.8
    git_init(repo.path)
    repo.start_session()

    r = x(env, "claude", "projects", "preview", str(repo.path), repo.session, "open")

    assert r.returncode == 0, r.stderr
    assert "services" not in plain(r.stdout)
    assert "fenêtres" in plain(r.stdout)


def test_projects_kill_stops_a_service_that_ignores_hangup_but_stops_on_ctrl_c(repo, env):
    # 3c.9
    repo.declare(cmd=repo.listener_cmd("ignore-hup"))
    repo.start_session()
    repo.svc_window("api", repo.listener_cmd("ignore-hup"))
    assert wait_for(lambda: port_open(repo.port))

    r = x(env, "claude", "projects", "kill", repo.session)

    assert r.returncode == 0, r.stderr
    assert wait_for(lambda: not port_open(repo.port))
    assert not repo.has_session()


def test_projects_open_adds_claude_and_shell_to_a_session_made_by_svc_up(repo, env):
    # 3c.10
    repo.declare()
    assert x(env, "svc", "up", "hub", "api").returncode == 0
    assert repo.windows() == ["svc:api"]

    # attaching fails without a terminal: only the windows are checked
    x(env, "claude", "projects", "open", str(repo.path))

    assert wait_for(lambda: {"claude", "shell"} <= set(repo.windows()))
    assert "svc:api" in repo.windows()
    assert repo.pane_alive("api")
    assert port_open(repo.port)
