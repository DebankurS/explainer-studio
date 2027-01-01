import io
import os
import re
import zipfile
from collections import deque
from dataclasses import dataclass, field
from datetime import timedelta

from check_report import CHECKS, TASK, WHOLE
from entries import keep_packages, keep_reminders
from github_api import Unavailable, read, read_list
from issues import clean
from limits import counts, read_file, read_time
from status import find_open, list_check_issues

EVENTS = {
    "weekly-checks.yml": ("schedule", "workflow_dispatch"),
    "release.yml": ("schedule", "workflow_dispatch"),
    "ci.yml": ("push",),
}
RERUNS = ("weekly-checks.yml", "ci.yml")
FAILED = ("failure", "timed_out", "startup_failure")
STOPPED = ("failure", "timed_out", "cancelled")
LOOK_BACK_DAYS = 14
NIGHT = timedelta(hours=12)
LOG_HOURS = 24
LOG_LINES = 200
MOST_LINE = 1000
MOST_LOG = 200_000_000
MATRIX = re.compile(r" \(.*\)")
STAMP = re.compile(r"\ufeff?(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)\.\d+Z ?(.*)", re.ASCII | re.DOTALL)
TERMINAL = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[@-Z\\-_])")
END = "##[error]"


@dataclass(frozen=True)
class Outcome:
    failed: dict = field(default_factory=dict)
    passed: tuple = ()


def base(run):
    return f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{run['id']}"


