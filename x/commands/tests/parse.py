"""What a test run printed, read back: which tool it was, how many tests
passed or failed, which ones failed, and how far a run in progress has got.

Pure functions on the log text, tested against real logs (tests/fixtures/
tests/). The formats are each tool's human output, not a stable API: when a
parser finds nothing, the summary is just empty and the run still shows its
start, end and exit code.

A summary is a dict with whichever of these were found:

    passed, failed, skipped, total   counts (a pytest error counts as failed)
    failures                         names of the failed tests, in order
    error                            the first error message (Maestro)
    progress                         "6/17" or "44%", while the run goes on
    current                          what is running now (a flow, "3 suites")
"""
import os
import re

_CSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# cursor to the first column (Jest's "\x1b[999D"): same as a carriage return
_TO_COL0 = re.compile(r"\x1b\[\d*[DG]")
_OSC = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")


def clean(text):
    """<text> as it ended up on screen: no colours or cursor codes, and of a
    line rewritten with carriage returns, the last version."""
    text = _OSC.sub("", text)
    text = _TO_COL0.sub("\r", text)
    text = _CSI.sub("", text).replace("\r\n", "\n")
    out = []
    for line in text.split("\n"):
        if "\r" in line:
            parts = [p for p in line.split("\r") if p.strip()]
            line = parts[-1] if parts else ""
        out.append(line)
    return "\n".join(out)


# --- which tool -------------------------------------------------------------

_TOOLS = ("jest", "pytest", "playwright", "maestro")


def kind_of(argv):
    """The tool <argv> runs, when the command says so: `npx jest`,
    `python -m pytest`, `node_modules/.bin/jest`. None for `npm test` or a
    script: the log tells then (sniff)."""
    words = [w for w in argv if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w)]
    for i, w in enumerate(words[:4]):
        name = os.path.basename(w)
        if name in _TOOLS:
            return name
        if name == "-m" and i + 1 < len(words) and words[i + 1] in _TOOLS:
            return words[i + 1]
    return None


_E2E_LINE = re.compile(r"^(\d+)/(\d+) (\S+) (\d+(?:\.\d+)?) (running|PASS|FAIL)\b", re.M)
_SIGNATURES = [
    # bapix's scripts/e2e first: its output also holds Maestro's
    ("maestro", _E2E_LINE),
    ("maestro", re.compile(r"^\s*> Flow \S", re.M)),
    ("playwright", re.compile(r"^Running \d+ tests? using \d+ workers?", re.M)),
    ("pytest", re.compile(r"=+ test session starts =+|^=*\s*(?:\d+ \w+(?:, )?)+ in [\d.]+s\b", re.M)),
    ("jest", re.compile(r"^Tests:\s+.*\btotal$|^\s*(?:PASS|FAIL) \S+\.(?:test|spec)\.\w+", re.M)),
]


def sniff(text):
    """The tool, from what it printed; None when nothing matches."""
    text = clean(text)
    for kind, pattern in _SIGNATURES:
        if pattern.search(text):
            return kind
    return None


# --- parsers ----------------------------------------------------------------

def _counts(phrase, words):
    """{word: n} from "2 failed, 40 passed, 42 total", for the given words."""
    found = {}
    for n, word in re.findall(r"(\d+) ([a-z]+(?: [a-z]+)*)", phrase):
        key = words.get(word)
        if key:
            found[key] = found.get(key, 0) + int(n)
    return found


def _dedupe(items):
    return list(dict.fromkeys(items))


def _jest(text, finished):
    s, failures, suites, current_file = {}, [], 0, None
    for line in text.split("\n"):
        m = re.match(r"^\s*(PASS|FAIL)\s+(\S+)", line)
        if m:
            suites += 1
            current_file = m.group(2)
            continue
        m = re.match(r"^\s*● (.+?)\s*$", line)
        if m and m.group(1) != "Console":
            name = m.group(1)
            if name == "Test suite failed to run" and current_file:
                name = f"{current_file}: {name}"
            failures.append(name)
            continue
        m = re.match(r"^Tests:\s+(.*)$", line)
        if m:
            s.update(_counts(m.group(1), {"passed": "passed", "failed": "failed",
                                          "skipped": "skipped", "todo": "skipped",
                                          "total": "total"}))
        m = re.match(r"^Test Suites:.* (\d+) of (\d+) total", line)
        if m and not finished:
            s["progress"] = f"{m.group(1)}/{m.group(2)}"
    s["failures"] = _dedupe(failures)
    if "total" in s:
        s.setdefault("passed", 0)
        s.setdefault("failed", 0)
        s.setdefault("skipped", 0)
    elif not finished and suites:
        s["current"] = f"{suites} suite" + ("s" if suites > 1 else "")
    return s


_PYTEST_END = re.compile(r"^=*\s*((?:\d+ [a-z]+(?:, )?)+) in [\d.]+s\b")


