"""`x tests`, CI side: the GitHub Actions runs of my repos, as records the
popup shows next to the local ones.

Watched: every repo of $GITHUB with .github/workflows and a GitHub remote,
and in it the workflows whose name or file says "ci" or "test(s)" (so CI,
not Release Build, Site or Deploy). ~/.config/x/tests.json can add or
remove some:

    {"include": ["brain/Publish", "infra-lab"], "exclude": ["hub"]}

"repo/Workflow name" is one workflow, "repo" all of the repo's.

Runs come from `gh run list`, one call per repo, in parallel. The popup
does that in the background and writes the result to a cache
(~/.cache/x/tests-ci.json); the display only ever reads the cache, so it
never waits on the network. Reading runs costs no Actions minutes.
"""
import datetime
import glob
import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor

from x.utils.popup import HOME, github_dir

CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.join(HOME, ".cache"),
                     "x", "tests-ci.json")
CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(HOME, ".config"),
                      "x", "tests.json")
MAX_AGE = 86400
PER_REPO = 5
GH_FIELDS = ("conclusion,createdAt,databaseId,displayTitle,event,headBranch,startedAt,status,"
             "updatedAt,url,workflowName")
RUNNING = {"queued", "in_progress", "waiting", "requested", "pending"}
CONCLUSION = {"success": "passed", "cancelled": "stopped", "skipped": "stopped",
              "neutral": "passed", "stale": "stopped"}  # anything else is a failure
_TEST_WORD = re.compile(r"(?<![a-z])(ci|tests?)(?![a-z])")


class GhError(Exception):
    pass


# --- which repos and workflows -----------------------------------------------

def is_test_workflow(name, file):
    stem = os.path.splitext(os.path.basename(file))[0]
    return bool(_TEST_WORD.search(name.lower()) or _TEST_WORD.search(stem.lower()))


def workflows(repo_dir):
    """{workflow name: file name} of the repo's .github/workflows."""
    out = {}
    pattern = os.path.join(repo_dir, ".github", "workflows", "*.y*ml")
    for path in sorted(glob.glob(pattern)):
        name = os.path.splitext(os.path.basename(path))[0]  # GitHub's default
        try:
            with open(path) as f:
                for line in f:
                    m = re.match(r"^name:\s*(.+?)\s*$", line)
                    if m:
                        name = m.group(1).strip("'\"")
                        break
        except OSError:
            continue
        out[name] = os.path.basename(path)
    return out


def nwo_of(url):
    """owner/repo of a GitHub remote URL, None for any other host."""
    m = re.match(r"^(?:https://|ssh://git@|git@)github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?/?$",
                 url or "")
    return f"{m.group(1)}/{m.group(2)}" if m else None


