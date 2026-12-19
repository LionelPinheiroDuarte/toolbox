"""x hub build: the Hub dashboard's build, with Hub's local API started
first when it is down (it is declared as hub's `api` service)."""
import json
import sys

from svc_support import port_open, x

# fixtures env, repo, held_port: conftest.py


def fake_npm(env, tmp_path, port, code=0):
    """A fake `npm` first on PATH: records its cwd, its arguments and whether
    <port> was open when it ran, then exits with <code>."""
    bindir = tmp_path / "npm-bin"
    bindir.mkdir()
    log = tmp_path / "npm.json"
    script = bindir / "npm"
    script.write_text(f"""#!{sys.executable}
import json, os, socket, sys
s = socket.socket()
up = s.connect_ex(("127.0.0.1", {port})) == 0
s.close()
json.dump({{"cwd": os.getcwd(), "args": sys.argv[1:], "api_up": up}}, open({str(log)!r}, "w"))
sys.exit({code})
""")
    script.chmod(0o755)
    env["PATH"] = f"{bindir}:{env['PATH']}"
    return log


def test_build_starts_the_api_when_down_then_runs_the_dashboard_build(repo, env, tmp_path):
    repo.declare()
    log = fake_npm(env, tmp_path, repo.port)
    r = x(env, "hub", "build")
    assert r.returncode == 0, r.stderr
    ran = json.loads(log.read_text())
    assert ran["args"] == ["--prefix", "dashboard", "run", "build"]
    assert ran["cwd"] == str(repo.path.resolve())
    assert ran["api_up"] is True
    assert "svc:api" in repo.windows()


def test_build_leaves_an_api_already_up_alone(repo, env, tmp_path):
    repo.declare()
    assert x(env, "svc", "up", "hub", "api").returncode == 0
    pid = repo.pid()
    log = fake_npm(env, tmp_path, repo.port)
    r = x(env, "hub", "build")
    assert r.returncode == 0, r.stderr
    assert json.loads(log.read_text())["api_up"] is True
    assert repo.pid() == pid
    assert repo.windows().count("svc:api") == 1


def test_build_passes_the_builds_exit_code_through(repo, env, tmp_path):
    repo.declare()
    fake_npm(env, tmp_path, repo.port, code=3)
    r = x(env, "hub", "build")
    assert r.returncode == 3


def test_build_stops_when_the_api_cannot_start(repo, env, tmp_path, held_port):
    repo.declare(port=held_port)
    log = fake_npm(env, tmp_path, held_port)
    r = x(env, "hub", "build")
    assert r.returncode == 1
    assert "refused" in r.stderr
    assert not log.exists()


def test_build_without_a_hub_repo_fails_loud(env, tmp_path):
    log = fake_npm(env, tmp_path, 1)
    r = x(env, "hub", "build")
    assert r.returncode == 1
    assert "hub" in r.stderr and "not found" in r.stderr
    assert not log.exists()


def test_build_prints_the_api_line_before_the_builds_output(repo, env, tmp_path):
    # stdout is a pipe here, as under Claude Code's `!`: block-buffered
    repo.declare()
    log = fake_npm(env, tmp_path, repo.port)
    script = tmp_path / "npm-bin" / "npm"
    script.write_text(script.read_text().replace("sys.exit(", 'print("BUILD OUTPUT", flush=True)\nsys.exit('))
    r = x(env, "hub", "build")
    assert r.returncode == 0, r.stderr
    assert log.exists()
    assert r.stdout.splitlines() == [f"hub/api up http://localhost:{repo.port}", "BUILD OUTPUT"]
