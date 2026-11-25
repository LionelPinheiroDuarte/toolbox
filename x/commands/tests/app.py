"""`x tests`: the popup. One row per recorded run on a timeline that ends at
"now", the selected run's detail under it, refreshed every 2 s from the
records `x tests track` writes (only local files: nothing waits on the
network).

Keys: enter = the log · x = stop · r = run again · + / - = zoom ·
/ = filter (esc clears it) · q / esc = close.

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

from x.commands.tests import parse, runs, timeline

REFRESH_S = 2
# status → (mark, colour); the colours are x/utils/popup.py's palette
STYLE = {
    "running": ("⟳", "#f0a45d"), "passed": ("✓", "#8cc98f"), "failed": ("✗", "#ef8f8f"),
    "stopped": ("■", "#8b93a3"), "lost": ("?", "#e5c07b"),
}
DIM = "#8b93a3"
FIXED = {"mark": 1, "repo": 12, "kind": 10, "status": 16, "by": 6}
LOG_TAIL = 6


def summary_of(run, status):
    """The recorded summary; for a run in progress, its log so far."""
    if status != "running":
        return run.get("summary") or {}
    text = runs.read_log(run["id"])
    return parse.parse(run.get("kind") or parse.sniff(text), text)


def matches(run, status, query):
    """Whether <run> shows under the filter <query>: every word of it must be
    in its repo, kind, status, branch, command or "claude"."""
    hay = " ".join([run.get("repo", ""), run.get("kind") or "", status, run.get("branch", ""),
                    " ".join(run.get("cmd", [])), run.get("by", "")]).lower()
    return all(w in hay for w in query.lower().split())


def bar_cell(run, status, summary, now, span, width):
    colour = STYLE[status][1]
    b = timeline.bar(run.get("started", now), run.get("ended"), now, span, width,
                     timeline.fraction(summary) if status == "running" else None)
    if b is None:
        return Text(timeline.before(run.get("started", now), now), style=DIM)
    col, done, grow = b
    fill = "░" if status == "lost" else "█"
    t = Text(" " * col)
    t.append(fill * done, style=colour)
    t.append("▒" * grow, style=colour)
    return t


def status_cell(run, status, summary, now):
    mark, colour = STYLE[status]
    took = runs.duration((run.get("ended") or now) - run.get("started", now))
    extra = summary.get("progress", "") if status == "running" else ""
    return Text(" ".join(x for x in (mark, extra, took) if x), style=colour)


def detail(run, status, summary, now):
    """The selected run, under the timeline."""
    mark, colour = STYLE[status]
    t = Text()
    t.append(f"{mark} {run.get('kind') or '?'}", style=f"bold {colour}")
    t.append(f" · {run.get('repo', '')}")
    if run.get("branch"):
        t.append(f" · {run['branch']}", style=DIM)
    start = time.strftime("%H:%M:%S", time.localtime(run.get("started", now)))
    end = time.strftime("%H:%M:%S", time.localtime(run["ended"])) if run.get("ended") else "…"
    took = runs.duration((run.get("ended") or now) - run.get("started", now))
    t.append(f"    {start} → {end}  {took}")
    if run.get("exit") is not None:
        t.append(f"  exit {run['exit']}", style=DIM)
    t.append("\n")
    t.append(shlex.join(run.get("cmd", [])), style=DIM)
    if run.get("by") == "claude":
        t.append("   started by Claude", style=DIM)
    line = parse.line(summary, status)
    if line:
        t.append(f"\n{line}", style=colour)
    failures = summary.get("failures") or []
    if failures:
        t.append(f"\n\nfailed ({len(failures)})", style="bold")
        for name in failures[:8]:
            t.append(f"\n● {name}", style=STYLE["failed"][1])
        if len(failures) > 8:
            t.append(f"\n… {len(failures) - 8} more", style=DIM)
    if summary.get("error"):
        t.append(f"\n{summary['error']}", style=DIM)
    tail = [l for l in parse.clean(runs.read_log(run["id"])).splitlines() if l.strip()][-LOG_TAIL:]
    if tail:
        t.append("\n\nlog", style="bold")
        for l in tail:
            t.append(f"\n{l[:200]}", style=DIM)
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
        Binding("x", "stop", "stop"),
        Binding("r", "rerun", "run again"),
        Binding("plus,+,=", "zoom(-1)", "zoom in", key_display="+"),
        Binding("minus,-", "zoom(1)", "zoom out", key_display="-"),
        Binding("slash", "filter", "filter", key_display="/"),
        Binding("q", "quit", "close"),
        Binding("escape", "back", show=False),
    ]

    def __init__(self, now=time.time):
        super().__init__()
        self.now = now
        self.span = timeline.DEFAULT_SPAN
        self.query_text = ""
        self.shown = []  # (run, status, summary), in row order
        self.width = 0

    def compose(self) -> ComposeResult:
        yield Static(id="top")
        yield Input(placeholder="filter: repo, kind, status, branch…", id="filter")
        with Vertical():
            yield RunsTable(id="runs", cursor_type="row", zebra_stripes=False)
            yield Static(id="detail")
        yield Footer()

    def on_mount(self):
        self.reload()
        self.set_interval(REFRESH_S, self.reload)
        self.query_one("#runs").focus()

    def on_resize(self, _event):
        self.reload()

    # --- the list --------------------------------------------------------

    def timeline_width(self):
        cols = len(FIXED) + 1
        return max(10, self.size.width - sum(FIXED.values()) - 2 * cols - 2)

    def selected(self):
        table = self.query_one("#runs", DataTable)
        if not self.shown or table.cursor_row is None or table.cursor_row >= len(self.shown):
            return None
        return self.shown[table.cursor_row]

    def reload(self):
        now = self.now()
        table = self.query_one("#runs", DataTable)
        keep = self.selected()
        keep_id = keep[0]["id"] if keep else None
        width = self.timeline_width()
        if width != self.width or not table.columns:
            self.width = width
            table.clear(columns=True)
            for key, w in FIXED.items():
                if key == "status":
                    table.add_column(Text(timeline.axis(now, self.span, width), style=DIM),
                                     width=width, key="timeline")
                table.add_column("" if key == "mark" else key, width=w, key=key)
        else:
            table.clear()
            table.columns["timeline"].label = Text(timeline.axis(now, self.span, width), style=DIM)
        # oldest at the top, the newest at the bottom, next to "now"
        self.shown = []
        for run in reversed(runs.load()):
            st = runs.status(run)
            if matches(run, st, self.query_text):
                self.shown.append((run, st, summary_of(run, st)))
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
        t.append(f"   {time.strftime('%H:%M', time.localtime(now))} · last {span}", style=DIM)
        if running:
            t.append(f"   ⟳ {running}", style=STYLE["running"][1])
        if failed:
            t.append(f"   ✗ {failed}", style=STYLE["failed"][1])
        if self.query_text:
            t.append(f"   filter: {self.query_text}", style=DIM)
        self.query_one("#top", Static).update(t)

    def update_detail(self):
        sel = self.selected()
        box = self.query_one("#detail", Static)
        if sel is None:
            box.update(Text("No test run recorded yet. They show up here as soon as one goes "
                            "through `x tests track` (Claude's do, through the track-tests hook).",
                            style=DIM))
            return
        box.update(detail(*sel, self.now()))

    def on_data_table_row_highlighted(self, _event):
        self.update_detail()

    # --- keys ------------------------------------------------------------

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

    def action_log(self):
        sel = self.selected()
        if not sel:
            return
        path = runs.path(sel[0]["id"], "log")
        if os.environ.get("TMUX"):
            subprocess.run(["tmux", "new-window", "-n", "log", "less", "-R", "+G", path])
        else:
            with self.suspend():
                subprocess.run(["less", "-R", "+G", path])

    def action_stop(self):
        sel = self.selected()
        if not sel or sel[1] != "running":
            self.notify("That run is not in progress.", severity="warning")
            return
        run = sel[0]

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
        run = sel[0]
        if not os.environ.get("TMUX"):
            self.notify("Running it again needs tmux (it opens a window).", severity="warning")
            return
        cmd = "x tests track -- " + shlex.join(run.get("cmd", []))
        # the window stays open on the result until a key is pressed
        script = f"{cmd}; printf '\\n[exit %s] press enter to close' $?; read _"
        subprocess.run(["tmux", "new-window", "-d", "-n", "tests", "-c",
                        run.get("dir") or os.getcwd(), script])
        self.notify(f"Running again in a tmux window: {shlex.join(run.get('cmd', []))}")


def run():
    TestsApp().run()
