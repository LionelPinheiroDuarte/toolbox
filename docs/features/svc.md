# x svc: a project's dev services, up or down from a tmux popup

**Status:** brief, nothing built yet. Decided 2026-11-27 in a grill-me session.

## Goal

From any tmux pane, see which dev servers of my projects are running (BaPix's Storybook, its
Eleventy site, Metro, Hub's API and dashboard…), open the one I want in the browser, and start
or stop it, without remembering each repo's command and port.

Local only: everything runs on the laptop. Hub stays out of it (its API is meant for o2switch
and its dashboard is static, built ahead of time); Hub is a client of `x svc` like any other
repo, through its own `.x-services.toml`.

## Decisions

| # | Question | Decision |
|---|----------|----------|
| 1 | Where it lives | Local only, in toolbox. Not Hub: a route that starts processes would be remote command execution, and the Hub dashboard (feature 09) is built ahead of time, so it cannot show a live state |
| 2 | Where services are declared | One committed file per repo, `.x-services.toml` at its root. `x` reads `$GITHUB/*/.x-services.toml`. No auto-detection: BaPix's Storybook is deliberately not an npm script (Expo fingerprint), detection would guess wrong |
| 3 | Where processes run | One tmux window per service, `svc:<name>`, in the project's session (the one `x claude projects` uses, same `session_name(d)`). Logs are live in the window; `ctrl-c` there works by hand |
| 4 | When a service is « up » | Two signals crossed: the `svc:` window (and whether its process is alive), and a TCP connect to `127.0.0.1:<port>`. See the state table below. A port held by a process `x` did not start: `up` and `down` refuse, and nothing is ever killed |
| 5 | Interface | An fzf popup like `x claude projects`, on top of CLI subcommands (`x svc ls`, `x svc up`, `x svc down`) that Claude and scripts can call too. No local web page: a localhost server that runs commands on a request is reachable from any site open in the browser (CSRF, DNS rebinding) |
| 6 | Link with Hub's dashboard | None in code. Hub declares `api` and `dashboard` in its own `.x-services.toml` |
| 7 | File format | See *The file* below. `cmd` and `port` required; never a secret (the command reads its own `.env`); always `127.0.0.1`; strict validation; no dependencies between services in v1. The same port in two repos is a **warning**, not an error: it only matters if both run, and `up` refuses then (decision 4) |
| 8 | Lifecycle with `x claude projects` | Services are not restored after a reboot (`restore` reopens `claude` and `shell` only). `up` on a project with no session creates it, same name and same `@claude_project` mark, with only the `svc:` window. `down` on the last window of a session closes the session. `x claude projects kill` stops the project's services. Its preview gets a « services » line, read from the `svc:` windows (no port check: the popup stays fast), and it ignores `svc:` windows everywhere else (activity, the window in front for `✓`) |
| 9 | Key and order | `prefix+S` (tmux's `s` stays the default `choose-tree`), with a `-N` note for `x keys`. The popup gets `#{pane_current_path}`: the current project comes first, expanded; then projects with a service up; then the rest alphabetically |
| 10 | TOML on Python ≥ 3.8 | `requires-python` goes to `>=3.11` (`tomllib`), in its own `chore` commit, with `install.sh`'s `MIN_PYTHON_MINOR`. `~/.config/x/tests.json` stays JSON: migrating it is out of scope |
| 11 | Tests | A pure `state()` function and the file loader, tested per row and per rule; plus integration tests against a real, isolated tmux server (`tmux -L x-svc-test-<uuid>`) and real free ports. They fail, not skip, when tmux is missing |
| 12 | How `down` stops | `send-keys C-c`, wait up to 5 s for the port to close; then `kill-window` (SIGHUP to the pane's group), wait 5 s; if the port is still open, a loud failure naming the port and the listening PID, exit ≠ 0. Never a `kill -9` by PID: nothing proves that PID is ours. A dead process (`crashed`): `down` just closes the window |
| 13 | Delivery | See *Slices* |

## The state table

| `svc:` window | Port open | State | `up` | `down` |
|---|---|---|---|---|
| yes, process alive | yes | `●` up, link `http://localhost:<port><url>` | nothing | stop (decision 12) |
| yes, process alive | no | `◐` starting | nothing | stop |
| yes, process dead | no | `✗` crashed, the window stays to read the error | rerun in the window | close the window |
| no | yes | `○` port taken (PID and command from `ss -ltnp`) | refuse | refuse |
| no | no | down | create the window | nothing |

A dead process with its port still open (a child kept it) shows as `○` port taken.

`crashed` needs `remain-on-exit on` on the `svc:` windows; without it the window would vanish
with the error.

`up` waits for the port (spinner, `timeout` seconds, 60 by default), then the list reloads; past
the timeout the service shows as `◐` starting and `x svc up` exits ≠ 0 with one line.

## The file

```toml
# .x-services.toml: dev services for `x svc` (toolbox). Never a secret here.

[api]
cmd     = "uv run uvicorn --factory hub.main:create_app --reload --no-proxy-headers --env-file .env"
port    = 8000
env     = { HUB_CONFIG = "hub.toml" }   # optional, never a secret
dir     = "."                           # optional, relative to the repo
timeout = 60                            # optional, seconds to wait for the port on `up`
url     = "/docs"                       # optional, path added to the link

[dashboard]
cmd  = "npm --prefix dashboard run serve"
port = 8090
```

- Section name: the service name, `^[a-z0-9-]{1,32}$`.
- `cmd` (string) and `port` (1024–65535) required; `env` a table of strings; `dir` inside the
  repo; `timeout` a positive integer; `url` starts with `/`.
- An unknown key, a wrong type, a port out of range or a `dir` outside the repo: the popup shows
  one error row naming the file and the field, never drops the service silently; `x svc ls` exits ≠ 0.
- The same port in two repos: a warning row, both services still listed.

## Commands

```
x svc                      the popup (fzf)
x svc ls [project]         one line per service: project, name, port, state
x svc up <project> <name>  start it, wait for the port
x svc down <project> <name>
x svc open <project> <name>   the link in the browser (xdg-open)
```

In the popup:

| Key | Action |
|-----|--------|
| type | Fuzzy-filter the list |
| `enter` | Open the link if up; `up` if down |
| `ctrl-u` | Up, waits for the port, reloads |
| `ctrl-d` | Down, reloads |
| `ctrl-l` | Jump to the `svc:` window (logs, Metro's keys) |
| `ctrl-/` | Hide or show the preview |

The preview: command, directory, port, state and for how long, the last lines of the pane.

### Mock-up

```
┌ x svc ─────────────────────────────────────────────┐
│ bapix                                              │
│   ●  storybook   :6006   up        2 min           │
│   ◐  metro       :8081   starting                  │
│   ✗  site        :8080   crashed                   │
│ hub                                                │
│   ○  api         :8000   port taken (uvicorn 41233)│
│      dashboard   :8090   down                      │
└────────────────────────────────────────────────────┘
```

## Slices

| # | Repo / branch | What it gives |
|---|---------------|---------------|
| 1 | toolbox `docs/svc-brief` | This brief |
| 2 | toolbox `chore/python-3.11` | `requires-python = ">=3.11"`, `install.sh`'s minimum; check the `x setup` playbook pins nothing older |
| 3 | toolbox `feat/svc` | TDD: RED (`state()`, the loader, tmux integration), GREEN `x svc ls/up/down/open`, the popup, the « services » line in `x claude projects`' preview, the command's README |
| 4 | dotfiles `feat/svc-popup` | `prefix+S` |
| 5 | bapix `chore/x-services` | `storybook` (`scripts/storybook`, 6006), `site` (`npm start` in `site/`, 8080), `metro` (`npm run dev`, 8081) |
| 6 | hub `chore/x-services` | `api` (8000), `dashboard` (8090), an `x svc` row in CLAUDE.md's *Commands*; merged with Hub's pending batch |

### Slice 3 in sub-slices

Slice 3 is built one sub-slice at a time (RED, GREEN, REFACTOR each), on the same `feat/svc` branch:

| # | What | Tests |
|---|------|-------|
| 3a | The loader, `state()`, `x svc ls` (read-only) | loader and `state()` as tables of cases; `x svc ls` through the CLI against a real, isolated tmux server and real ports |
| 3b | `x svc up`, `down`, `open` (decisions 8 and 12, the state table's actions) | through the CLI, same isolated tmux server |
| 3c | The fzf popup, the « services » line and `kill` in `x claude projects`, the README | entries and preview as functions; the fzf keys by hand |

## Contract (slice 3)

Fixed before the first RED, so the tests and the code meet on the same names.

- Package `x/commands/svc/`; the CLI group `svc` in `x/main.py` (imports the package when it runs, like the other commands).
- `x.commands.svc.config.load(repo_dir) -> (services, errors)`: reads `<repo_dir>/.x-services.toml`; no file → `([], [])`. `services` is a list of `Service` in file order, `errors` a list of strings.
- `Service` (a frozen dataclass): `project` (the repo directory's basename), `name`, `cmd`, `port` (int), `env` (dict of str, `{}` by default), `dir` (absolute, real path; the repo by default), `timeout` (int, 60 by default), `url` (str, `""` by default).
- An error string: `<path of the file>: <service>.<field>: <reason>`, or `<path of the file>: <reason>` when the file itself is wrong (TOML syntax). One invalid field drops that service only; the file's other services are still returned.
- `x.commands.svc.config.load_all(github_dir) -> (services, errors, warnings)`: every `<github_dir>/*/.x-services.toml`, projects in alphabetical order. A port declared by more than one service gives one warning naming the port and each `project/name`.
- `x.commands.svc.state.state(window, port_open) -> str`: `window` is `None` (no `svc:` window), `"alive"` or `"dead"` (its pane's process); returns `"up"`, `"starting"`, `"crashed"`, `"port-taken"` or `"down"` (the state table).
- tmux: the session of a project is `x.commands.claude.projects.session_name(repo_dir)`; a service's window is named `svc:<name>`. The code calls plain `tmux`, so tests isolate it with their own `TMUX_TMPDIR` (and `TMUX` unset), not with a flag in the code.
- The port check is a TCP connect to `127.0.0.1:<port>`, 0.5 s at most.
- `x svc ls [project]`: stdout, one line per service, fields separated by one tab: `<project>\t<name>\t<port>\t<state>`, with `<state>` one of the five words above; for `port-taken`, a fifth field `<command> <pid>` from `ss -ltnp` when it names the process, empty otherwise. Errors and warnings go to stderr, one per line, warnings prefixed `warning: `. Exit 0, or 1 when there is an error or the named project has no `.x-services.toml`.

### 3b: `up`, `down`, `open`

- `x svc up|down|open <project> <name>`. An unknown project, a project with no file, an unknown service, or a service the file declares but with an error: one line on stderr, exit 1, nothing started or stopped.
- `up` starts the service in a `svc:<name>` window of session `session_name(<repo>)`, with `-c <dir>`, the service's `env` set in the window (`new-window -e`), `remain-on-exit on` on that window, and `cmd` run by the shell. No session: one is created, detached, with the `@claude_project` option set to the repo directory and the `svc:` window as its only window. No tmux server: the session creation starts one.
- `up` then waits for the port, at most `timeout` seconds; on success one line on stdout, `<project>/<name> up http://localhost:<port><url>`, exit 0. Past the timeout: one line on stderr naming the service and saying it is still starting, exit 1, the window left running.
- `down`: `C-c` to the pane, up to 5 s for the port to close; then `kill-window`, up to 5 s again. Port closed: one line on stdout, `<project>/<name> down`, exit 0. Still open: one line on stderr naming the port and the listener's PID (from `ss`), exit 1. Never a signal sent to a PID.
- `open` runs `xdg-open http://localhost:<port><url>` when the service is `up`; otherwise one line on stderr with its state, exit 1, nothing opened.

### 3c: the popup, `x claude projects`, the README

- `x svc` with no subcommand opens the popup. fzf calls back hidden subcommands: `x svc entries [--current <path>]`, `x svc preview <project> <name>`, `x svc act <enter|up|down> <project> <name>`, `x svc go <project> <name>`.
- `entries`: the fzf input lines, following `x/utils/popup.py`'s convention, `<header>\t<row>\t<project>\t<name>\t<state>`. A project's header line is `<project>\t\t\t\t`. An error or warning line is `\t<text>\t\t\t`, so it can't be selected. Colours are ANSI, and tests compare text with the colours removed (`popup.plain`).
- A service row shows, in this order: the mark (`●` up, `◐` starting, `✗` crashed, `○` port-taken, a blank for down), the name, `:<port>`, and the state word (`up`, `starting`, `crashed`, `port taken (<command> <pid>)`, or `down`). For `up`, `starting` and `crashed`, it also shows the age since `x svc up` started the window (`popup.ago`).
- `act enter`: `open` when the service is up, otherwise `up`. `act up` and `act down` run `up` and `down`. When the action fails, its message stays on screen until a key is pressed. `go` switches the client to the `svc:<name>` window, creating nothing.
- `preview`: the command, the directory (`~` for `$HOME`), the port, the state and its age, the link when up, and the last lines of the pane when there is a window.
- `x claude projects`: its preview gets a `services` line naming each `svc:` window of the session, with `✗` after a dead one, and its window list no longer shows the `svc:` windows. `kill <name>` first sends `C-c` to every `svc:` window of the session and waits up to 5 s for their ports, then kills the session. Opening a project whose session has no `claude` window (one made by `x svc up`) adds the `claude` and `shell` windows.

## Acceptance checklist

### 3a: loader, `state()`, `x svc ls`

| # | Behaviour |
|---|-----------|
| 3a.1 | A file with every key gives a `Service` with those values; `env`, `dir`, `timeout`, `url` left out give `{}`, the repo, 60, `""` |
| 3a.2 | A repo without `.x-services.toml` gives no service and no error |
| 3a.3 | Each of these gives one error naming the file, the service and the field, and drops only that service: missing `cmd`; missing `port`; `cmd` not a string; `port` not an integer (a bool and a string count as not an integer); `port` 1023 or 65536 (1024 and 65535 pass); an unknown key; `env` not a table, or a value in it not a string; `timeout` 0, negative or not an integer; `url` not starting with `/`; `dir` absolute, or going out of the repo with `..`, or a symlink pointing out of it; a section name not matching `^[a-z0-9-]{1,32}$` |
| 3a.4 | A TOML syntax error gives one error naming the file, and no service from it |
| 3a.5 | `load_all` reads every repo's file, projects in alphabetical order, services in file order; the same port in two repos (or twice in one) gives one warning naming the port and both services, and both are still returned |
| 3a.6 | `state()` follows the state table: no window + port closed → `down`; no window + port open → `port-taken`; alive + open → `up`; alive + closed → `starting`; dead + closed → `crashed`; dead + open → `port-taken` |
| 3a.7 | `x svc ls` with no tmux server running and no port open lists every service as `down`, exit 0 |
| 3a.8 | `x svc ls` with a `svc:<name>` window in the project's session whose process is alive and listening → `up`; alive and not listening → `starting`; dead (`remain-on-exit on`) → `crashed` |
| 3a.9 | `x svc ls` with the port held by a process outside tmux → `port-taken`, and the fifth field holds that process's PID |
| 3a.10 | A `svc:<name>` window in another project's session does not count for this project's service of the same name |
| 3a.11 | `x svc ls <project>` lists only that project; a project with no file → a message on stderr, exit 1 |
| 3a.12 | `x svc ls` with an invalid file: the valid services are listed, each error on stderr, exit 1; with only a duplicate port: the warning on stderr, exit 0 |

### 3b: `up`, `down`, `open`

| # | Behaviour |
|---|-----------|
| 3b.1 | `up` on a `down` service whose project has a session: a `svc:<name>` window appears in that session, the command runs in `dir` with `env` set, `up` exits 0 once the port listens and prints the `up` line with the link (`url` appended); `ls` then shows `up` |
| 3b.2 | `up` with no tmux server, or no session for the project: a detached session named after the project, `@claude_project` set to the repo directory, whose only window is `svc:<name>`; the service comes up |
| 3b.3 | `up` on a service that is already `up`: no second window, exit 0, the `up` line |
| 3b.4 | `up` on a `crashed` service: the command reruns in the same window (still one `svc:<name>` window), and the service comes up |
| 3b.5 | `up` on a service whose port is held outside our window (`port-taken`): refused, stderr names the port and the listener's PID, exit 1, no window created, the listener still alive |
| 3b.6 | `up` on a service that never listens, with `timeout = 1`: exit 1 after about a second with one stderr line; the window still runs; `ls` shows `starting` |
| 3b.7 | `down` on an `up` service that stops on `C-c`: exit 0, the `down` line, the window gone, the port closed; when it was the session's last window, the session is gone too |
| 3b.8 | `down` on a service that ignores `SIGINT` but not `SIGHUP`: the window is killed, the port closed, exit 0 |
| 3b.9 | `down` on a service that ignores both: exit 1, stderr names the port and the listener's PID; the test cleans up the process itself |
| 3b.10 | `down` on a `crashed` service: the window is closed, exit 0. On a `down` service: nothing, exit 0 |
| 3b.11 | `down` on a `port-taken` service: refused, exit 1, the listener still alive |
| 3b.12 | `open` on an `up` service runs `xdg-open` once with `http://localhost:<port><url>`; on a `down` service: exit 1, `xdg-open` not run |
| 3b.13 | `up`, `down`, `open` on an unknown project, an unknown service, or a service with an error in the file: exit 1, one line on stderr, no window created |

### 3c: the popup, `x claude projects`, the README

| # | Behaviour |
|---|-----------|
| 3c.1 | `x svc entries`: one header line per project with a file, then one line per service in file order; each row shows the mark, the name, `:<port>` and the state word of its state (`ls`'s five states), and its key fields hold the project, the name and the state word as `ls` prints it |
| 3c.2 | A service started with `x svc up` shows an age (`< 1 min` right after); a `down` service shows none |
| 3c.3 | A `port-taken` row shows the listener's command and PID |
| 3c.4 | Order: with `--current` a path inside a repo (the repo or a subdirectory), that project comes first; then the projects with a service that is not `down`; then the others, alphabetically |
| 3c.5 | Errors and warnings from the files: one line each, above the projects, with an empty key; no file in any repo: one line naming `.x-services.toml`, with an empty key |
| 3c.6 | `x svc preview <project> <name>`: the command, the directory, the port and the state; for an `up` service the link; with a window, the last line the service printed |
| 3c.7 | `x svc act enter` on a `down` service starts it (as `up`); on an `up` service runs `xdg-open` with its link; `act down` stops it |
| 3c.8 | `x claude projects preview` of a session with `svc:` windows: a `services` line naming each one, `✗` after a dead one; none of them in its window list; no `services` line without `svc:` windows |
| 3c.9 | `x claude projects kill <name>`: a service that ignores `SIGHUP` but stops on `C-c` is stopped (port closed), and the session is gone |
| 3c.10 | `x claude projects open <dir>` on a session made by `x svc up` (only `svc:` windows): the session gets its `claude` and `shell` windows, the `svc:` window keeps running |
| 3c.11 | [manual] ✓ 2026-11-27 (user, on Hub's `api` and `dashboard`): In the popup: `enter`, `ctrl-u` (waits for the port, a spinner), `ctrl-d`, `ctrl-l`, `ctrl-/`; a failed `up` leaves its message until a key; the list reloads after each action |
| 3c.12 | [manual] `x claude projects`: a project's age is not bumped by a `svc:` window's output (Metro logging) |

## Out of scope for v1

- Dependencies between services (`requires`): the dashboard already fails loudly without the API.
- Restoring services after a reboot.
- Services without a port (`scripts/e2e`, watchers).
- An HTTP health check per service: the TCP connect is enough to say the server listens.
- A live auto-refresh of the popup (Textual): `ctrl-u` waits for the port instead.
- Migrating `~/.config/x/tests.json` to TOML.
