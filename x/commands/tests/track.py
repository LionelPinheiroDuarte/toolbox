"""`x tests track -- <cmd…>`: run a test command, unchanged for whoever called
it (same output, same exit code), and record it: start, end, exit code, who
started it, the full log and a summary of the results.

In a terminal the command gets a pseudo-terminal of the same size, so Jest,
pytest and Maestro keep their colours and progress display. Elsewhere
(Claude's Bash tool, a pipe) it gets a plain pipe: a pty there would put
colour codes and redraws into the caller's output.

The command runs in its own session (process group), and SIGINT, SIGTERM and
SIGHUP sent to the wrapper are passed on to that group: ctrl-c still stops
it, and so will the popup, which sends SIGINT to the group recorded as pgid.
Those signals are put back to their default in the command: a shell's
background job (Claude's run_in_background among them) inherits SIGINT
ignored, and could not be stopped otherwise.
"""
import fcntl
import os
import pty
import select
import signal
import subprocess
import sys
import termios
import time

from x.commands.tests import parse, runs

FORWARDED = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
# once the command is gone, how long to wait for what a child it left
# behind (a Jest worker, a daemon) might still write
DRAIN_S = 0.2


def _default_signals():
    for s in FORWARDED:
        signal.signal(s, signal.SIG_DFL)


def _git(d, *args):
    try:
        p = subprocess.run(["git", "-C", d, *args], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def _where(d):
    """(repo name, branch) of <d>: the repo's top folder, else <d> itself."""
    top = _git(d, "rev-parse", "--show-toplevel")
    branch = _git(d, "rev-parse", "--abbrev-ref", "HEAD") if top else None
    return os.path.basename(top or d.rstrip("/")) or d, branch or ""


def _spawn_pty():
    """The command on a new pty sized like our terminal: (pid, read fd)."""
    try:
        size = fcntl.ioctl(sys.stdout.fileno(), termios.TIOCGWINSZ, b"\0" * 8)
    except OSError:
        size = None
    pid, fd = pty.fork()  # the child gets its own session, the pty as its terminal
    if pid == 0:
        return 0, None, size
    if size:
        try:
            fcntl.ioctl(fd, termios.TIOCSWINSZ, size)
        except OSError:
            pass
    return pid, fd, size


def _pump(fd, pid, sinks):
    """Copy what the command writes to every sink until it has exited (and its
    output is drained); return its wait status."""
    wait_status, exited_at = None, None
    while True:
        if wait_status is None:
            done, st = os.waitpid(pid, os.WNOHANG)
            if done:
                wait_status, exited_at = st, time.monotonic()
        timeout = 0.1 if wait_status is None else DRAIN_S
        try:
            ready, _, _ = select.select([fd], [], [], timeout)
        except InterruptedError:
            continue
        if not ready:
            if wait_status is not None and time.monotonic() - exited_at >= DRAIN_S:
                return wait_status
            continue
        try:
            data = os.read(fd, 65536)
        except OSError:  # EIO: the pty's other end is closed
            data = b""
        if not data:
            if wait_status is None:
                _, wait_status = os.waitpid(pid, 0)
            return wait_status
        for sink in sinks:
            sink.write(data)
            sink.flush()


def _exit_code(wait_status):
    code = os.waitstatus_to_exitcode(wait_status)
    return 128 - code if code < 0 else code


def track(argv):
    if not argv:
        print("Usage: x tests track -- <command…>", file=sys.stderr)
        return 2
    d = os.getcwd()
    repo, branch = _where(d)
    run = {"id": runs.new_id(), "repo": repo, "dir": d, "branch": branch,
           "kind": parse.kind_of(argv), "cmd": list(argv),
           "by": "claude" if os.environ.get("CLAUDECODE") == "1" else "me",
           "started": time.time(), "pid": os.getpid()}
    try:
        runs.prune()
    except Exception:  # noqa: BLE001 - housekeeping never stops a run
        pass
    os.makedirs(runs.RUNS, exist_ok=True)
    log = open(runs.path(run["id"], "log"), "wb")
    out = sys.stdout.buffer
    use_pty = sys.stdout.isatty()

    if use_pty:
        pid, fd, _ = _spawn_pty()
        if pid == 0:  # the child
            _default_signals()
            try:
                os.execvp(argv[0], argv)
            except OSError as e:
                os.write(2, f"x tests track: {argv[0]}: {e.strerror}\n".encode())
            os._exit(127)
        proc = None
    else:
        r, w = os.pipe()
        try:
            proc = subprocess.Popen(argv, stdout=w, stderr=w, start_new_session=True,
                                    preexec_fn=_default_signals)
        except OSError as e:
            os.close(r)
            os.close(w)
            msg = "command not found" if isinstance(e, FileNotFoundError) else e.strerror
            print(f"x tests track: {argv[0]}: {msg}", file=sys.stderr)
            log.close()
            run.update(ended=time.time(), exit=127, summary={})
            runs.write(run)
            return 127
        os.close(w)
        pid, fd = proc.pid, r

    run["pgid"] = pid  # its own session: the group id is its pid
    runs.write(run)

    def forward(signum, _frame):
        try:
            os.killpg(pid, signum)
        except OSError:
            pass
    previous = {s: signal.signal(s, forward) for s in FORWARDED}
    try:
        wait_status = _pump(fd, pid, [out, log])
    finally:
        for s, handler in previous.items():
            signal.signal(s, handler)
        os.close(fd)
        log.close()
    if proc is not None:
        proc.returncode = os.waitstatus_to_exitcode(wait_status)  # already reaped
    code = _exit_code(wait_status)

    text = runs.read_log(run["id"])
    kind = run["kind"] or parse.sniff(text)
    run.update(kind=kind, ended=time.time(), exit=code,
               summary=parse.parse(kind, text, finished=True))
    runs.write(run)
    return code
