"""`x tests`: the popup. One row per test run, local or CI, on a timeline that
ends at "now", and the selected run's detail under it.

Local runs come from the records `x tests track` writes, read every 2 s.
CI runs come from a cache (see ci.py) that a background thread refreshes
with `gh` every 30 s, every 10 s while a CI run is in progress: the display
only reads files, so nothing in it waits on the network. Nothing runs once
the popup is closed.

Keys: enter = the log · o = the CI run on GitHub · x = stop · r = run again
(failed CI jobs, after a confirmation: it costs Actions minutes) · tab =
Local / CI / All · + / - = zoom · / = filter (esc clears it) · q / esc =
close.

Imported only by `x tests` itself: Textual is an optional extra
(toolbox[tui]), and the rest of x starts without it.
"""
import os
import shlex
import signal
import subprocess
import time

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import DataTable, Footer, Input, Static

from x.commands.tests import ci, parse, runs, timeline

REFRESH_S = 2
CI_EVERY_S = 30
CI_BUSY_EVERY_S = 10  # while a CI run is in progress
# status → (mark, colour); the colours are x/utils/popup.py's palette
STYLE = {
    "running": ("⟳", "#f0a45d"), "passed": ("✓", "#8cc98f"), "failed": ("✗", "#ef8f8f"),
    "stopped": ("■", "#8b93a3"), "lost": ("?", "#e5c07b"),
}
DIM = "#8b93a3"
FIXED = {"mark": 1, "repo": 12, "kind": 10, "status": 16, "by": 6}
LOG_TAIL = 6
TABS = ("all", "local", "ci")
TAB_NAMES = {"all": "All", "local": "Local", "ci": "CI"}


def is_ci(run):
    return run.get("source") == "ci"


def summary_of(run, status, jobs=None):
    """The recorded summary; for a local run in progress, its log so far; for
    a CI run, its failed jobs once they are known."""
    if is_ci(run):
        return {"failures": ci.failures(jobs)} if jobs else {}
    if status != "running":
        return run.get("summary") or {}
    text = runs.read_log(run["id"])
    return parse.parse(run.get("kind") or parse.sniff(text), text)


def matches(run, status, query):
    """Whether <run> shows under the filter <query>: every word of it must be
    in its repo, kind, status, branch, command, workflow, title or "claude"."""
    hay = " ".join([run.get("repo", ""), run.get("kind") or "", status, run.get("branch", ""),
                    " ".join(run.get("cmd", [])), run.get("by", ""), run.get("workflow", ""),
                    run.get("title", "")]).lower()
    return all(w in hay for w in query.lower().split())


def bar_cell(run, status, summary, now, span, width):
    colour = STYLE[status][1]
    b = timeline.bar(run.get("started") or now, run.get("ended"), now, span, width,
                     timeline.fraction(summary) if status == "running" else None)
    if b is None:
        return Text(timeline.before(run.get("started") or now, now), style=DIM)
    col, done, grow = b
    fill = "░" if status == "lost" else "█"
    t = Text(" " * col)
    t.append(fill * done, style=colour)
    t.append("▒" * grow, style=colour)
    return t


def took(run, now):
    return runs.duration((run.get("ended") or now) - (run.get("started") or now))


def status_cell(run, status, summary, now):
    mark, colour = STYLE[status]
    extra = summary.get("progress", "") if status == "running" else ""
    return Text(" ".join(x for x in (mark, extra, took(run, now)) if x), style=colour)


def _head(t, run, status, now):
    mark, colour = STYLE[status]
    name = run.get("workflow") if is_ci(run) else run.get("kind")
    t.append(f"{mark} {name or '?'}", style=f"bold {colour}")
    t.append(f" · {run.get('repo', '')}")
    if run.get("branch"):
        t.append(f" · {run['branch']}", style=DIM)
    start = time.strftime("%H:%M:%S", time.localtime(run.get("started") or now))
    end = time.strftime("%H:%M:%S", time.localtime(run["ended"])) if run.get("ended") else "…"
    t.append(f"    {start} → {end}  {took(run, now)}")


def _failures(t, failures):
    if failures:
        t.append(f"\n\nfailed ({len(failures)})", style="bold")
        for name in failures[:8]:
            t.append(f"\n● {name}", style=STYLE["failed"][1])
        if len(failures) > 8:
            t.append(f"\n… {len(failures) - 8} more", style=DIM)


