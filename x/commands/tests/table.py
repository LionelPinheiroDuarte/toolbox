"""`x tests list`: the recorded runs as a table, newest first. A run in
progress gets its summary from its log so far."""
import sys
import time

from x.commands.tests import parse, runs
from x.utils.popup import DIM, GRN, OFF, ORG, RED, YLW, plain

MARKS = {"running": ("⟳", ORG), "passed": ("✓", GRN), "failed": ("✗", RED),
         "stopped": ("■", DIM), "lost": ("?", YLW)}


def summary_of(run, st):
    if st == "running":
        return parse.parse(run.get("kind") or parse.sniff(runs.read_log(run["id"])),
                           runs.read_log(run["id"]))
    return run.get("summary") or {}


def clock(ts, now):
    """14:02 today, else 24/11 14:02."""
    t, today = time.localtime(ts), time.localtime(now)
    if t[:3] == today[:3]:
        return time.strftime("%H:%M", t)
    return time.strftime("%d/%m %H:%M", t)


def rows(all_runs, now=None, colour=False):
    now = time.time() if now is None else now
    out = [["", "repo", "kind", "summary", "start", "duration", "by"]]
    for run in all_runs:
        st = runs.status(run)
        mark, c = MARKS[st]
        end = run.get("ended") or now
        out.append([
            f"{c}{mark}{OFF}" if colour else mark,
            run.get("repo", ""), run.get("kind") or "?",
            parse.line(summary_of(run, st), st) or (st if st in ("stopped", "lost") else ""),
            clock(run.get("started", now), now),
            runs.duration(end - run.get("started", now)),
            "claude" if run.get("by") == "claude" else "",
        ])
    return out


def render(table, colour=False):
    widths = [max(len(plain(r[i])) for r in table) for i in range(len(table[0]))]
    lines = []
    for n, r in enumerate(table):
        cells = [c + " " * (w - len(plain(c))) for c, w in zip(r, widths)]
        text = "  ".join(cells).rstrip()
        lines.append(f"{DIM}{text}{OFF}" if colour and n == 0 else text)
    return "\n".join(lines)


def run(limit=20):
    all_runs = runs.load()[:limit]
    if not all_runs:
        print(f"No test runs recorded yet ({runs.RUNS}).\n"
              "Run one through the wrapper: x tests track -- <command…>")
        return
    colour = sys.stdout.isatty()
    print(render(rows(all_runs, colour=colour), colour))
