"""x svc up, down, open (brief: docs/features/svc.md, slice 3b)."""
import os
import time

import pytest

from svc_support import port_open, rows, tmux, tmux_run, wait_for, x_svc


# fixtures env, repo, xdg, held_port: conftest.py; helpers: svc_support.py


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


def test_up_refuses_a_port_held_by_another_process(repo, env, held_port):
    # 3b.5
    port = held_port
    repo.declare(port=port)
    r = x_svc(env, "up", "hub", "api")
    assert r.returncode == 1
    assert str(port) in r.stderr
    assert str(os.getpid()) in r.stderr
    assert repo.windows() == []
    assert port_open(port)


def test_up_that_never_listens_fails_after_its_timeout_and_leaves_the_window(repo, env):
    # 3b.6
    repo.declare(cmd="sleep 600", extra="timeout = 1\n")
    start = time.time()
    r = x_svc(env, "up", "hub", "api")
    elapsed = time.time() - start
    assert r.returncode == 1
    # wall clock around timeout = 1: waited it out, then gave up (the upper
    # bound is loose on purpose, for a loaded machine)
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


def test_down_refuses_a_port_held_by_another_process(repo, env, held_port):
    # 3b.11
    port = held_port
    repo.declare(port=port)
    r = x_svc(env, "down", "hub", "api")
    assert r.returncode == 1
    assert r.stderr.strip() != ""
    assert r.stdout == ""
    assert port_open(port)


# --- open (3b.12) ----------------------------------------------------------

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
    # a negative check, so a bounded wait: an xdg-open spawned later than
    # 0.3 s would be missed (open refuses before spawning anything, though)
    time.sleep(0.3)
    assert not xdg.exists()


# --- unknown project, unknown service, invalid service (3b.13) -------------

@pytest.mark.parametrize("verb", ["up", "down", "open"])
@pytest.mark.parametrize("case", ["unknown-project", "no-file", "unknown-service", "invalid-service"])
def test_a_bad_target_fails_on_one_stderr_line_and_touches_nothing(repo, env, verb, case):
    # 3b.13
    if case == "invalid-service":
        (repo.path / ".x-services.toml").write_text('[api]\ncmd = "sleep 600"\n')  # no port
    elif case != "no-file":
        repo.declare()
    project, name = {"unknown-project": ("nope", "api"), "no-file": ("hub", "api"),
                     "unknown-service": ("hub", "nope"), "invalid-service": ("hub", "api")}[case]
    r = x_svc(env, verb, project, name)
    assert r.returncode == 1
    assert r.stdout == ""
    assert len(r.stderr.strip().splitlines()) == 1
    # the test starts with no tmux server: none afterwards means no window made
    assert tmux_run(env, "list-sessions").returncode != 0