def detail(run, status, summary, now):
    """A local run, under the timeline."""
    colour = STYLE[status][1]
    t = Text()
    _head(t, run, status, now)
    if run.get("exit") is not None:
        t.append(f"  exit {run['exit']}", style=DIM)
    t.append("\n")
    t.append(shlex.join(run.get("cmd", [])), style=DIM)
    if run.get("by") == "claude":
        t.append("   started by Claude", style=DIM)
    line = parse.line(summary, status)
    if line:
        t.append(f"\n{line}", style=colour)
    _failures(t, summary.get("failures") or [])
    if summary.get("error"):
        t.append(f"\n{summary['error']}", style=DIM)
    tail = [l for l in parse.clean(runs.read_log(run["id"])).splitlines() if l.strip()][-LOG_TAIL:]
    if tail:
        t.append("\n\nlog", style="bold")
        for l in tail:
            t.append(f"\n{l[:200]}", style=DIM)
    return t


def detail_ci(run, status, jobs, now):
    """A CI run: its title, link, jobs (with the step in progress) and the
    failed ones. <jobs> is gh's JSON, None while it is being fetched, or an
    error message."""
    t = Text()
    _head(t, run, status, now)
    t.append(f"\n{run.get('title', '')}")
    t.append(f"   {run.get('event', '')}", style=DIM)
    t.append(f"\n{run.get('url', '')}", style=DIM)
    if isinstance(jobs, str):
        t.append(f"\n\njobs: {jobs}", style=DIM)
        return t
    if jobs is None:
        t.append("\n\njobs …", style=DIM)
        return t
    lines = ci.job_lines(jobs)
    if lines:
        t.append("\n\njobs", style="bold")
        for st, name, step in lines:
            mark, colour = STYLE.get(st, STYLE["lost"])
            t.append(f"\n{mark} {name}", style=colour)
            if step:
                t.append(f"  ⟳ {step}", style=DIM)
    _failures(t, ci.failures(jobs))
    return t


class RunsTable(DataTable):
    """The table, with enter opening the log (DataTable's own enter only
    selects the row) and shown in the footer."""
    BINDINGS = [Binding("enter", "app.log", "log", key_display="⏎")]


class Confirm(ModalScreen):
    """y / n, for what cannot be taken back."""
    BINDINGS = [Binding("y", "answer(True)", "yes"), Binding("n", "answer(False)", "no"),
                Binding("escape", "answer(False)", "no", show=False)]
    DEFAULT_CSS = """
    Confirm { align: center middle; }
    Confirm > Static { width: auto; max-width: 70; padding: 1 2; border: round #f0a45d;
                       background: $panel; }
    """

    def __init__(self, question):
        super().__init__()
        self.question = question

    def compose(self) -> ComposeResult:
        yield Static(f"{self.question}  [b]y[/b] / [b]n[/b]")

    def action_answer(self, yes):
        self.dismiss(yes)


