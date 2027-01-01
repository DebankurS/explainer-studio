import io
import os
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ask import REASONS, read_settings
from github_api import Unavailable, load_json, read, read_list
from steps import check_step

WINDOW = timedelta(hours=24)
LONGEST_WAIT = timedelta(hours=19)
EVENTS = ("schedule", "workflow_dispatch", "issue_comment", "issues")
MOST_LISTED = 1000
MOST_BYTES = 1_000_000
DOCS_CHECK = "docs"
CHOSEN = ("pick", "success")
NOTHING_DONE = {CHOSEN, ("claim", "skipped"), ("ask", "skipped")}
PAUSES_ALL = ("sign_in", "plan_used_up")
BOT_LIMITS = (
    ("triage_of_others_issues_per_day", {"bot": "triage", "cause": "automatic"}),
    ("new_fixes_per_day", {"bot": "fix", "task": "fix"}),
)


class TooMany(Unavailable):
    pass


@dataclass(frozen=True)
class Run:
    number: int
    created: datetime
    claude: bool = False
    failure: str | None = None
    step: dict | None = None
    unreadable: tuple = ()


def matches(step, fields):
    return all(step[name] == value for name, value in fields.items())


class History:
    def __init__(self, now, runs=(), failed=False, docs_on=False):
        self.now, self.runs, self.failed, self.docs_on = now, tuple(runs), failed, docs_on
        self.limits = read_settings()["limits"]

    def claude_runs(self, **fields):
        return [run for run in self.runs if run.claude and (not fields or run.step is None or matches(run.step, fields))]

    def runs_towards(self, cause):
        by_command = cause == "command"
        return [run for run in self.claude_runs() if run.step is None or (run.step["cause"] == "command") == by_command]

    def daily_limit(self, cause):
        return self.limits["claude_runs_by_command_per_day" if cause == "command" else "claude_runs_per_day"]

    def kept_runs(self, runs=None):
        runs = self.runs_towards("automatic") if runs is None else runs
        done = any(run.step is not None and run.step["task"] == DOCS_CHECK for run in runs)
        return self.limits["runs_kept_for_docs_check"] if self.docs_on and not done else 0

    def why_none_free(self, cause, runs):
        by_command, limit = cause == "command", self.daily_limit(cause)
        if len(runs) >= limit:
            return "command_limit" if by_command else "daily_limit"
        return "kept_for_docs" if not by_command and len(runs) >= limit - self.kept_runs(runs) else None

    def next_free(self, cause):
        runs = self.runs_towards(cause)
        if self.failed or not self.why_none_free(cause, runs):
            return None
        for created in sorted(run.created for run in runs):
            free = (created + WINDOW + timedelta(minutes=1)).replace(second=0)
            if not self.why_none_free(cause, [run for run in runs if run.created >= free - WINDOW]):
                return free
        return None

    def pause(self, bot):
        since = self.now - timedelta(hours=self.limits["pause_hours"])
        if any(run.failure in PAUSES_ALL and run.created >= since for run in self.runs):
            return "all_paused"
        failures = [run for run in self.claude_runs(bot=bot) if run.failure and run.created >= since]
        return "bot_paused" if bot and len(failures) >= self.limits["failed_runs_before_pause"] else None

    def tried(self, step):
        same = {name: step[name] for name in ("bot", "task", "item", "state")}
        return sum(run.step is not None and run.step["mode"] == "on" and matches(run.step, same) for run in self.runs)

    def hold(self, step):
        automatic = step["cause"] == "automatic"
        if step["claude"]:
            if self.failed:
                return "count_failed"
            why = self.why_none_free(step["cause"], self.runs_towards(step["cause"]))
            if why and (why != "kept_for_docs" or step["task"] != DOCS_CHECK):
                return why
            for name, fields in BOT_LIMITS:
                if matches(step, fields) and len(self.claude_runs(**fields)) >= self.limits[name]:
                    return "bot_limit"
            if automatic and (paused := self.pause(step["bot"])):
                return paused
        elif automatic and self.failed:
            return "history_unknown"
        if step["task"] == "stop":
            return "stop_tried" if self.tried(step) >= self.limits["attempts_per_stop_command"] else None
        return "tried" if step["cause"] != "manual" and self.tried(step) else None


