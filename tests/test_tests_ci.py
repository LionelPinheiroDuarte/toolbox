"""`x tests`, CI side: which workflows are watched, gh's runs turned into
records, the cache. Against real `gh` JSON (anonymized) in fixtures/tests/."""
import json
import subprocess
from pathlib import Path

import pytest

from x.commands.tests import ci, runs

FIXTURES = Path(__file__).parent / "fixtures" / "tests"


def gh_json(name):
    return json.loads((FIXTURES / name).read_text())


# --- which workflows -------------------------------------------------------

@pytest.mark.parametrize("name, file, watched", [
    ("CI", "ci.yml", True),
    ("ci", "ci.yml", True),
    ("Tests", "tests.yml", True),
    ("Unit test", "unit.yml", True),
    ("Release Build", "release-build.yml", False),
    ("Site", "site.yml", False),
    ("Production check", "prod-check.yml", False),
    ("Audit", "audit.yml", False),
    ("Deploy (FTP)", "deploy-ftp.yml", False),
    ("Special", "special.yml", False),  # "ci" inside a word does not count
    ("Build", "ci-build.yml", True),
])
def test_test_workflows_are_told_by_their_name_or_file(name, file, watched):
    assert ci.is_test_workflow(name, file) is watched


def make_repo(root, name, workflows, remote="https://github.com/me/{name}.git"):
    d = root / name
    (d / ".github" / "workflows").mkdir(parents=True)
    for file, wf_name in workflows.items():
        (d / ".github" / "workflows" / file).write_text(f"name: {wf_name}\non: push\n")
    subprocess.run(["git", "init", "-q", str(d)], check=True)
    if remote:
        subprocess.run(["git", "-C", str(d), "remote", "add", "origin", remote.format(name=name)],
                       check=True)
    return d


def test_workflow_names_from_the_files(tmp_path):
    d = make_repo(tmp_path, "a", {"ci.yml": "CI", "site.yaml": "'Site'"})
    assert ci.workflows(str(d)) == {"CI": "ci.yml", "Site": "site.yaml"}


@pytest.mark.parametrize("url, nwo", [
    ("https://github.com/me/bapix.git", "me/bapix"),
    ("https://github.com/me/bapix", "me/bapix"),
    ("git@github.com:me/bapix.git", "me/bapix"),
    ("ssh://git@github.com/me/bapix.git", "me/bapix"),
    ("https://gitlab.com/me/bapix.git", None),
])
def test_owner_and_name_from_the_remote(url, nwo):
    assert ci.nwo_of(url) == nwo


def test_discover_keeps_github_repos_with_test_workflows(tmp_path):
    make_repo(tmp_path, "bapix", {"ci.yml": "CI", "release-build.yml": "Release Build"})
    make_repo(tmp_path, "brain", {"publish.yml": "Publish"})
    make_repo(tmp_path, "shipmetrics", {"ci.yml": "ci"}, remote=None)
    (tmp_path / "notes").mkdir()
    found = ci.discover(str(tmp_path))
    assert [(r["repo"], r["nwo"], r["workflows"]) for r in found] == [("bapix", "me/bapix", ["CI"])]


def test_two_checkouts_of_one_repo_are_watched_once(tmp_path):
    make_repo(tmp_path, "bapix", {"ci.yml": "CI"})
    make_repo(tmp_path, "bapix-main", {"ci.yml": "CI"},
              remote="https://github.com/me/bapix.git")
    make_repo(tmp_path, "a-copy", {"ci.yml": "CI"}, remote="https://github.com/me/bapix.git")
    assert [r["repo"] for r in ci.discover(str(tmp_path))] == ["bapix"]


def test_the_config_adds_and_removes(tmp_path):
    make_repo(tmp_path, "bapix", {"ci.yml": "CI"})
    make_repo(tmp_path, "brain", {"publish.yml": "Publish", "docs.yml": "Docs"})
    config = {"include": ["brain/Publish"], "exclude": ["bapix"]}
    found = ci.discover(str(tmp_path), config)
    assert [(r["repo"], r["workflows"]) for r in found] == [("brain", ["Publish"])]


def test_a_whole_repo_in_the_config(tmp_path):
    make_repo(tmp_path, "brain", {"publish.yml": "Publish", "docs.yml": "Docs"})
    found = ci.discover(str(tmp_path), {"include": ["brain"]})
    assert sorted(found[0]["workflows"]) == ["Docs", "Publish"]


# --- gh's runs as records ----------------------------------------------------