class TestsApp(App):
    TITLE = "x tests"
    ENABLE_COMMAND_PALETTE = False
    CSS = """
    #top { height: 1; padding: 0 1; }
    #filter { display: none; height: 3; }
    #filter.shown { display: block; }
    #runs { height: 1fr; }
    #detail { height: auto; max-height: 50%; padding: 0 1; border-top: solid #5a6273; }
    """
    BINDINGS = [
        Binding("o", "open", "GitHub"),
        Binding("x", "stop", "stop"),
        Binding("r", "rerun", "run again"),
        Binding("tab", "next_tab", "local/CI", priority=True, key_display="⇥"),
        Binding("plus,+,=", "zoom(-1)", "zoom in", key_display="+"),
        Binding("minus,-", "zoom(1)", "zoom out", key_display="-"),
        Binding("slash", "filter", "filter", key_display="/"),
        Binding("q", "quit", "close"),
        Binding("escape", "back", show=False),
    ]

    def __init__(self, now=time.time, ci_refresh=ci.refresh, ci_discover=ci.discover,
                 ci_jobs=ci.jobs_of, gh=subprocess.run):
        """The CI functions are parameters so tests can run without gh."""
        super().__init__()
        self.now = now
        self.ci_refresh, self.ci_discover, self.ci_jobs, self.gh = ci_refresh, ci_discover, ci_jobs, gh
        self.span = timeline.DEFAULT_SPAN
        self.tab = "all"
        self.query_text = ""
        self.shown = []  # (run, status, summary), in row order
        self.width = 0
        self.cache = ci.read_cache()
        self.ci_repos = None  # discovered once, in the background
        self.ci_busy = False
        self.ci_force = False
        self.jobs = {}  # CI run id → (gh's jobs JSON or an error, when fetched)
        self.jobs_busy = set()

    def compose(self) -> ComposeResult:
        yield Static(id="top")
        yield Input(placeholder="filter: repo, kind, status, branch, workflow…", id="filter")
        with Vertical():
            yield RunsTable(id="runs", cursor_type="row", zebra_stripes=False)
            yield Static(id="detail")
        yield Footer()

    def on_mount(self):
        self.reload()
        self.set_interval(REFRESH_S, self.reload)
        if self.ci_refresh:
            self.tick_ci()
            self.set_interval(CI_BUSY_EVERY_S, self.tick_ci)
        self.query_one("#runs").focus()

    def on_resize(self, _event):
        self.reload()

    # --- CI in the background --------------------------------------------

    def tick_ci(self):
        """Start a CI refresh when the cache is old enough (another popup may
        have refreshed it: the cache is shared)."""
        if self.ci_busy:
            return
        fetched = ci.read_cache()["fetched"]
        age = self.now() - fetched if fetched else None
        busy = any(r.get("status") == "running" for r in self.cache["runs"])
        due = (age is None or age >= CI_EVERY_S or (busy and age >= CI_BUSY_EVERY_S)
               or self.ci_force)
        if due:
            self.ci_busy, self.ci_force = True, False
            self.run_worker(self._refresh_ci, thread=True, group="ci", exclusive=True)

    def _refresh_ci(self):
        try:
            if self.ci_repos is None:
                self.ci_repos = self.ci_discover()
            self.ci_refresh(self.ci_repos)
        except Exception as e:  # noqa: BLE001 - shown in the top line, never fatal
            self.cache["errors"] = {"gh": str(e)}
        finally:
            self.ci_busy = False
        self.call_from_thread(self.reload)

    def want_jobs(self, run, status):
        """Fetch the jobs of the selected CI run, once, and again every 10 s
        while it runs."""
        known = self.jobs.get(run["id"])
        stale = known is None or (status == "running" and self.now() - known[1] >= CI_BUSY_EVERY_S)
        if not stale or run["id"] in self.jobs_busy or not self.ci_jobs:
            return
        self.jobs_busy.add(run["id"])

        def work():
            try:
                jobs = self.ci_jobs(run)
            except Exception as e:  # noqa: BLE001
                jobs = f"could not read them ({e})"
            self.jobs[run["id"]] = (jobs, self.now())
            self.jobs_busy.discard(run["id"])
            self.call_from_thread(self.update_detail)
        self.run_worker(work, thread=True, group="jobs")

    # --- the list --------------------------------------------------------

    def timeline_width(self):
        cols = len(FIXED) + 1
        return max(10, self.size.width - sum(FIXED.values()) - 2 * cols - 2)

    def selected(self):
        table = self.query_one("#runs", DataTable)
        if not self.shown or table.cursor_row is None or table.cursor_row >= len(self.shown):
            return None
        return self.shown[table.cursor_row]

    def all_runs(self):
        local = runs.load() if self.tab != "ci" else []
        remote = self.cache["runs"] if self.tab != "local" else []
        return sorted(local + remote, key=lambda r: r.get("started") or 0)

    def reload(self):
        now = self.now()
        self.cache = ci.read_cache()
        table = self.query_one("#runs", DataTable)
        keep = self.selected()
        keep_id = keep[0]["id"] if keep else None
        width = self.timeline_width()
        axis = Text(timeline.axis(now, self.span, width), style=DIM)
        if width != self.width or not table.columns:
            self.width = width
            table.clear(columns=True)
            for key, w in FIXED.items():
                if key == "status":
                    table.add_column(axis, width=width, key="timeline")
                table.add_column("" if key == "mark" else key, width=w, key=key)
        else:
            table.clear()
            table.columns["timeline"].label = axis
        # oldest at the top, the newest at the bottom, next to "now"
        self.shown = []
        for run in self.all_runs():
            st = runs.status(run)
            if matches(run, st, self.query_text):
                jobs = self.jobs.get(run["id"], (None,))[0] if is_ci(run) else None
                self.shown.append((run, st, summary_of(run, st, jobs if isinstance(jobs, dict)
                                                       else None)))
        for run, st, summary in self.shown:
            table.add_row(
                Text(STYLE[st][0], style=STYLE[st][1]),
                Text(run.get("repo", "")[:FIXED["repo"]]),
                Text((run.get("kind") or "?")[:FIXED["kind"]], style=DIM),
                bar_cell(run, st, summary, now, self.span, width),
                status_cell(run, st, summary, now),
                Text("claude" if run.get("by") == "claude" else "", style=DIM),
                key=run["id"])
        ids = [r["id"] for r, _, _ in self.shown]
        if ids:
            table.move_cursor(row=ids.index(keep_id) if keep_id in ids else len(ids) - 1,
                              scroll=keep_id not in ids)
        self.update_top(now)
        self.update_detail()

    def update_top(self, now):
        running = sum(1 for _, st, _ in self.shown if st == "running")
        failed = sum(1 for _, st, _ in self.shown if st == "failed")
        span = {900: "15 min", 3600: "1 h", 10800: "3 h", 86400: "24 h"}[self.span]
        t = Text("x tests", style="bold")
        for tab in TABS:
            style = "bold reverse" if tab == self.tab else DIM
            t.append("  ")
            t.append(f" {TAB_NAMES[tab]} ", style=style)
        t.append(f"   {time.strftime('%H:%M', time.localtime(now))} · last {span}", style=DIM)
        if running:
            t.append(f"   ⟳ {running}", style=STYLE["running"][1])
        if failed:
            t.append(f"   ✗ {failed}", style=STYLE["failed"][1])
        if self.query_text:
            t.append(f"   filter: {self.query_text}", style=DIM)
        if self.tab != "local" and self.ci_refresh:
            fetched = self.cache["fetched"]
            if self.ci_busy and not fetched:
                t.append("   CI: reading…", style=DIM)
            elif fetched:
                t.append(f"   CI {runs.duration(now - fetched)} ago", style=DIM)
            if self.cache["errors"]:
                t.append("   CI unreachable: " + ", ".join(sorted(self.cache["errors"])),
                         style=STYLE["lost"][1])
        self.query_one("#top", Static).update(t)

    def update_detail(self):
        sel = self.selected()
        box = self.query_one("#detail", Static)
        if sel is None:
            box.update(Text(self.empty_text(), style=DIM))
            return
        run, st, summary = sel
        if is_ci(run):
            self.want_jobs(run, st)
            jobs = self.jobs.get(run["id"], (None,))[0]
            box.update(detail_ci(run, st, jobs, self.now()))
        else:
            box.update(detail(run, st, summary, self.now()))

    def empty_text(self):
        if self.query_text:
            return "No run matches the filter."
        if self.tab == "ci":
            if self.ci_busy and not self.cache["fetched"]:
                return "Reading the CI runs…"
            watched = ", ".join(r["repo"] for r in self.ci_repos or []) or "none found yet"
            return (f"No CI run in the last 24 h. Watched: {watched}. "
                    f"Add or remove some in {ci.CONFIG}.")
        return ("No test run recorded yet. They show up here as soon as one goes through "
                "`x tests track` (Claude's do, through the track-tests hook).")

    def on_data_table_row_highlighted(self, _event):
        self.update_detail()

    # --- keys ------------------------------------------------------------

    def action_next_tab(self):
        self.tab = TABS[(TABS.index(self.tab) + 1) % len(TABS)]
        self.reload()

    def action_zoom(self, step):
        self.span = timeline.zoom(self.span, step)
        self.width = 0  # new axis
        self.reload()

    def action_filter(self):
        box = self.query_one("#filter", Input)
        box.add_class("shown")
        box.focus()

    def on_input_changed(self, event):
        self.query_text = event.value
        self.reload()

    def on_input_submitted(self, _event):
        self.query_one("#runs").focus()

    def action_back(self):
        """escape: out of the filter (cleared) if it is open, else close."""
        box = self.query_one("#filter", Input)
        if not box.has_class("shown"):
            self.exit()
            return
        box.value = ""
        box.remove_class("shown")
        self.query_text = ""
        self.reload()
        self.query_one("#runs").focus()

    def _window(self, shell_command, name):
        """<shell_command> in a new tmux window, or in place outside tmux."""
        if os.environ.get("TMUX"):
            self.gh(["tmux", "new-window", "-n", name, shell_command])
        else:
            with self.suspend():
                self.gh(["sh", "-c", shell_command])

    def _gh_in_background(self, args, done):
        def work():
            p = self.gh(["gh", *args], capture_output=True, text=True)
            ok = getattr(p, "returncode", 0) == 0
            err = (getattr(p, "stderr", "") or "").strip().splitlines()
            self.call_from_thread(self.notify, done if ok else f"gh: {err[-1] if err else 'failed'}",
                                  severity="information" if ok else "error")
            self.ci_force = True
        self.run_worker(work, thread=True, group="gh")

    def action_log(self):
        sel = self.selected()
        if not sel:
            return
        run, st, _ = sel
        if is_ci(run):
            which = "--log-failed" if st == "failed" else "--log"
            cmd = (f"gh run view {run['run_id']} -R {shlex.quote(run['nwo'])} {which} "
                   f"| less -R +G")
            self._window(cmd, "ci log")
        else:
            self._window("less -R +G " + shlex.quote(runs.path(run["id"], "log")), "log")

    def action_open(self):
        sel = self.selected()
        if not sel or not is_ci(sel[0]):
            self.notify("o opens a CI run on GitHub: select one (tab shows them).",
                        severity="warning")
            return
        run = sel[0]
        self.gh(["gh", "run", "view", str(run["run_id"]), "-R", run["nwo"], "--web"],
                capture_output=True)

    def action_stop(self):
        sel = self.selected()
        if not sel or sel[1] != "running":
            self.notify("That run is not in progress.", severity="warning")
            return
        run = sel[0]
        if is_ci(run):
            self._gh_in_background(["run", "cancel", str(run["run_id"]), "-R", run["nwo"]],
                                   f"Cancelling {run['workflow']} on {run['repo']}.")
            return

        def stop(yes=True):
            if not yes:
                return
            try:
                os.killpg(run["pgid"], signal.SIGINT)
                self.notify(f"Stopping {run.get('kind') or 'the run'} in {run.get('repo')}.")
            except (KeyError, OSError) as e:
                self.notify(f"Could not stop it: {e}", severity="error")
            self.reload()
        if run.get("by") == "claude":
            self.push_screen(Confirm("Claude started this run: its command will just fail. "
                                     "Stop it?"), stop)
        else:
            stop()

    def action_rerun(self):
        sel = self.selected()
        if not sel:
            return
        run, st, _ = sel
        if is_ci(run):
            if st != "failed":
                self.notify("Only a failed CI run is run again (its failed jobs).",
                            severity="warning")
                return

            def rerun(yes):
                if yes:
                    self._gh_in_background(
                        ["run", "rerun", str(run["run_id"]), "--failed", "-R", run["nwo"]],
                        f"Running the failed jobs of {run['workflow']} on {run['repo']} again.")
            self.push_screen(Confirm(
                f"Run the failed jobs of {run['workflow']} on {run['repo']} ({run['branch']}) "
                f"again? It costs Actions minutes: the last run took {took(run, self.now())}."),
                rerun)
            return
        if not os.environ.get("TMUX"):
            self.notify("Running it again needs tmux (it opens a window).", severity="warning")
            return
        cmd = "x tests track -- " + shlex.join(run.get("cmd", []))
        # the window stays open on the result until a key is pressed
        script = f"{cmd}; printf '\\n[exit %s] press enter to close' $?; read _"
        self.gh(["tmux", "new-window", "-d", "-n", "tests", "-c",
                 run.get("dir") or os.getcwd(), script])
        self.notify(f"Running again in a tmux window: {shlex.join(run.get('cmd', []))}")


def run():
    TestsApp().run()
