"""The `.x-services.toml` of each repo: the dev services `x svc` knows.

Strict on purpose: a wrong field gives an error naming the file, the service
and the field, and drops that service only, never silently.
"""
import os
import re
import tomllib
from dataclasses import dataclass, field

FILE = ".x-services.toml"
NAME = re.compile(r"[a-z0-9-]{1,32}")
KEYS = {"cmd", "port", "env", "dir", "timeout", "url"}


@dataclass(frozen=True)
class Service:
    project: str
    name: str
    cmd: str
    port: int
    env: dict = field(default_factory=dict)
    dir: str = ""
    timeout: int = 60
    url: str = ""


class Invalid(Exception):
    def __init__(self, field, reason):
        super().__init__(reason)
        self.field = field


def _int(value):
    # a TOML bool is a Python bool, itself an int
    return isinstance(value, int) and not isinstance(value, bool)


def _service(repo, project, name, table):
    if not NAME.fullmatch(name):
        raise Invalid(None, "a service name is 1 to 32 of a-z, 0-9 and -")
    if not isinstance(table, dict):
        raise Invalid(None, "expected a table")
    for key in table:
        if key not in KEYS:
            raise Invalid(key, f"unknown key (known: {', '.join(sorted(KEYS))})")
    for key in ("cmd", "port"):
        if key not in table:
            raise Invalid(key, "required")
    if not isinstance(table["cmd"], str) or not table["cmd"].strip():
        raise Invalid("cmd", "expected a non-empty string")
    port = table["port"]
    if not _int(port) or not 1024 <= port <= 65535:
        raise Invalid("port", "expected an integer from 1024 to 65535")
    env = table.get("env", {})
    if not isinstance(env, dict) or not all(isinstance(v, str) for v in env.values()):
        raise Invalid("env", "expected a table of strings")
    timeout = table.get("timeout", 60)
    if not _int(timeout) or timeout <= 0:
        raise Invalid("timeout", "expected a positive integer (seconds)")
    url = table.get("url", "")
    if not isinstance(url, str) or (url and not url.startswith("/")):
        raise Invalid("url", "expected a path starting with /")
    d = table.get("dir", ".")
    if not isinstance(d, str) or os.path.isabs(d):
        raise Invalid("dir", "expected a path relative to the repo")
    real = os.path.realpath(os.path.join(repo, d))
    if os.path.commonpath([repo, real]) != repo:
        raise Invalid("dir", "goes out of the repo")
    if not os.path.isdir(real):
        raise Invalid("dir", "not a directory")
    return Service(project, name, table["cmd"], port, dict(env), real, timeout, url)


def load(repo_dir):
    """(services, errors) of <repo_dir>'s file; ([], []) when it has none."""
    repo = os.path.realpath(repo_dir)
    path = os.path.join(repo_dir, FILE)
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        return [], []
    except (OSError, tomllib.TOMLDecodeError) as e:
        return [], [f"{path}: {e}"]
    project = os.path.basename(repo)
    services, errors = [], []
    for name, table in data.items():
        try:
            services.append(_service(repo, project, name, table))
        except Invalid as e:
            where = f"{name}.{e.field}" if e.field else name
            errors.append(f"{path}: {where}: {e}")
    return services, errors


def load_all(github_dir):
    """(services, errors, warnings) of every repo under <github_dir>. A port
    declared twice is a warning: it only matters if both run, and `up`
    refuses then."""
    services, errors = [], []
    try:
        repos = sorted(os.listdir(github_dir))
    except OSError:
        repos = []
    for repo in repos:
        d = os.path.join(github_dir, repo)
        if os.path.isdir(d):
            s, e = load(d)
            services += s
            errors += e
    by_port = {}
    for s in services:
        by_port.setdefault(s.port, []).append(f"{s.project}/{s.name}")
    warnings = [f"port {port} is declared by {', '.join(names)}"
                for port, names in sorted(by_port.items()) if len(names) > 1]
    return services, errors, warnings
