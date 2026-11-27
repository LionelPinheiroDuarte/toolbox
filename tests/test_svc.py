"""x svc: the loader, state() and `x svc ls` (brief: docs/features/svc.md, slice 3a)."""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from x.commands.claude.projects import session_name


# --- helpers ---------------------------------------------------------------

def write(repo, text):
    repo.mkdir(parents=True, exist_ok=True)
    (repo / ".x-services.toml").write_text(text)
    return repo


def load(repo):
    from x.commands.svc import config
    return config.load(str(repo))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


# --- loader (3a.1 - 3a.4) --------------------------------------------------

def test_a_full_file_gives_a_service_with_those_values(tmp_path):
    # 3a.1
    repo = write(tmp_path / "hub", """
[api]
cmd = "uv run api"
port = 8000
env = { HUB_CONFIG = "hub.toml" }
dir = "sub"
timeout = 30
url = "/docs"
""")
    (repo / "sub").mkdir()
    services, errors = load(repo)
    assert errors == []
    assert len(services) == 1
    s = services[0]
    assert (s.project, s.name, s.cmd, s.port) == ("hub", "api", "uv run api", 8000)
    assert s.env == {"HUB_CONFIG": "hub.toml"}
    assert s.dir == os.path.realpath(repo / "sub")
    assert (s.timeout, s.url) == (30, "/docs")


def test_left_out_keys_get_their_defaults(tmp_path):
    # 3a.1
    repo = write(tmp_path / "hub", '[api]\ncmd = "x"\nport = 8000\n')
    services, errors = load(repo)
    assert errors == []
    s = services[0]
    assert s.env == {}
    assert s.dir == os.path.realpath(repo)
    assert (s.timeout, s.url) == (60, "")


def test_a_service_is_frozen(tmp_path):
    repo = write(tmp_path / "hub", '[api]\ncmd = "x"\nport = 8000\n')
    s = load(repo)[0][0]
    with pytest.raises(Exception):
        s.port = 1


def test_services_come_in_file_order(tmp_path):
    repo = write(tmp_path / "hub", '[zeta]\ncmd="x"\nport=8001\n[alpha]\ncmd="x"\nport=8002\n')
    services, _ = load(repo)
    assert [s.name for s in services] == ["zeta", "alpha"]


def test_a_repo_without_a_file_gives_nothing(tmp_path):
    # 3a.2
    (tmp_path / "hub").mkdir()
    assert load(tmp_path / "hub") == ([], [])


@pytest.mark.parametrize("body, field", [
    ('port = 8000', "bad.cmd"),
    ('cmd = "x"', "bad.port"),
    ('cmd = 3\nport = 8000', "bad.cmd"),
    ('cmd = "x"\nport = "8000"', "bad.port"),
    ('cmd = "x"\nport = true', "bad.port"),
    ('cmd = "x"\nport = 8000.5', "bad.port"),
    ('cmd = "x"\nport = 1023', "bad.port"),
    ('cmd = "x"\nport = 65536', "bad.port"),
    ('cmd = "x"\nport = 8000\nbogus = 1', "bad.bogus"),
    ('cmd = "x"\nport = 8000\nenv = "A=1"', "bad.env"),
    ('cmd = "x"\nport = 8000\nenv = { A = 1 }', "bad.env"),
    ('cmd = "x"\nport = 8000\ntimeout = 0', "bad.timeout"),
    ('cmd = "x"\nport = 8000\ntimeout = -5', "bad.timeout"),
    ('cmd = "x"\nport = 8000\ntimeout = "9"', "bad.timeout"),
    ('cmd = "x"\nport = 8000\ntimeout = 1.5', "bad.timeout"),
    ('cmd = "x"\nport = 8000\nurl = "docs"', "bad.url"),
    ('cmd = "x"\nport = 8000\ndir = "/tmp"', "bad.dir"),
    ('cmd = "x"\nport = 8000\ndir = "../other"', "bad.dir"),
    ('cmd = "x"\nport = 8000\ndir = "a/../../other"', "bad.dir"),
    ('cmd = "x"\nport = 8000\ndir = "link"', "bad.dir"),
])
def test_an_invalid_field_gives_one_error_and_drops_only_that_service(tmp_path, body, field):
    # 3a.3
    outside = tmp_path / "outside"
    outside.mkdir()
    repo = tmp_path / "hub"
    repo.mkdir()
    (repo / "link").symlink_to(outside)
    write(repo, f'[good]\ncmd = "x"\nport = 8001\n\n[bad]\n{body}\n')
    services, errors = load(repo)
    assert [s.name for s in services] == ["good"]
    assert len(errors) == 1
    path = str(repo / ".x-services.toml")
    assert errors[0].startswith(f"{path}: {field}: ")


@pytest.mark.parametrize("name", ["Api", "my_api", "a" * 33, "api.v2", "a b"])
def test_an_invalid_section_name_gives_one_error(tmp_path, name):
    # 3a.3
    repo = write(tmp_path / "hub", f'[good]\ncmd = "x"\nport = 8001\n\n["{name}"]\ncmd = "x"\nport = 8002\n')
    services, errors = load(repo)
    assert [s.name for s in services] == ["good"]
    assert len(errors) == 1
    assert errors[0].startswith(f"{repo / '.x-services.toml'}: {name}")


