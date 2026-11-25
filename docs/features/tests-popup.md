# x tests: a popup for the test runs in progress

**Status:** all four slices done, not merged yet: toolbox `feat/tests-track` → `feat/tests-popup` → `feat/tests-ci`, agents `feat/track-tests`, dotfiles `feat/track-tests` → `feat/tests-popup`. Decided 2026-11-25 in a grill-me session.

## Goal

One tmux popup that shows every test run, live: local runs (Jest, pytest, Maestro, Playwright)
and GitHub Actions CI. For each run: when it started and ended, how long it took, whether it
passed, and which tests failed. That works whether I start the run or Claude does.

## Decisions

| # | Question | Decision |
|---|----------|----------|
| 1 | How local runs are captured | A wrapper, `x tests track -- <cmd>`, used from both sides: a Claude Code `PreToolUse` hook rewrites Claude's test commands to go through it, and shell functions in the dotfiles do the same for mine |
| 2 | What is kept per run | Start, end, exit code, who started it, the full log, and a parsed summary (passed/failed counts, names of the failed tests) |
| 3 | Where it lives | Its own popup, `x tests`. `x claude projects` does not change |
| 4 | Which CI | Every repo of `$GITHUB` with `.github/workflows`, keeping only the workflows whose name or file contains `ci` or `test`. An optional config file (`~/.config/x/tests.json`, JSON rather than TOML: `tomllib` needs Python 3.11) forces a repo or a workflow. Last 24 h, at most 5 runs per repo. Only repos that already have CI: none is added |
| 5 | Refresh | Local every 2 s (local files only), CI every 30 s (`gh` in the background writes a cache, the display only reads the cache). Nothing runs once the popup is closed |
| 6 | Look | A Textual app instead of fzf: a **timeline**, with one bar per run from its start to its end, and a detail pane under it |
| 7 | Timeline scale | A sliding window ending at "now", 1 h by default; `+`/`-` zoom through 15 min, 1 h, 3 h and 24 h. A bar is always at least one cell wide. Runs out of the window keep their row, with `◂ 13:02` |
| 8 | Actions | `enter` log · `o` open the CI run in the browser · `x` stop (`SIGINT` to the local process group, `gh run cancel`) · `r` rerun (the same command in a tmux window, `gh run rerun --failed`) · `/` filter · `tab` Local / CI / All. Rerunning CI (it costs Actions minutes) and stopping a run Claude started both ask for confirmation |
| 9 | Packaging | Textual as an optional extra, `toolbox[tui]`, imported only by `x tests`. Without it, `x tests` says how to install it and exits |
| 10 | Claude hook | `agents/hooks/track-tests`, `PreToolUse` on `Bash`. It inserts `x tests track -- ` in front of the test command, in command position only, and leaves the rest of the command byte for byte. It never wraps inside quotes, `$(…)`, backticks or a heredoc, and leaves alone `--watch` and commands already wrapped. Pipes and `;` are kept, not skipped: the first plan skipped them, but 92% of Claude's past test commands had a pipe (`… 2>&1 \| grep Tests:`), and the wrapper is transparent to them. It never fails and never prints |
| 10b | Permissions | The hook returns no permission decision, so Claude Code checks its rules against the wrapped command. Each allow rule on a test command gets its wrapped twin (`Bash(npx jest *)` → `Bash(x tests track -- npx jest *)`), never a broad `Bash(x tests track *)` |

### Mock-up

```
┌ x tests ───────────────────────────────── 14:05 ─ ⟳ 2  ✗ 1 ┐
│ filter: _                                                  │
│            13:30     13:45     14:00                       │
│ hub    CI  ████████░                          ✓ 2m40       │
│ hub    py  █                                  ✓ 6s         │
│ bapix  jest          ██                       ✗ 48s        │
│ bapix  mae                  ████████▒▒▒▒▒     ⟳ 6/14 3m12  │
│ vocab  CI                       ███▒▒▒▒       ⟳ 1m05       │
├────────────────────────────────────────────────────────────┤
│ ✗ jest · bapix · feat/album       13:51:04 → 13:51:52  48s │
│ ● AlbumScreen › renames an album                           │
│ ● AlbumScreen › deletes after confirm                      │
└────────────────────────────────────────────────────────────┘
```

