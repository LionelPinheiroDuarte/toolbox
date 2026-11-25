# tests

**What it does:** records every test run (Jest, pytest, Maestro, Playwright): when it started and
ended, its exit code, who started it (me or Claude), its full log, and what it found (passed and
failed counts, the names of the failed tests). `x tests list` shows them. It is the first slice of
a tmux popup that will show local and CI runs live, on a timeline; see the
[brief](../../../docs/features/tests-popup.md).

```
x tests track -- <command…>   run the command and record it
x tests list [-n 20]          the recorded runs, newest first (also: plain `x tests`)
```

```
   repo   kind     summary                     start   duration  by
⟳  bapix  maestro  6/17 · 06f-import-replace   14:02   3m12
✗  bapix  jest     2 failed · 40 passed        13:51   48s       claude
✓  hub    pytest   87 passed                   13:28   6s
■  hub    pytest   stopped                     13:20   2s
```

| Mark | Meaning |
|------|---------|
| `⟳` | Running. The summary comes from the log so far: `N/M` and the current flow or suite, pytest's `[ 44%]` |
| `✓` | Exited 0 |
| `✗` | Exited non-zero |
| `■` | Stopped: ctrl-c or SIGTERM (exit 130 or 143) |
| `?` | Lost: no end was recorded and the wrapper is gone (killed with SIGKILL, terminal closed) |

## The wrapper

`x tests track` changes nothing for whoever runs it: same output, same exit code (128 + n when
the command died of signal n). Everything after `track` is the command, so `--` is only needed
when the command starts with an option.

- **In a terminal** the command runs in a pseudo-terminal the size of mine, so Jest, pytest and
  Maestro keep their colours and progress display. **Elsewhere** (Claude's Bash tool, a pipe) it
  gets a plain pipe, so no colour codes end up in the caller's output.
- The command runs in its own process group (recorded as `pgid`). SIGINT, SIGTERM and SIGHUP sent
  to the wrapper are passed on to that group, and in the command they are put back to their
  default: a shell's background job inherits SIGINT ignored, and could not be stopped otherwise.
- `by` is `claude` when `CLAUDECODE=1` is set, which Claude Code does in its shells.

## The records

`$XDG_STATE_HOME/tests/runs/` (default `~/.local/state/tests/runs/`): one `<id>.json` per run, and
its output as `<id>.log`, colour codes included (`less -R`). One file per run rather than a shared
list: a run is written at its start and again at its end, and several can be in progress at once.
Each file is replaced atomically, so no lock is needed.

Pruned at the start of every run: runs older than 7 days go, and only the 50 newest stay. A run in
progress is never pruned.

## Reading the results

`parse.py` reads each tool's human output, not a report file: adding `--json` or a reporter to the
command would change it, and `npm test -- …` or bapix's `scripts/e2e` pass their own options. The
tool comes from the command (`jest`, `npx playwright test`, `python -m pytest`) or, for `npm test`
and scripts, from what it printed.

| Tool | What is read |
|------|--------------|
| Jest | `Tests: 2 failed, 40 passed, 42 total`, the `● Suite › test` headings (`<file>: Test suite failed to run` for a suite that did not load), and `PASS`/`FAIL` lines while it runs |
| pytest | the last `… passed … in 3.2s` line (an error counts as failed) and the `FAILED`/`ERROR` lines of the short summary |
| Playwright | the `N passed` / `N failed` lines and the `[project] › file › title` entries under `N failed` |
| Maestro, one flow | `> Flow <name>`, the steps marked `FAILED` and the first error after them |
| bapix `scripts/e2e` | its `N/M <flow> <scale> running\|PASS\|FAIL` lines; a failure at a larger text size is named `flow @2.0` |

These formats are not a stable API. The parsers are tested against real logs in
[`tests/fixtures/tests/`](../../../tests/fixtures/tests/), and when one finds nothing the run still
shows its start, end and exit code. Not read yet: `maestro test <folder>` (several flows in one
Maestro call), for want of a real log to test against.

## Not covered

- Runs that do not go through the wrapper. Claude's go through it via the
  [`track-tests`](https://github.com/LionelPinheiroDuarte/agents/tree/main/hooks/track-tests) hook,
  and mine via shell functions in my dotfiles' `.bashrc` (`npx`, `npm`, `uv`, `pytest`, `maestro`).
  Not covered: `python -m pytest` and `scripts/e2e` typed by hand, and commands run by a
  non-interactive script.
- `--watch` runs: they never end.