def read_time(text):
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def read_file(artifacts, artifact, name):
    found = [item for item in artifacts if item["name"] == artifact]
    if len(found) != 1 or found[0]["expired"] is not False or not 0 < found[0]["size_in_bytes"] <= MOST_BYTES:
        raise ValueError
    data = read(f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/artifacts/{found[0]['id']}/zip")
    with zipfile.ZipFile(io.BytesIO(data)) as archive, archive.open(name) as file:
        raw = file.read(MOST_BYTES + 1)
    if len(raw) > MOST_BYTES:
        raise ValueError
    return load_json(raw)


def read_failure(artifacts):
    failure = read_file(artifacts, "answer", "failure.json")
    if failure["reason"] not in REASONS:
        raise ValueError
    return failure["reason"]


def is_waiting(run):
    return run["status"] == "pending" and run["run_attempt"] == 1


def read_run(run):
    base = f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{run['id']}"
    jobs = read_list(f"{base}/jobs", "jobs", filter="all")
    asks = [job["conclusion"] for job in jobs if job["name"] == "ask"]
    times = [read_time(job["started_at"]) for job in jobs if job["name"] == "ask" and job["conclusion"] != "skipped" and job["started_at"]]
    ended = {(job["name"], job["conclusion"]) for job in jobs if job["name"] != "report"}
    idle = ended >= NOTHING_DONE and all(conclusion == "skipped" for _, conclusion in ended - {CHOSEN})
    artifacts = read_list(f"{base}/artifacts", "artifacts") if jobs and not idle else []
    started = any(conclusion != "skipped" for conclusion in asks)
    failure, step, unreadable = None, None, []
    if started or any(item["name"] == "step" for item in artifacts):
        try:
            step = check_step(read_file(artifacts, "step", "step.json"))
        except Unavailable:
            raise
        except Exception:
            unreadable.append("step.json")
    if any(conclusion not in (None, "success", "skipped") for conclusion in asks):
        try:
            failure = read_failure(artifacts)
        except Unavailable:
            raise
        except Exception:
            failure = "other"
            unreadable.append("failure.json")
    claude = started or (not asks and run["status"] != "completed" and (bool(jobs) or not is_waiting(run)))
    return Run(run["id"], max([read_time(run["created_at"]), *times]), claude, failure, step, tuple(unreadable))


def counts(run, event):
    if run["event"] != event or run["head_branch"] != "main" or run["id"] == int(os.environ["GITHUB_RUN_ID"]):
        return False
    repo = run["head_repository"]
    if repo is None or repo["id"] != int(os.environ["GITHUB_REPOSITORY_ID"]):
        return False
    if event == "issue_comment" and run["actor"]["id"] != int(os.environ["GITHUB_REPOSITORY_OWNER_ID"]):
        return False
    return run["conclusion"] != "skipped"


def is_next_in_line(run):
    return is_waiting(run) and run["run_number"] > int(os.environ["GITHUB_RUN_NUMBER"])


def list_runs(since, event):
    path = f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/workflows/upkeep.yml/runs"
    only = {"actor": os.environ["GITHUB_REPOSITORY_OWNER"]} if event == "issue_comment" else {}
    try:
        listed = read_list(path, "workflow_runs", event=event, created=f">={since.strftime('%Y-%m-%dT%H:%M:%SZ')}", **only)
        if len(listed) >= MOST_LISTED:
            raise TooMany
        return [run for run in listed if counts(run, event) and not is_next_in_line(run)]
    except (KeyError, TypeError, ValueError):
        raise Unavailable from None


def too_many_new_issues(now):
    try:
        begun = [run for run in list_runs(now - WINDOW, "issues") if not is_waiting(run)]
    except TooMany:
        return True
    return len(begun) >= read_settings()["limits"]["runs_started_by_new_issues_per_day"]


def read_history(now, docs_on=False):
    runs, failed = [], False
    for event in EVENTS:
        try:
            wanted = list_runs(now - WINDOW - LONGEST_WAIT, event)
        except Unavailable:
            failed = True
            continue
        for run in wanted:
            try:
                runs.append(read_run(run))
            except (Unavailable, KeyError, TypeError, ValueError):
                failed = True
    return History(now, [run for run in runs if run.created >= now - WINDOW], failed, docs_on)