def read_runs(workflow, now):
    since = (now - timedelta(days=LOOK_BACK_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    path = f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/workflows/{workflow}/runs"
    runs = []
    for event in EVENTS[workflow]:
        listed = read_list(path, "workflow_runs", event=event, branch="main", created=f">={since}")
        runs += [run for run in listed if counts(run, event)]
    return sorted(runs, key=lambda run: run["id"], reverse=True)


def check_of(job, workflow):
    name = MATRIX.sub("", job["name"])
    return name if name in CHECKS and CHECKS[name].workflow == workflow and CHECKS[name].minutes else None


def ran_out_of_time(job, check):
    if job["conclusion"] != "cancelled" or check is None or not job["started_at"] or not job["completed_at"]:
        return False
    return read_time(job["completed_at"]) - read_time(job["started_at"]) >= timedelta(minutes=CHECKS[check].minutes - 1)


def read_outcome(run, workflow):
    names = tuple(name for name, check in CHECKS.items() if check.workflow == workflow)
    if run["conclusion"] == "success":
        return Outcome(passed=names)
    if run["conclusion"] not in (*FAILED, "cancelled"):
        return Outcome()
    failed, passed = {}, []
    for job in read_list(f"{base(run)}/jobs", "jobs"):
        check = check_of(job, workflow)
        if job["conclusion"] in FAILED or ran_out_of_time(job, check):
            failed.setdefault(check or WHOLE[workflow], []).append(job)
        elif job["conclusion"] == "success" and check:
            passed.append(check)
    if run["conclusion"] == "cancelled" and not failed:
        return Outcome()
    if not failed:
        failed[WHOLE[workflow]] = []
    elif WHOLE[workflow] not in failed:
        passed.append(WHOLE[workflow])
    return Outcome(failed, tuple(name for name in passed if name not in failed))


def find_newest(runs, workflow):
    for place, run in enumerate(runs):
        if run["status"] != "completed":
            if run["run_attempt"] > 1:
                break
            continue
        outcome = read_outcome(run, workflow)
        if outcome.failed or outcome.passed:
            return run, outcome, runs[place + 1 :]
    return None, Outcome(), []


def failed_last_night(run, older, workflow):
    before = read_time(run["created_at"]) - NIGHT
    for other in older:
        if other["status"] != "completed":
            continue
        outcome = read_outcome(other, workflow)
        if outcome.passed and not outcome.failed:
            return False
        if outcome.failed and read_time(other["created_at"]) <= before:
            return True
    return False


def clean_line(text):
    text = clean(TERMINAL.sub("", text)).replace("\t", " ").replace("\n", "").rstrip()
    return text if len(text) <= MOST_LINE else text[:MOST_LINE] + " …"


def read_lines(file):
    seen, time, whole = 0, "", True
    while raw := file.readline(MOST_LINE * 4):
        seen += len(raw)
        if seen > MOST_LOG:
            raise Unavailable
        starts, whole = whole, raw.endswith(b"\n")
        if not starts:
            continue
        text = raw.decode(errors="replace")
        if found := STAMP.fullmatch(text):
            time, text = found.groups()
        yield time, text


def failed_steps(job):
    steps = [step for step in job.get("steps") or () if step["conclusion"] in STOPPED and step["started_at"] and step["completed_at"]]
    known = [(clean_line(step["name"]), step["started_at"].removesuffix("Z"), step["completed_at"].removesuffix("Z")) for step in steps]
    return known or [(None, "", "~")]


def cut_log(lines, steps):
    kept = {step: deque(maxlen=2 * LOG_LINES) for step in steps}
    for time, text in lines:
        for step, found in kept.items():
            if step[1] <= time <= step[2]:
                found.append(text)
    parts = []
    for (name, _, _), found in kept.items():
        found = [clean_line(text) for text in found]
        ends = [place for place, text in enumerate(found) if text.startswith(END)]
        found = found[: ends[-1] + 1] if ends else found
        parts.append({"step": name, "lines": found[-LOG_LINES:]})
    return parts


def read_log(run, jobs):
    data = read(f"{base(run)}/attempts/{run['run_attempt']}/logs")
    parts = []
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for job in jobs:
                pattern = re.compile(rf"\d+_{re.escape(job['name'])}\.txt")
                (member,) = [name for name in archive.namelist() if pattern.fullmatch(name)]
                with archive.open(member) as file:
                    parts += cut_log(read_lines(file), failed_steps(job))
    except Exception:
        raise Unavailable from None
    if not any(part["lines"] for part in parts):
        raise Unavailable
    return parts


def read_entries(run, name, keep):
    artifacts = read_list(f"{base(run)}/artifacts", "artifacts")
    try:
        return keep(read_file(artifacts, name, name))
    except Unavailable:
        raise
    except Exception:
        return None


def claude_files(run, check, jobs, commit):
    about = {"check": check, "what_it_does": CHECKS[check].about, "workflow": f".github/workflows/{CHECKS[check].workflow}"}
    about |= {"repo_is_the_code_that_failed": run["head_sha"] == commit, "packages": "not for this check"}
    files = {"check.json": about, "log.json": read_log(run, jobs)}
    if check == "newest-packages":
        packages = read_entries(run, "packages.json", keep_packages)
        about["packages"] = "unreadable" if packages is None else "listed"
        if packages is not None:
            files["packages.json"] = packages
    return files


def claude_facts(files):
    return {"packages": files.get("packages.json", None if files["check.json"]["packages"] == "unreadable" else [])}


def step(run, task, check=None, **fields):
    state = f"run-{run['id']}/attempt-{run['run_attempt']}{f'/{check}' if check else ''}"
    extra = {"check": check} if check else {}
    return {"task": task, "item": run["id"], "state": state, "extra": extra | fields.pop("extra", {})} | fields


def blocked(run, check, why):
    return step(run, TASK, check, reason="failed_again", blocked=why)


def why_not_reported(run, check, issues):
    title = CHECKS[check].title
    seen = [issue for issue in issues if issue.is_about(check, title) and issue.has_seen(run["id"])]
    if seen:
        stopped = any(issue.is_open and issue.marker["result"] == "started" and not issue.left_alone for issue in seen)
        return "never_finished" if stopped else "reported"
    found = find_open(issues, check, title)
    if found is None:
        return None
    return "no_bots" if found.left_alone else "damaged_issue" if found.marker is None else None


def report(run, check, jobs, commit):
    if check == "reminders":
        extra = {"reminders": read_entries(run, "reminders.json", keep_reminders)}
        yield step(run, "report", check, reason="failed_again", extra=extra)
        return
    without_claude = step(run, "report", check, reason="failed_again")
    if not jobs:
        yield without_claude
        return
    unreadable = []

    def data():
        try:
            return claude_files(run, check, jobs, commit)
        except Unavailable:
            unreadable.append(check)
            raise

    yield step(run, TASK, check, reason="failed_again", claude=True, data=data, facts=claude_facts)
    if unreadable:
        yield without_claude


def may_rerun(run, workflow, context):
    first = run["run_attempt"] == 1 and run["conclusion"] in FAILED
    return first and workflow in RERUNS and context.modes["checks"] == "on"


def find_known(checks, older, workflow, issues):
    _, before, _ = find_newest([run for run in older if run["status"] == "completed"], workflow)
    reported = {
        check for check in checks if (found := find_open(issues, check, CHECKS[check].title)) and found.marker["result"] != "passed"
    }
    return reported | {check for check in checks if check in before.failed}


def look_at(workflow, issues, context):
    run, outcome, older = find_newest(read_runs(workflow, context.now), workflow)
    if run is None:
        return
    needed = []
    for check in outcome.failed:
        why = why_not_reported(run, check, issues)
        if why is None:
            needed.append(check)
        elif why != "reported":
            yield blocked(run, check, why)
    if needed and workflow == "release.yml" and not failed_last_night(run, older, workflow):
        yield blocked(run, needed.pop(), "first_night")
    again = None
    if needed and may_rerun(run, workflow, context):
        again = step(run, "rerun", reason="failed_once")
        if context.history.tried({"bot": "checks"} | again):
            again = None
    known = find_known(needed, older, workflow, issues) if again else needed
    for check in [check for check in needed if check in known]:
        old = context.now - read_time(run["updated_at"]) >= timedelta(hours=LOG_HOURS)
        for found in report(run, check, outcome.failed[check], context.commit):
            if found["task"] == TASK or check == "reminders" or not outcome.failed[check] or old:
                yield found
    if again and len(known) < len(needed):
        yield again
    for check in outcome.passed:
        found = find_open(issues, check, CHECKS[check].title)
        if found and found.marker and not found.left_alone and found.marker["result"] != "passed" and found.marker["run"] <= run["id"]:
            yield step(run, "passed", check, reason="passes_again")


def find(context):
    since = (context.now - timedelta(days=LOOK_BACK_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    issues = list_check_issues(state="open") + list_check_issues(state="closed", since=since)
    unread = False
    for workflow in EVENTS:
        try:
            yield from look_at(workflow, issues, context)
        except (AttributeError, KeyError, TypeError, ValueError, Unavailable):
            unread = True
    if unread:
        raise Unavailable
