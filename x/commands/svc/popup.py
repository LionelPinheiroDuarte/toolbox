"""`x svc` with no subcommand: the fzf popup, and what fzf calls back
(`entries`, `preview`, `act`, `go`).

Its input lines follow x/utils/popup.py's convention:

    <header>\\t<row>\\t<project>\\t<name>\\t<state>

A project's header has only <header>; an error or warning line only <row>,
so neither can be picked.
"""
import os
import shlex
import sys
import tempfile

from x.commands.svc import PREFIX, config, status, window_of, windows
from x.commands.svc import control
from x.utils.popup import (BOLD, DIM, GRN, KEY, OFF, ORG, RED, YLW, ago, fzf, github_dir,
                           info_command, popup_fzf_opts, require_fzf, run, self_command,
                           tilde, wait_key, write_info)

MARKS = {"up": f"{GRN}●{OFF}", "starting": f"{ORG}◐{OFF}", "crashed": f"{RED}✗{OFF}",
         "port-taken": f"{DIM}○{OFF}", "down": " "}
WORDS = {"up": f"{GRN}up{OFF}", "starting": f"{ORG}starting{OFF}", "crashed": f"{RED}crashed{OFF}",
         "down": f"{DIM}down{OFF}"}
PANE_LINES = 15


def _project_of(path, projects):
    """The project <path> is in (the repo itself or below it), or None."""
    if not path:
        return None
    real = os.path.realpath(path)
    for p in projects:
        repo = os.path.realpath(os.path.join(github_dir(), p))
        if real == repo or real.startswith(repo + os.sep):
            return p
    return None


def _word(st, who):
    if st == "port-taken":
        return f"{DIM}port taken ({who}){OFF}" if who else f"{DIM}port taken{OFF}"
    return WORDS[st]


def _age(st, w):
    return ago(w.started) if w and w.started and st in ("up", "starting", "crashed") else ""


def entries(current=None, info_path=None):
    """The fzf input lines: file errors and warnings first, then the current
    project, the projects with a service not down, the others."""
    services, errors, warnings = config.load_all(github_dir())
    lines = [f"\t{RED}{e}{OFF}\t\t\t" for e in errors]
    lines += [f"\t{YLW}warning: {w}{OFF}\t\t\t" for w in warnings]
    if not services and not errors:
        lines.append(f"\t{DIM}no {config.FILE} in any repo of {tilde(github_dir())}{OFF}\t\t\t")
        write_info(info_path, 0, "")
        return lines

    wins = windows()
    by_project = {}
    for s in services:
        st, who = status(s, wins)
        by_project.setdefault(s.project, []).append((s, st, who, window_of(s, wins)))
    here = _project_of(current, by_project)
    running = {p for p, rows in by_project.items() if any(st != "down" for _, st, _, _ in rows)}
    order = sorted(by_project, key=lambda p: (p != here, p not in running, p))

    wn = max(len(s.name) for s in services)
    counts = {"up": 0, "other": 0}
    for p in order:
        lines.append(f"{BOLD}{p}{OFF}\t\t\t\t")
        for s, st, who, w in by_project[p]:
            counts["up" if st == "up" else "other"] += st != "down"
            age = _age(st, w)
            row = (f"  {MARKS[st]}  {s.name:<{wn}}  {DIM}:{s.port:<5}{OFF}  {_word(st, who)}"
                   + (f"  {DIM}{age}{OFF}" if age else ""))
            lines.append(f"\t{row}\t{s.project}\t{s.name}\t{st}")
    prefix = f"{counts['up']} up · " if counts["up"] else ""
    write_info(info_path, len(order) + len(errors) + len(warnings), f"{DIM}{prefix}{OFF}")
    return lines


def preview(project, name):
    s, _, error = control._find(project, name)
    if error:
        print(f"{RED}{error}{OFF}")
        return
    wins = windows()
    st, who = status(s, wins)
    w = window_of(s, wins)
    age = _age(st, w)
    out = [f"{BOLD}{s.project}/{s.name}{OFF}  {MARKS[st]} {_word(st, who)}"
           + (f" {DIM}· {age}{OFF}" if age else ""),
           f"{DIM}cmd   {OFF}{s.cmd}",
           f"{DIM}dir   {OFF}{tilde(s.dir)}",
           f"{DIM}port  {OFF}{s.port}"]
    if s.env:
        out.append(f"{DIM}env   {OFF}" + " ".join(f"{k}={v}" for k, v in s.env.items()))
    if st == "up":
        out.append(f"{DIM}link  {OFF}{control._link(s)}")
    if w:
        pane = run("tmux", "capture-pane", "-p", "-t", w.id) or ""
        tail = pane.rstrip("\n").splitlines()[-PANE_LINES:]
        if tail:
            out += ["", f"{DIM}{PREFIX}{s.name}{OFF}", *tail]
    print("\n".join(out))


def act(action, project, name):
    """What a popup key does. A failure's message stays on screen until a
    key is pressed: fzf's execute would clear it at once."""
    if action == "enter":
        s, _, error = control._find(project, name)
        up = not error and status(s, windows())[0] == "up"
        code = control.open_link(project, name) if up else control.up(project, name)
    elif action == "up":
        code = control.up(project, name)
    else:
        code = control.down(project, name)
    if code and sys.stdout.isatty():
        print(f"\n{DIM}a key to go back to the list{OFF}", end="", flush=True)
        wait_key()
    return code


def go(project, name):
    """Switch to the service's window; creates nothing."""
    s, _, error = control._find(project, name)
    w = None if error else window_of(s, windows())
    if not w:
        print(error or f"{project}/{name} has no {PREFIX}{name} window")
        if sys.stdout.isatty():  # in the popup; never block a script on /dev/tty
            wait_key()
        return 1
    verb = "switch-client" if os.environ.get("TMUX") else "attach"
    os.execvp("tmux", ["tmux", verb, "-t", w.id])


def pick(current=None):
    require_fzf("x svc")
    me = self_command("svc")
    fd, info_path = tempfile.mkstemp(prefix="x-svc.")
    os.close(fd)
    os.environ["X_SVC_INFO"] = info_path  # for the reloads
    cur = f" --current {shlex.quote(current)}" if current else ""
    reload = f"reload({me} entries{cur})"
    footer = (f"{KEY} ⏎ {OFF} ouvrir / lancer   {KEY} ^U {OFF} lancer   {KEY} ^D {OFF} arrêter\n"
              f"{KEY} ^L {OFF} fenêtre   {KEY} ^/ {OFF} aperçu\n"
              f"{GRN}●{OFF} up  {ORG}◐{OFF} starting  {RED}✗{OFF} crashed  {DIM}○{OFF} port pris")
    try:
        fzf(entries(current, info_path), [
            *popup_fzf_opts("#8cc98f", "◆ x svc", "chercher un service"),
            "--footer", footer,
            "--info-command", info_command(info_path),
            "--preview-window", "right,50%,border-left",
            "--preview", f"[ -n {{3}} ] && {me} preview {{3}} {{4}}",
            "--bind", f"enter:execute([ -n {{3}} ] && {me} act enter {{3}} {{4}})+{reload}",
            "--bind", f"ctrl-u:execute([ -n {{3}} ] && {me} act up {{3}} {{4}})+{reload}",
            "--bind", f"ctrl-d:execute([ -n {{3}} ] && {me} act down {{3}} {{4}})+{reload}",
            "--bind", f"ctrl-l:transform:[ -n {{3}} ] && echo \"become({me} go {{3}} {{4}})\"",
        ])
    finally:
        os.unlink(info_path)