def _remote(d):
    try:
        p = subprocess.run(["git", "-C", d, "remote", "get-url", "origin"],
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def load_config():
    try:
        with open(CONFIG) as f:
            config = json.load(f)
        return config if isinstance(config, dict) else {}
    except (OSError, ValueError):
        return {}


def discover(root=None, config=None):
    """[{repo, dir, nwo, workflows: [names]}] for the repos under <root>."""
    root = root or github_dir()
    config = load_config() if config is None else config
    include, exclude = config.get("include") or [], set(config.get("exclude") or [])
    found = []
    for d in sorted(glob.glob(os.path.join(root, "*", ".github", "workflows"))):
        repo_dir = os.path.dirname(os.path.dirname(d))
        repo = os.path.basename(repo_dir)
        if repo in exclude:
            continue
        nwo = nwo_of(_remote(repo_dir))
        if not nwo:
            continue
        wfs = workflows(repo_dir)
        keep = [n for n, f in wfs.items() if is_test_workflow(n, f)
                or repo in include or f"{repo}/{n}" in include]
        if keep:
            found.append({"repo": repo, "dir": repo_dir, "nwo": nwo, "workflows": keep})
    # two checkouts of one GitHub repo (bapix, bapix-main): watched once, from
    # the folder named like the repo when there is one
    by_nwo = {}
    for r in found:
        best = by_nwo.get(r["nwo"])
        if best is None or (r["repo"] == r["nwo"].split("/")[1] != best["repo"]):
            by_nwo[r["nwo"]] = r
    return [r for r in found if by_nwo[r["nwo"]] is r]


# --- runs ------------------------------------------------------------------

def iso_time(text):
    """Epoch seconds of gh's "2026-11-19T15:16:33Z"; None when empty."""
    if not text or text.startswith("0001-"):
        return None
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def record(repo, nwo, run):
    """One gh run as a record like the local ones (source "ci")."""
    running = run.get("status") in RUNNING
    status = "running" if running else CONCLUSION.get(run.get("conclusion"), "failed")
    started = iso_time(run.get("startedAt")) or iso_time(run.get("createdAt"))
    return {
        "id": f"ci-{nwo}-{run['databaseId']}", "source": "ci", "kind": "CI",
        "repo": repo, "nwo": nwo, "run_id": run["databaseId"],
        "workflow": run.get("workflowName", ""), "branch": run.get("headBranch", ""),
        "title": run.get("displayTitle", ""), "event": run.get("event", ""),
        "url": run.get("url", ""), "status": status, "started": started,
        "ended": None if running else iso_time(run.get("updatedAt")),
    }


def select(records, now, max_age=MAX_AGE, per_repo=PER_REPO):
    """The runs of the last <max_age> seconds (and any still running), newest
    first, <per_repo> at most per repo."""
    kept, count = [], {}
    for r in sorted(records, key=lambda r: r.get("started") or 0, reverse=True):
        recent = r["status"] == "running" or now - (r.get("started") or 0) <= max_age
        if recent and count.get(r["repo"], 0) < per_repo:
            kept.append(r)
            count[r["repo"]] = count.get(r["repo"], 0) + 1
    return kept


def gh(args):
    """gh's JSON output, or GhError with its message."""
    try:
        p = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        raise GhError(str(e)) from e
    if p.returncode != 0:
        raise GhError((p.stderr.strip().splitlines() or ["gh failed"])[-1])
    try:
        return json.loads(p.stdout)
    except ValueError as e:
        raise GhError("gh gave no JSON") from e


def fetch(repos, now=None):
    """(records, {repo: error}) for the watched repos, one gh call each, in
    parallel. A repo that fails (network, auth, rate limit) is reported and
    the others are kept."""
    now = datetime.datetime.now().timestamp() if now is None else now

    def one(r):
        runs = gh(["run", "list", "-R", r["nwo"], "--limit", "30", "--json", GH_FIELDS])
        return [record(r["repo"], r["nwo"], x) for x in runs
                if x.get("workflowName") in r["workflows"]]

    records, errors = [], {}
    if not repos:
        return records, errors
    with ThreadPoolExecutor(max_workers=min(8, len(repos))) as pool:
        futures = {r["repo"]: pool.submit(one, r) for r in repos}
    for repo, fut in futures.items():
        try:
            records.extend(fut.result())
        except GhError as e:
            errors[repo] = str(e)
    return select(records, now), errors


def write_cache(records, errors, now):
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    tmp = CACHE + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"runs": records, "errors": errors, "fetched": now}, f)
    os.replace(tmp, CACHE)


def read_cache():
    try:
        with open(CACHE) as f:
            cache = json.load(f)
        return {"runs": cache.get("runs") or [], "errors": cache.get("errors") or {},
                "fetched": cache.get("fetched")}
    except (OSError, ValueError, AttributeError):
        return {"runs": [], "errors": {}, "fetched": None}


def refresh(repos, now=None):
    """Fetch and write the cache: what the popup runs in the background."""
    now = datetime.datetime.now().timestamp() if now is None else now
    records, errors = fetch(repos, now)
    write_cache(records, errors, now)


# --- jobs ------------------------------------------------------------------

def jobs_of(run):
    return gh(["run", "view", str(run["run_id"]), "-R", run["nwo"], "--json", "jobs"])


def _job_status(job):
    if job.get("status") in RUNNING:
        return "running"
    return CONCLUSION.get(job.get("conclusion"), "failed")


def failures(jobs):
    """The failed jobs, with their failed step when there is one."""
    out = []
    for job in (jobs or {}).get("jobs", []):
        if _job_status(job) != "failed":
            continue
        step = next((s["name"] for s in job.get("steps") or []
                     if s.get("conclusion") == "failure"), None)
        out.append(f"{job['name']} › {step}" if step else job["name"])
    return out


def job_lines(jobs):
    """[(status, job name, step running now or "")] for the detail pane."""
    out = []
    for job in (jobs or {}).get("jobs", []):
        st = _job_status(job)
        step = ""
        if st == "running":
            step = next((s["name"] for s in job.get("steps") or []
                         if s.get("status") == "in_progress"), "")
        out.append((st, job["name"], step))
    return out
