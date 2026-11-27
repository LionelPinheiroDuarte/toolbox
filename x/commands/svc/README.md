# svc

**What it does:** Shows the dev servers of my projects (BaPix's Storybook, its Eleventy site, Metro, Hub's API and dashboard…), which ones are running, and starts, stops or opens them in the browser without remembering each repo's command and port. Bound to `prefix+S` as a popup in my [dotfiles](https://github.com/LionelPinheiroDuarte/dotfiles). Design notes: [`docs/features/svc.md`](../../../docs/features/svc.md).

Everything runs on the laptop: each service runs in a `svc:<name>` window of the project's tmux session, the same session `x claude projects` uses, so its logs stay live there and `ctrl-c` works by hand.

**Usage:**
```
x svc                          the popup (fzf)
x svc ls [project]             one tab-separated line per service: project, name, port, state
x svc up <project> <name>      start it in its svc:<name> window, wait for its port
x svc down <project> <name>    stop it: C-c, then close the window
x svc open <project> <name>    its link in the browser (xdg-open)
```

`ls`, `up` and `down` are meant for scripts and Claude too: one line per result, errors on stderr, exit code ≠ 0 on failure.

## Declaring a repo's services

One committed file per repo, `.x-services.toml` at its root; `x` reads `$GITHUB/*/.x-services.toml`. Nothing is guessed from `package.json` or the like.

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

- The section name is the service name: 1 to 32 of `a-z`, `0-9` and `-`.
- `cmd` and `port` (1024–65535) are required. `dir` must stay inside the repo, `url` starts with `/`.
- A wrong field never drops a service silently: it is reported with the file, the service and the field (`x svc ls` exits 1, the popup shows the error on top). The file's other services still work.
- The same port in two services is a warning: it only matters when both run, and `up` refuses then.

## States

A service's state crosses two signals: its `svc:` window (and whether its process is still alive) and a TCP connect to `127.0.0.1:<port>`.

| Mark | State | Meaning | `up` | `down` |
|------|-------|---------|------|--------|
| `●` | up | our window, the port listens | nothing | stop |
| `◐` | starting | our window, the port does not listen yet | waits for the port | stop |
| `✗` | crashed | our window, its process exited: the window stays, with the error | reruns it in the same window | closes the window |
| `○` | port taken | the port listens, but not from our window | refuses | refuses |
| | down | no window, port closed | starts it | nothing |

`down` sends `C-c`, waits up to 5 s for the port to close, then closes the window (`SIGHUP` to its processes) and waits 5 s again. If the port is still open, it fails and names the process holding it. It never kills a process by its PID: nothing proves that PID is ours.

`up` on a project with no tmux session creates it, detached, with only the `svc:` window; opening the project later from `x claude projects` adds its `claude` and `shell` windows. Services are not restored after a reboot.

## The popup

The current project (from the pane's directory) comes first, then the projects with a service running, then the others.

| Key | Action |
|-----|--------|
| type | Fuzzy-filter the list |
| `enter` | Open the link if up, start it otherwise |
| `ctrl-u` | Start it, wait for the port |
| `ctrl-d` | Stop it |
| `ctrl-l` | Jump to its `svc:` window (logs, Metro's keys) |
| `ctrl-/` | Hide or show the preview |

The preview shows the command, the directory, the port, the state and for how long, and the last lines of the window.

```
◆ x svc
  bapix
    ●  storybook   :6006   up        2 min
    ◐  metro       :8081   starting
    ✗  site        :8080   crashed
  hub
    ○  api         :8000   port taken (uvicorn 41233)
       dashboard   :8090   down
```

## In `x claude projects`

- The preview of a project shows a `services` line with its `svc:` windows (`✗` after a crashed one), without a port check so the popup stays fast.
- `x claude projects kill` sends `C-c` to the project's services before closing its session.
