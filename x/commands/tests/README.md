# tests

**What it does:** records every test run (Jest, pytest, Maestro, Playwright): when it started and
ended, its exit code, who started it (me or Claude), its full log, and what it found (passed and
failed counts, the names of the failed tests). `x tests` shows them live on a timeline, in a tmux
popup (`prefix+t` in my [dotfiles](https://github.com/LionelPinheiroDuarte/dotfiles)), next to the
GitHub Actions runs of my repos. See the [brief](../../../docs/features/tests-popup.md) for the
decisions behind it.

```
x tests                       the popup (needs the tui extra; a plain table when not in a terminal)
x tests track -- <command…>   run the command and record it
x tests list [-n 20]          the recorded runs as a table, newest first
```

## The popup

```
 x tests   11:40 · last 1 h   ⟳ 2   ✗ 1
     repo       kind        10:45     11:00     11:15     11:30    status      by
 ✓   hub        pytest        █                                    ✓ 6s
 ✗   bapix      jest                         █                     ✗ 48s       claude
 ⟳   bapix      maestro                         ▒▒▒▒▒▒▒▒▒▒▒▒▒      ⟳ 21m40     claude
 ───────────────────────────────────────────────────────────────────────────────────
 ✗ jest · bapix · feat/album     11:15:40 → 11:16:28  48s  exit 1
 npx jest src/album   started by Claude
 2 failed · 40 passed

 failed (2)
 ● AlbumScreen › renames an album
 ● AlbumScreen › deletes after confirm
```

One row per run, oldest at the top. Its bar spans its start to its end on a window that ends at
"now", one hour wide by default. A run in progress is drawn `▒` and grows every 2 s; when its log
says how far it has got (`6/17` flows, pytest's `44%`), that part is drawn `█`. A bar is always at
least one cell wide, and a run that ended before the window shows its start time (`◂ 10:02`).
Under the list is the selected run: times, command, results, failed tests, and the end of its log.

| Key | Action |
|-----|--------|
| `↑` `↓` | Select a run |
| `enter` | Its full log in `less -R`, in a new tmux window (or in place, outside tmux). For CI, `gh run view --log-failed` (`--log` when it passed) |
| `o` | The CI run on GitHub, in the browser |
| `x` | Stop it: SIGINT to its process group, and it asks first when Claude started the run, whose command then just fails. For CI, `gh run cancel` |
| `r` | Run it again, in its folder, in a new tmux window that stays open on the result. For a failed CI run, `gh run rerun --failed`, after a confirmation that gives the last run's length: it costs Actions minutes |
| `tab` | All, Local or CI runs |
| `+` / `-` | Zoom: 15 min, 1 h, 3 h, 24 h |
| `/` | Filter on repo, kind, status, branch, command or `claude`; `esc` clears it |
| `q` / `esc` | Close |

## CI

Watched: every repo of `$GITHUB` that has `.github/workflows` and a GitHub remote. In each, the
workflows whose name or file says `ci` or `test(s)` as a word: `CI`, `ci.yml`, `Unit tests`, but not
`Release Build`, `Site` or `Deploy`. Two checkouts of one repo (`bapix`, `bapix-main`) are watched
once. `~/.config/x/tests.json` adds or removes some: `"repo/Workflow name"` is one workflow, `"repo"`
is all of them.

```json
{"include": ["brain/Publish"], "exclude": ["hub"]}
```

The runs of the last 24 h are shown, at most 5 per repo, plus any still in progress. While the
popup is open, a background thread runs one `gh run list` per repo, in parallel, every 30 s (every
10 s while a CI run is in progress), and writes the result to `~/.cache/x/tests-ci.json`. The
display only reads that cache, so it never waits on the network. Two open popups share the cache
and do not fetch twice. A repo `gh` cannot reach is named in the top line, and the others are
still shown. Reading runs costs no Actions minutes; only `r` does. The selected CI run's jobs come
from `gh run view --json jobs`, once, then every 10 s while it runs: the failed jobs (and their
failed step) are its failures, and a job in progress shows its current step.

## How it runs

The display reads only files: the local records every 2 s, and the CI cache. It is a
[Textual](https://textual.textualize.io/) app, unlike the fzf popups of `x claude` and `x notes`:
it is meant to be watched for a while rather than to pick something, and a timeline needs more than
lines of text. Textual is the optional `tui` extra (`pip install 'toolbox[tui]'`): only `x tests`
imports it, so the rest of `x` starts as fast as before, and without it `x tests` says how to
install it.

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