@pytest.mark.parametrize("port", [1024, 65535])
def test_the_port_bounds_pass(tmp_path, port):
    # 3a.3
    repo = write(tmp_path / "hub", f'[api]\ncmd = "x"\nport = {port}\n')
    services, errors = load(repo)
    assert errors == []
    assert services[0].port == port


@pytest.mark.parametrize("name", ["a", "my-api", "a" * 32, "0"])
def test_valid_section_names_pass(tmp_path, name):
    repo = write(tmp_path / "hub", f'["{name}"]\ncmd = "x"\nport = 8000\n')
    services, errors = load(repo)
    assert errors == []
    assert services[0].name == name


def test_a_toml_syntax_error_gives_one_error_and_no_service(tmp_path):
    # 3a.4
    repo = write(tmp_path / "hub", '[api]\ncmd = "x"\nport = 8000\n[broken\n')
    services, errors = load(repo)
    assert services == []
    assert len(errors) == 1
    assert errors[0].startswith(f"{repo / '.x-services.toml'}: ")


# --- load_all (3a.5) -------------------------------------------------------

def test_load_all_reads_every_repo_in_alphabetical_order(tmp_path):
    # 3a.5
    from x.commands.svc import config
    write(tmp_path / "zed", '[b]\ncmd="x"\nport=8001\n[a]\ncmd="x"\nport=8002\n')
    write(tmp_path / "alpha", '[only]\ncmd="x"\nport=8003\n')
    (tmp_path / "empty").mkdir()
    services, errors, warnings = config.load_all(str(tmp_path))
    assert [(s.project, s.name) for s in services] == [("alpha", "only"), ("zed", "b"), ("zed", "a")]
    assert errors == [] and warnings == []


def test_a_port_declared_twice_gives_one_warning_and_both_services(tmp_path):
    # 3a.5
    from x.commands.svc import config
    write(tmp_path / "bapix", '[site]\ncmd="x"\nport=8080\n')
    write(tmp_path / "hub", '[api]\ncmd="x"\nport=8080\n')
    services, errors, warnings = config.load_all(str(tmp_path))
    assert len(services) == 2 and errors == []
    assert len(warnings) == 1
    assert "8080" in warnings[0] and "bapix/site" in warnings[0] and "hub/api" in warnings[0]


def test_a_port_declared_twice_in_one_repo_gives_one_warning(tmp_path):
    # 3a.5
    from x.commands.svc import config
    write(tmp_path / "hub", '[api]\ncmd="x"\nport=8080\n[web]\ncmd="x"\nport=8080\n')
    services, errors, warnings = config.load_all(str(tmp_path))
    assert len(services) == 2
    assert len(warnings) == 1
    assert "hub/api" in warnings[0] and "hub/web" in warnings[0]


# --- state() (3a.6) --------------------------------------------------------

@pytest.mark.parametrize("window, port_open, expected", [
    (None, False, "down"),
    (None, True, "port-taken"),
    ("alive", True, "up"),
    ("alive", False, "starting"),
    ("dead", False, "crashed"),
    ("dead", True, "port-taken"),
])
def test_state_follows_the_state_table(window, port_open, expected):
    # 3a.6
    from x.commands.svc import state
    assert state.state(window, port_open) == expected


# --- x svc ls, through the CLI (3a.7 - 3a.12) ------------------------------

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


def tmux(env, *args):
    return subprocess.run(["tmux", *args], env=env, capture_output=True, text=True, check=True)


def x_svc(env, *args):
    code = "from x.main import cli; cli()"
    return subprocess.run([sys.executable, "-c", code, "svc", *args], env=env,
                          capture_output=True, text=True, timeout=30)


def repo_of(env, project, services):
    """services: {name: port}. Writes <GITHUB>/<project>/.x-services.toml."""
    body = "".join(f'[{n}]\ncmd = "true"\nport = {p}\n\n' for n, p in services.items())
    return write(Path(env["GITHUB"]) / project, body)


def start_session(env, repo):
    tmux(env, "new-session", "-d", "-s", session_name(str(repo)), "-n", "claude", "sleep 600")
    tmux(env, "set-option", "-g", "remain-on-exit", "on")


def svc_window(env, repo, name, command):
    tmux(env, "new-window", "-d", "-t", session_name(str(repo)) + ":", "-n", f"svc:{name}", command)


LISTENER = ("import socket,time;s=socket.socket();s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);"
            "s.bind(('127.0.0.1',{port}));s.listen();time.sleep(600)")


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


def test_ls_lists_every_service_as_down_with_no_tmux_server(env):
    # 3a.7
    p1, p2, p3 = free_port(), free_port(), free_port()
    repo_of(env, "bapix", {"storybook": p1, "metro": p2})
    repo_of(env, "hub", {"api": p3})
    r = x_svc(env, "ls")
    assert r.returncode == 0, r.stderr
    assert rows(r) == [["bapix", "storybook", str(p1), "down"],
                       ["bapix", "metro", str(p2), "down"],
                       ["hub", "api", str(p3), "down"]]