def test_a_failed_run():
    r = ci.record("bapix", "me/bapix", gh_json("gh-runs.json")[0])
    assert r["source"] == "ci" and r["kind"] == "CI" and r["repo"] == "bapix"
    assert r["status"] == "failed"
    assert r["ended"] - r["started"] == 3
    assert r["branch"] == "feat/branch-1" and r["title"] == "commit 1"
    assert r["run_id"] == 44552942151 and r["nwo"] == "me/bapix"
    assert r["id"] == "ci-me/bapix-44552942151"
    assert runs.status(r) == "failed"


def test_a_passed_run():
    r = ci.record("bapix", "me/bapix", gh_json("gh-runs.json")[3])
    assert r["status"] == "passed" and r["ended"] - r["started"] == 5 * 60 + 35


@pytest.mark.parametrize("status, conclusion, expected", [
    ("in_progress", "", "running"), ("queued", "", "running"), ("waiting", "", "running"),
    ("completed", "cancelled", "stopped"), ("completed", "timed_out", "failed"),
    ("completed", "startup_failure", "failed"), ("completed", "skipped", "stopped"),
])
def test_status_of_a_run(status, conclusion, expected):
    run = dict(gh_json("gh-runs.json")[0], status=status, conclusion=conclusion)
    r = ci.record("bapix", "me/bapix", run)
    assert r["status"] == expected
    assert (r["ended"] is None) == (expected == "running")


def test_only_watched_workflows_recent_runs_and_five_per_repo():
    gh_runs = gh_json("gh-runs.json")
    now = ci.iso_time("2026-11-19T16:00:00Z")
    kept = ci.select([ci.record("bapix", "me/bapix", r) for r in gh_runs if r["workflowName"] == "CI"]
                     , now)
    # 5 CI runs, the 2 of the last 24 h are kept, newest first
    assert [r["run_id"] for r in kept] == [r["databaseId"] for r in gh_runs[:2]]


def test_five_per_repo_at_most():
    base = gh_json("gh-runs.json")[0]
    many = [ci.record("bapix", "me/bapix", dict(base, databaseId=i)) for i in range(8)]
    assert len(ci.select(many, ci.iso_time(base["updatedAt"]))) == 5


# --- jobs ----------------------------------------------------------------------

def test_failed_jobs_are_the_failures():
    assert ci.failures(gh_json("gh-jobs-failed.json")) == ["Lint · Typecheck · Test"]


def test_a_failed_step_is_named():
    jobs = gh_json("gh-jobs-ok.json")
    job = jobs["jobs"][1]
    job["conclusion"] = "failure"
    next(s for s in job["steps"] if s["name"] == "Unit tests")["conclusion"] = "failure"
    assert ci.failures(jobs) == ["Lint · Typecheck · Test › Unit tests"]


def test_a_job_in_progress_shows_its_step():
    jobs = gh_json("gh-jobs-ok.json")
    job = jobs["jobs"][1]
    job.update(status="in_progress", conclusion="")
    for s in job["steps"][4:]:
        s.update(status="pending", conclusion="")
    job["steps"][4].update(status="in_progress")
    lines = ci.job_lines(jobs)
    assert lines[1] == ("running", "Lint · Typecheck · Test", "Lint")
    assert lines[0][0] == "passed"


# --- the cache -------------------------------------------------------------

def test_cache_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(ci, "CACHE", str(tmp_path / "ci.json"))
    r = ci.record("bapix", "me/bapix", gh_json("gh-runs.json")[0])
    ci.write_cache([r], {"vocab": "HTTP 502"}, now=123.0)
    cache = ci.read_cache()
    assert cache["runs"] == [r] and cache["errors"] == {"vocab": "HTTP 502"}
    assert cache["fetched"] == 123.0


def test_no_cache_yet(tmp_path, monkeypatch):
    monkeypatch.setattr(ci, "CACHE", str(tmp_path / "none.json"))
    assert ci.read_cache() == {"runs": [], "errors": {}, "fetched": None}


def test_fetch_keeps_going_when_a_repo_fails(monkeypatch):
    gh_runs = gh_json("gh-runs.json")

    def fake_gh(args):
        if "me/vocab" in args:
            raise ci.GhError("HTTP 502")
        return gh_runs
    monkeypatch.setattr(ci, "gh", fake_gh)
    repos = [{"repo": "bapix", "nwo": "me/bapix", "workflows": ["CI"]},
             {"repo": "vocab", "nwo": "me/vocab", "workflows": ["CI"]}]
    records, errors = ci.fetch(repos, now=ci.iso_time("2026-11-19T16:00:00Z"))
    assert {r["repo"] for r in records} == {"bapix"}
    assert all(r["workflow"] == "CI" for r in records)  # "Site" is not watched
    assert errors == {"vocab": "HTTP 502"}
