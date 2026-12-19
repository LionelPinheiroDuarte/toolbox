# toolbox

A personal CLI toolkit built in Python. All commands live under a single entry point `x`, designed to be extended with new subcommands over time.

---

## Commands

| Command | Description |
|---------|-------------|
| [`x wtf`](x/commands/wtf/README.md) | Analyze the last failed shell command via AI |
| [`x notes`](x/commands/notes/README.md) | Show, edit or browse (fzf) journal notes and the task file |
| [`x repos`](x/commands/repos/README.md) | Clone, pull or push my GitHub repos — one or all |
| [`x claude`](x/commands/claude/README.md) | tmux popups around Claude Code: one session per project (`projects`), the files it edited and its diff (`edits`) |
| [`x tests`](x/commands/tests/README.md) | Test runs (Jest, pytest, Maestro, Playwright), mine and Claude's, on a live timeline in a tmux popup: start, end, results, failed tests |
| [`x svc`](x/commands/svc/README.md) | A project's dev servers (Storybook, Metro, an API…), declared in its `.x-services.toml`: see which run, start, stop or open them, from a tmux popup or the CLI |
| `x hub build` | Hub's owner dashboard: starts Hub's local API with `x svc up hub api` when it is down, then runs `npm --prefix dashboard run build` in the repo and returns its exit code |
| [`x keys`](x/commands/keys/README.md) | List my tmux shortcuts, read from the `bind -N` notes in `~/.tmux.conf` |
| [`x sync`](x/commands/sync/README.md) | Sync Claude memory, skills, journal notes, CV project and the `pass` store to Nextcloud |
| `x setup` | Clone dotfiles and run the full Ansible playbook (`--short` for user-level only) |

---

## Requirements

- Python 3.11+
- pip
- `batcat` (for `x notes`), `fzf` >= 0.66 (for `x notes --browse`, `x claude`, `x svc`) and `gio` (for `x notes --browse`)
- `gh` CLI (for `x repos clone`)
- `tmux` >= 3.1 (for `x keys`, `x claude`, `x svc`, and the `x tests` popup's log and rerun windows)
- `ss` (iproute2, for `x svc`: who holds a port)
- Textual, the `tui` extra (for the `x tests` popup): `pipx install 'toolbox[tui] @ git+…'`
- `OPENROUTER_API_KEY` env variable (for `x wtf`)
- Nextcloud account + app password (for `x sync`)
- `ansible-core` + `git` (for `x setup`)

---

## Installation

```bash
curl -sSL https://raw.githubusercontent.com/LionelPinheiroDuarte/toolbox/main/install.sh | bash
```

The script checks for Python 3.11+, installs pipx if needed, and prints a setup summary with required env variables.

### Per-command setup

Some commands require additional setup — see each command's README linked above.

### Development install

```bash
git clone https://github.com/LionelPinheiroDuarte/toolbox.git
cd toolbox
pip install -e . --break-system-packages
```

---

## Project structure

```
toolbox/
├── x/
│   ├── __init__.py
│   ├── main.py
│   ├── commands/
│   │   ├── __init__.py
│   │   ├── claude/
│   │   │   ├── __init__.py
│   │   │   ├── projects.py    # one tmux session per project
│   │   │   ├── edits.py       # files Claude edited, its diff
│   │   │   ├── edits.vim      # ,d and ,D in Vim
│   │   │   └── README.md
│   │   ├── keys/
│   │   │   ├── __init__.py
│   │   │   └── README.md
│   │   ├── notes/
│   │   │   ├── __init__.py
│   │   │   ├── browse.py      # --browse: the fzf popup
│   │   │   ├── store.py       # the journal on disk
│   │   │   └── README.md
│   │   ├── repos/
│   │   │   ├── __init__.py
│   │   │   └── README.md
│   │   ├── tests/
│   │   │   ├── __init__.py
│   │   │   ├── track.py       # the wrapper: runs and records a command
│   │   │   ├── runs.py        # the run records on disk
│   │   │   ├── parse.py       # what each tool printed, read back
│   │   │   ├── table.py       # x tests list
│   │   │   ├── timeline.py    # the timeline's geometry
│   │   │   ├── ci.py          # GitHub Actions runs, via gh, cached
│   │   │   ├── app.py         # the popup (Textual)
│   │   │   └── README.md
│   │   ├── svc/
│   │   │   ├── __init__.py    # windows, ports, x svc ls
│   │   │   ├── config.py      # .x-services.toml, validated
│   │   │   ├── state.py       # the state table
│   │   │   ├── control.py     # x svc up / down / open
│   │   │   ├── popup.py       # the popup (fzf)
│   │   │   └── README.md
│   │   ├── hub/
│   │   │   └── __init__.py    # x hub build
│   │   ├── sync/
│   │   │   ├── __init__.py
│   │   │   └── README.md
│   │   ├── setup/
│   │   │   └── __init__.py
│   │   └── wtf/
│   │       ├── __init__.py
│   │       └── README.md
│   └── utils/
│       ├── __init__.py
│       ├── ai.py
│       ├── colors.py
│       └── popup.py           # shared by the fzf popups
├── assets/
│   ├── notes.gif
│   └── sync.gif
├── docs/features/             # feature briefs
├── tests/                     # pytest (fixtures/: real tool logs)
├── pyproject.toml
└── README.md
```

---

## Roadmap

- [x] `x wtf` — capture and explain last failed command via AI (OpenRouter)
- [x] `x notes` — browse journal notes with syntax highlighting
- [x] `x notes --browse` — fzf popup to open, create and trash notes
- [x] `x keys` — tmux shortcuts, from the config's own notes
- [x] `x repos` — clone, pull and push GitHub repos
- [x] `x sync` — sync Claude memory, skills, journal notes and CV project to Nextcloud
- [x] `x setup` — provision a new machine from dotfiles + Ansible
- [x] Gruvbox Dark color formatting
- [x] `x tests` — popup of the test runs, local and CI, on a live timeline ([brief](docs/features/tests-popup.md))
- [ ] `x history` — browse past errors
- [x] `install.sh` — one-line installation script

---

## License

MIT
