"""`x hub build`: the Hub dashboard's build in one command.

The dashboard reads Hub's API (HUB_URL, default :8000), so its `api`
service (hub's .x-services.toml) is started first when it is down, through
`x svc up`, never restarted when it is up. Then `npm --prefix dashboard run
build` runs in the repo, its output on the terminal, its exit code returned.
"""
import os
import subprocess
import sys

from x.commands.svc import control
from x.utils.popup import github_dir

PROJECT = "hub"
API = "api"
BUILD = ["npm", "--prefix", "dashboard", "run", "build"]


def build():
    repo = os.path.join(github_dir(), PROJECT)
    if not os.path.isdir(repo):
        print(f"{PROJECT}: repo not found in {github_dir()}", file=sys.stderr)
        return 1
    code = control.up(PROJECT, API)
    if code:
        return code
    sys.stdout.flush()  # the API line before npm's output, also on a pipe
    return subprocess.run(BUILD, cwd=repo).returncode
