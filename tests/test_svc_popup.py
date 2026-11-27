"""The popup's entries, preview and actions, and `x claude projects` around svc
windows (brief: docs/features/svc.md, slice 3c, rows 3c.1 - 3c.10).

Same approach as test_svc_up_down.py: subprocesses running the CLI against an
isolated tmux server (its own TMUX_TMPDIR) and real free ports.
"""
import os
import re
import subprocess

import pytest

from svc_support import free_port, port_open, wait_for, x
from x.utils.popup import plain


# --- helpers (fixtures env, repo, repos, xdg, held_port: conftest.py) ------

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

    up, idle = service_rows(entries(env))

    # the row's look is asserted once, in 3c.1; here only the age
    assert (up[3], up[4], idle[3], idle[4]) == ("api", "up", "idle", "down")
    assert row_text(up).endswith("< 1 min")
    assert row_text(idle).endswith("down")


def test_entries_shows_the_command_and_pid_of_a_port_taken_row(repo, env, held_port):
    # 3c.3
    repo.declare("api", port=held_port)

    (row,) = service_rows(entries(env))

    assert row[4] == "port-taken"
    # the row's look is asserted once, in 3c.1; here only the listener
    assert re.search(rf"\(\S+ {os.getpid()}\)", row_text(row))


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
    assert re.search(r"\bup\b", text.splitlines()[0])  # the state, on the first line
    assert f"http://localhost:{repo.port}/docs" in text
    assert "hello-from-svc" in text


def test_preview_shows_the_age_of_a_started_service_and_none_for_a_down_one(repo, env):
    # 3c.6 (Contract: the state and its age)
    other = free_port()
    repo.declare("api")
    repo.declare("idle", port=other)
    assert x(env, "svc", "up", "hub", "api").returncode == 0

    started = plain(x(env, "svc", "preview", "hub", "api").stdout)
    idle = plain(x(env, "svc", "preview", "hub", "idle").stdout)

    assert "< 1 min" in started
    # no age in any of popup.ago's forms ("< 1 min", "4 min", "2 h", "hier", "3 j"…)
    assert not re.search(r"< 1 min|\b\d+ (min|h|j|sem|mois|ans?)\b|\bhier\b", idle)


def test_preview_of_a_down_service_has_no_link(repo, env):
    # 3c.6
    repo.declare(cmd="sh run-it.sh")

    r = x(env, "svc", "preview", "hub", "api")

    assert r.returncode == 0, r.stderr
    text = plain(r.stdout)
    assert "sh run-it.sh" in text
    assert str(repo.port) in text
    assert re.search(r"\bdown\b", text.splitlines()[0])  # the state, on the first line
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


def test_act_up_starts_a_down_service(repo, env):
    # Contract 3c: act up runs up
    repo.declare()

    r = x(env, "svc", "act", "up", "hub", "api")

    assert r.returncode == 0, r.stderr
    assert "svc:api" in repo.windows()
    assert port_open(repo.port)


# --- go (Contract 3c) ------------------------------------------------------

@pytest.fixture
def client(env):
    """A tmux client attached to an "other" session, through `script` for
    its pty; yields a function giving the client's session:window."""
    subprocess.run(["tmux", "new-session", "-d", "-s", "other", "sleep 600"], env=env, check=True)
    proc = subprocess.Popen(["script", "-qfc", "tmux attach -t other", "/dev/null"], env=env,
                            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)

    def where():
        r = subprocess.run(["tmux", "list-clients", "-F", "#{session_name}:#{window_name}"],
                           env=env, capture_output=True, text=True)
        return r.stdout.strip()

    assert wait_for(lambda: where() == "other:sleep" or where().startswith("other:"))
    yield where
    proc.kill()
    proc.wait()


def socket_of(env):
    """$TMUX as a pane of the isolated server would see it."""
    return f"{env['TMUX_TMPDIR']}/tmux-{os.getuid()}/default,0,0"


def test_go_switches_the_client_to_the_services_window(repo, env, client):
    repo.declare()
    assert x(env, "svc", "up", "hub", "api").returncode == 0

    r = x({**env, "TMUX": socket_of(env)}, "svc", "go", "hub", "api")

    assert r.returncode == 0, r.stderr
    assert wait_for(lambda: client() == f"{repo.session}:svc:api")


def test_go_on_a_service_without_a_window_fails_and_creates_nothing(repo, env):
    repo.declare()

    r = x(env, "svc", "go", "hub", "api")

    assert r.returncode == 1
    assert "svc:api" in r.stdout + r.stderr
    assert subprocess.run(["tmux", "list-sessions"], env=env,
                          capture_output=True).returncode != 0  # no server, so nothing made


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
