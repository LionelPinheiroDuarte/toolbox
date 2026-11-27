"""Fixtures shared by the x svc tests: one fake per boundary (tmux server,
$GITHUB, claude, xdg-open, a port held outside tmux). Helpers: svc_support.py."""
import os
import shutil
import socket
import subprocess
import tempfile

import pytest

from svc_support import Repo


@pytest.fixture
def env(tmp_path):
    """An isolated tmux server (its own TMUX_TMPDIR, short enough for the
    socket path), a fake $GITHUB, a state directory of its own (opening or
    killing a project saves a list), and a fake `claude` first on PATH
    (opening a project starts it in its window: never the real one here)."""
    if not shutil.which("tmux"):
        pytest.fail("tmux is not installed: the svc tests need it")
    tmpdir = tempfile.mkdtemp(prefix="xsvc", dir="/tmp")
    github = tmp_path / "github"
    github.mkdir()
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


@pytest.fixture
def repos(env, tmp_path):
    """Makes Repos; their listeners are SIGKILLed at teardown, since a
    service may ignore every other signal."""
    made = []

    def make(project="hub"):
        r = Repo(env, tmp_path, project)
        made.append(r)
        return r

    yield make
    for r in made:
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
    """A port held by this very process: a listener outside tmux."""
    held = socket.socket()
    held.bind(("127.0.0.1", 0))
    held.listen()
    yield held.getsockname()[1]
    held.close()