`█` is done and `▒` is still growing, in green, red or orange. Key: `prefix+t`, a 90% × 80% popup
like `x claude edits` (tmux's default `prefix+t` is the clock, which my config does not use).

## Slices

Each slice has its own branch and can be used on its own.

| # | Slice | What it gives |
|---|-------|---------------|
| 1 | `x tests track` (the run record, its log, pruning) and the log parsers | `x tests list`, a plain table in the terminal |
| 2 | Shell functions (dotfiles) and the `track-tests` hook (agents) | My runs and Claude's are all recorded |
| 3 | The Textual app, local runs: timeline, zoom, detail, `enter`/`x`/`r`, `prefix+t` | The popup |
| 4 | CI: discovery and the `ci\|test` filter, the 30 s cache, `o`/`x`/`r` with confirmation | The whole popup |

Tests come first for slices 1 and 4: parsers against real logs saved as fixtures, and the CI filter
against recorded `gh` JSON. Slice 3 gets a few headless Textual `Pilot` tests on the timeline (bar
position and width for a given scale, the one-cell minimum); the rest is checked by eye.

## Slice 1 in detail

### The record

One JSON file per run in `~/.local/state/tests/runs/<id>.json`, with its log beside it as
`<id>.log`. The grill-me session said one `runs.jsonl`. It changed because a run is written twice
(at its start and at its end) and several runs can be in progress at once: one file each, replaced
atomically, needs no lock.

```json
{"id": "20261125-140212-4f3a", "repo": "bapix", "dir": "/home/…/bapix", "branch": "feat/album",
 "kind": "jest", "cmd": ["npm", "test", "--", "src/album"], "by": "claude",
 "started": 1764079332.1, "ended": 1764079380.4, "exit": 1, "pid": 41230,
 "summary": {"passed": 40, "failed": 2, "skipped": 0, "total": 42,
             "failures": ["AlbumScreen › renames an album", "AlbumScreen › deletes after confirm"]}}
```

- `by` is `claude` when `CLAUDECODE=1` is set (Claude Code sets it in its shells), `me` otherwise.
- `kind` comes from the command (`jest`, `pytest`, `maestro`, `playwright`). When the command does
  not say (`npm test`, bapix's `scripts/e2e`), it comes from the log, since each tool's output is
  recognisable.
- `summary` is written at the end. While the run is in progress, readers parse the log so far,
  which gives `6/14` for Maestro, for instance.
- A run whose `pid` no longer exists and has no `ended` is shown as **lost** (the wrapper was
  killed with `SIGKILL`, or the terminal was closed), never as running forever.
- Pruning, at the start of every run: drop runs older than 7 days, and keep 50 at most.

### The wrapper

`x tests track -- <cmd…>` runs the command, saves its output to the log, and exits with the
command's exit code (128 + n when it was killed by signal n), so wrapping changes nothing for
whoever called it.

- **In a terminal** (stdout is a tty), the command runs in a pseudo-terminal sized like mine, so
  Jest, pytest and Maestro keep their colours and progress display. The log keeps the ANSI codes
  (for `less -R`); the parsers strip them.
- **Elsewhere** (Claude's Bash tool, a pipe), the command gets a plain pipe. A pty there would put
  colour codes and redraws into Claude's output.
- The command runs in its own process group. `SIGINT`/`SIGTERM`/`SIGHUP` sent to the wrapper are
  passed on to that group, which is also what the popup's `x` will send.

### The parsers (`parse.py`)

Pure functions from the log text to a summary, tested against real logs in
`tests/fixtures/tests/`. When a parser finds nothing, the summary is just empty: the row still
shows its start, end and exit code.

| Tool | What is read |
|------|--------------|
| Jest | `Tests: 2 failed, 40 passed, 42 total` and the `● Suite › test` headings; `PASS`/`FAIL <file>` lines while it runs |
| pytest | the last `=== … passed … in 3.2s ===` line and the `FAILED path::test` lines of the short summary; `[ 45%]` while it runs |
| Maestro | `> Flow <name>`, the steps marked `FAILED` and the first error after them. Not yet: `maestro test <folder>` (several flows in one call), for want of a real log to test against |
| bapix `scripts/e2e` | its `N/M <flow> <scale> running\|PASS\|FAIL` lines, so the current flow and `N/M` |
| Playwright | the `N passed` / `N failed` lines and the `[project] › file › title` entries under the failures |

### `x tests list`

```
   repo   kind     summary                     start   duration  by
⟳  bapix  maestro  6/51 · 04b-album            14:02   3m12
✗  bapix  jest     2 failed · 40 passed        13:51   48s       claude
✓  hub    pytest   87 passed                   13:28   6s
```

## Out of scope for v1

- `--watch` runs (they never end).
- Tests started from a non-interactive script (a git hook, a Makefile), which does not load the
  shell functions. Wrapping explicitly with `x tests track --` still works.
- Duration compared with the usual one, and the Actions quota left: ideas to come back to after
  slice 4.
