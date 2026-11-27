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

## Out of scope for v1

- Dependencies between services (`requires`): the dashboard already fails loudly without the API.
- Restoring services after a reboot.
- Services without a port (`scripts/e2e`, watchers).
- An HTTP health check per service: the TCP connect is enough to say the server listens.
- A live auto-refresh of the popup (Textual): `ctrl-u` waits for the port instead.
- Migrating `~/.config/x/tests.json` to TOML.