def _pytest(text, finished):
    s, failures = {}, []
    for line in text.split("\n"):
        m = re.match(r"^(FAILED|ERROR) (\S+)", line)
        if m:
            failures.append(m.group(2))
            continue
        m = _PYTEST_END.match(line)
        if m:
            s = _counts(m.group(1), {"passed": "passed", "xpassed": "passed",
                                      "failed": "failed", "error": "failed", "errors": "failed",
                                      "skipped": "skipped", "xfailed": "skipped"})
            for k in ("passed", "failed", "skipped"):
                s.setdefault(k, 0)
            s["total"] = s["passed"] + s["failed"] + s["skipped"]
        m = re.search(r"\[\s*(\d+)%\]\s*$", line)
        if m and not finished:
            s["progress"] = f"{m.group(1)}%"
    s["failures"] = _dedupe(failures)
    return s


def _playwright(text, finished):
    s, failures, planned, done, in_failed = {}, [], None, 0, False
    words = {"passed": "passed", "failed": "failed", "skipped": "skipped", "flaky": "passed",
             "did not run": "skipped", "interrupted": "failed"}
    for line in text.split("\n"):
        m = re.match(r"^Running (\d+) tests?", line)
        if m:
            planned = int(m.group(1))
            continue
        if re.match(r"^\s+(?:✓|✘|-|ok|x)\s+\d+ \[", line):
            done += 1
            continue
        m = re.match(r"^\s+(\d+) (passed|failed|skipped|flaky|did not run|interrupted)\b", line)
        if m:
            s[words[m.group(2)]] = s.get(words[m.group(2)], 0) + int(m.group(1))
            in_failed = m.group(2) == "failed"
            continue
        m = re.match(r"^\s{4}\[[^\]]+\] › (.+?)\s*─*\s*$", line)
        if m and in_failed:
            # "[chromium] › file:l:c › describe › title": keep describe › title
            parts = m.group(1).split(" › ")
            failures.append(" › ".join(parts[1:]) or parts[0])
    if s:
        for k in ("passed", "failed", "skipped"):
            s.setdefault(k, 0)
        s["total"] = s["passed"] + s["failed"] + s["skipped"]
    elif not finished and planned:
        s["progress"] = f"{done}/{planned}"
    s["failures"] = _dedupe(failures)
    return s


def _e2e_runner(text, finished):
    """bapix's scripts/e2e: "rank/total flow scale running|PASS|FAIL …", one
    line per attempt; the last line of a rank is its state."""
    state, total = {}, None
    for line in text.split("\n"):
        m = _E2E_LINE.match(line)
        if m:
            rank, total, flow, scale, what = m.groups()
            state[int(rank)] = (flow, scale, what)
    passed = sum(1 for f, sc, w in state.values() if w == "PASS")
    failed = [f if sc == "1.0" else f"{f} @{sc}"
              for _, (f, sc, w) in sorted(state.items()) if w == "FAIL"]
    s = {"passed": passed, "failed": len(failed), "failures": failed}
    if total:
        s["total"] = int(total)
    running = [(r, f) for r, (f, sc, w) in sorted(state.items()) if w == "running"]
    if running and not finished:
        rank, flow = running[-1]
        s["progress"] = f"{rank}/{total}"
        s["current"] = flow
    return s


def _maestro(text, finished):
    if _E2E_LINE.search(text):
        return _e2e_runner(text, finished)
    lines = text.split("\n")
    flows = [m.group(1).strip() for m in (re.match(r"^\s*> Flow (.+)$", l) for l in lines) if m]
    failed_at = [i for i, l in enumerate(lines) if l.rstrip().endswith("... FAILED")]
    s = {}
    if failed_at:
        s["failures"] = flows[-1:] or ["flow"]
        after = (l.strip() for l in lines[failed_at[-1] + 1:])
        error = next((l for l in after if l), None)
        if error:
            s["error"] = error
    else:
        s["failures"] = []
    if finished:
        s.update(passed=0 if failed_at else 1, failed=1 if failed_at else 0, total=1)
    elif flows:
        s["current"] = flows[-1]
    return s


_PARSERS = {"jest": _jest, "pytest": _pytest, "playwright": _playwright, "maestro": _maestro}


def parse(kind, text, finished=False):
    """The summary of a log of <kind>. With finished=False the run is still
    going: counts that only come at the end are left out, progress is put in."""
    parser = _PARSERS.get(kind)
    if not parser:
        return {}
    try:
        return parser(clean(text), finished)
    except Exception:  # noqa: BLE001 - an odd log must not break a run or the list
        return {}


def line(summary, status):
    """One line for a list: "2 failed · 40 passed", "6/17 · 04b-album"."""
    if status == "running":
        return " · ".join(x for x in (summary.get("progress"), summary.get("current")) if x)
    failed, passed = summary.get("failed"), summary.get("passed")
    if failed:
        return f"{failed} failed · {passed or 0} passed"
    if passed is not None and "total" in summary:
        return f"{passed} passed"
    return ""