def test_ls_shows_up_for_an_alive_listening_window(env):
    # 3a.8
    port = free_port()
    repo = repo_of(env, "hub", {"api": port})
    start_session(env, repo)
    svc_window(env, repo, "api", f"python3 -c \"{LISTENER.format(port=port)}\"")
    assert wait_for(lambda: port_open(port))
    r = x_svc(env, "ls")
    assert r.returncode == 0, r.stderr
    assert rows(r) == [["hub", "api", str(port), "up"]]


def test_ls_shows_starting_for_an_alive_window_not_listening(env):
    # 3a.8
    port = free_port()
    repo = repo_of(env, "hub", {"api": port})
    start_session(env, repo)
    svc_window(env, repo, "api", "sleep 600")
    r = x_svc(env, "ls")
    assert r.returncode == 0, r.stderr
    assert rows(r) == [["hub", "api", str(port), "starting"]]


def test_ls_shows_crashed_for_a_dead_window(env):
    # 3a.8
    port = free_port()
    repo = repo_of(env, "hub", {"api": port})
    start_session(env, repo)
    svc_window(env, repo, "api", "sh -c 'exit 1'")
    target = f"{session_name(str(repo))}:svc:api"
    assert wait_for(lambda: tmux(env, "display-message", "-p", "-t", target,
                                 "#{pane_dead}").stdout.strip() == "1")
    r = x_svc(env, "ls")
    assert r.returncode == 0, r.stderr
    assert rows(r) == [["hub", "api", str(port), "crashed"]]


def test_ls_shows_port_taken_with_the_pid_of_a_foreign_listener(env):
    # 3a.9
    held = socket.socket()
    held.bind(("127.0.0.1", 0))
    held.listen()
    port = held.getsockname()[1]
    try:
        repo_of(env, "hub", {"api": port})
        r = x_svc(env, "ls")
    finally:
        held.close()
    assert r.returncode == 0, r.stderr
    (row,) = rows(r)
    assert row[:4] == ["hub", "api", str(port), "port-taken"]
    assert len(row) == 5
    assert str(os.getpid()) in row[4].split()


def test_a_window_in_another_projects_session_does_not_count(env):
    # 3a.10
    port_a, port_b = free_port(), free_port()
    repo_a = repo_of(env, "alpha", {"api": port_a})
    repo_b = repo_of(env, "beta", {"api": port_b})
    start_session(env, repo_a)
    start_session(env, repo_b)
    svc_window(env, repo_b, "api", f"python3 -c \"{LISTENER.format(port=port_b)}\"")
    assert wait_for(lambda: port_open(port_b))
    r = x_svc(env, "ls")
    assert r.returncode == 0, r.stderr
    assert rows(r) == [["alpha", "api", str(port_a), "down"],
                       ["beta", "api", str(port_b), "up"]]


def test_ls_with_a_project_lists_only_that_project(env):
    # 3a.11
    p1, p2 = free_port(), free_port()
    repo_of(env, "bapix", {"metro": p1})
    repo_of(env, "hub", {"api": p2})
    r = x_svc(env, "ls", "hub")
    assert r.returncode == 0, r.stderr
    assert rows(r) == [["hub", "api", str(p2), "down"]]


def test_ls_of_a_project_without_a_file_fails_on_stderr(env):
    # 3a.11
    repo_of(env, "hub", {"api": free_port()})
    (Path(env["GITHUB"]) / "plain").mkdir()
    r = x_svc(env, "ls", "plain")
    assert r.returncode == 1
    assert r.stdout == ""
    assert r.stderr.strip() != ""


def test_ls_with_an_invalid_file_lists_the_valid_services_and_fails(env):
    # 3a.12
    p1 = free_port()
    repo = write(Path(env["GITHUB"]) / "hub",
                 f'[good]\ncmd = "x"\nport = {p1}\n\n[bad]\ncmd = "x"\nport = 80\n\n[worse]\nport = 8000\n')
    r = x_svc(env, "ls")
    assert r.returncode == 1
    assert rows(r) == [["hub", "good", str(p1), "down"]]
    errs = [l for l in r.stderr.splitlines() if l.strip()]
    assert len(errs) == 2
    assert any("bad.port" in l for l in errs) and any("worse.cmd" in l for l in errs)
    assert all(str(repo / ".x-services.toml") in l for l in errs)


def test_ls_with_only_a_duplicate_port_warns_and_succeeds(env):
    # 3a.12
    port = free_port()
    repo_of(env, "bapix", {"site": port})
    repo_of(env, "hub", {"api": port})
    r = x_svc(env, "ls")
    assert r.returncode == 0, r.stderr
    assert len(rows(r)) == 2
    warns = [l for l in r.stderr.splitlines() if l.strip()]
    assert len(warns) == 1
    assert warns[0].startswith("warning: ")
    assert str(port) in warns[0] and "bapix/site" in warns[0] and "hub/api" in warns[0]
