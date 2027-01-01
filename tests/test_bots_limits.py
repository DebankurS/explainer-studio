import io
import json
import os
import re
import shlex
import sys
import zipfile
from datetime import UTC, datetime, timedelta
from importlib import import_module
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts/bots"), str(ROOT / "scripts/review")]

import limits  # noqa: E402

NOW = datetime(2027, 6, 15, 18, 23, 45, tzinfo=UTC)
OWNER, STRANGER, REPO = 11, 99, 77
COMMIT = "a" * 40
STAND_IN = """
import json, os, sys
from pathlib import Path
here = Path(os.environ["HERE"])
words = sys.argv[1:]
query = dict(word.split("=", 1) for flag, word in zip(words, words[1:]) if flag == "-f")
(path,) = [word for word in words if word.startswith("repos/")]
method = words[words.index("--method") + 1]
with (here / "calls").open("a") as file:
    file.write(json.dumps([path, query]) + "\\n")
name = path.removeprefix("repos/owner/repo/").replace("/", "_") + "".join(f"_{query[key]}" for key in ("event", "state") if key in query)
if method != "GET":
    has_content = "--input" in words
    assert not has_content or words[words.index("--input") + 1] == "-"
    with (here / "writes").open("a") as file:
        file.write(json.dumps([method, path, json.load(sys.stdin) if has_content else None]) + "\\n")
    name = f"{method}_{name}"
if not (here / name).exists():
    print("SECRET-ERROR", file=sys.stderr)
    sys.exit(1)
sys.stdout.buffer.write((here / name).read_bytes())
"""


def when(hours):
    return (NOW - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def a_step(**fields):
    step = {"version": 1, "mode": "on", "bot": "triage", "task": "triage", "cause": "automatic", "claude": True, "item": 5}
    return step | {"state": "issue-5", "commit": COMMIT, "command": None, "reason": "command"} | fields


def an_issue(number, user=STRANGER, hours=5, **fields):
    issue = {"id": number * 100, "number": number, "title": f"Issue {number}", "state": "open", "labels": [], "comments": 0}
    issue |= {"user": {"id": user, "login": "someone", "type": "User"}, "created_at": when(hours), "closed_at": None}
    return issue | {"body_html": f"<p>Text {number}</p>"} | fields


class FixedTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz)


class GitHub:
    def __init__(self, folder):
        self.folder, self.last = folder, 0
        self.runs = {event: [] for event in limits.EVENTS}
        self.save_runs()
        for name in ("issues_comments", "issues_open", "issues_closed", "issues_all"):
            self.answer(name, [[]])
        for number in (9, 12):
            self.answer(f"issues_{number}_comments", [[]])
            self.answer(f"issues_{number}", an_issue(number))

    def answer(self, name, content):
        (self.folder / name).write_bytes(content if type(content) is bytes else json.dumps(content).encode())

    def save_runs(self):
        for event, runs in self.runs.items():
            self.answer(f"actions_workflows_upkeep.yml_runs_{event}", [{"total_count": len(runs), "workflow_runs": runs}])

    def run(
        self,
        ask="success",
        step=None,
        reason=None,
        event="schedule",
        hours=1,
        status="completed",
        files=None,
        began=None,
        jobs=None,
        **fields,
    ):
        self.last += 1
        number = self.last
        run = {"id": number, "event": event, "head_branch": "main", "head_repository": {"id": REPO}, "actor": {"id": OWNER}}
        run |= {"status": status, "conclusion": "success" if status == "completed" else None, "created_at": when(hours)}
        run |= {"run_attempt": 1, "run_number": number}
        self.runs[event].append(run | fields)
        self.save_runs()
        claim = "skipped" if ask == "skipped" and not step and not files else "success"
        started = when(hours if began is None else began)
        if jobs is None:
            jobs = [("pick", "success", started)]
            jobs += [] if ask == "missing" else [("claim", claim, started), ("ask", ask, started)]
        names = ("name", "conclusion", "started_at")
        jobs = [{"id": place} | dict(zip(names, job, strict=True)) for place, job in enumerate(jobs)]
        self.answer(f"actions_runs_{number}_jobs", [{"total_count": len(jobs), "jobs": jobs}])
        files = files or {}
        files = ({"step": ("step.json", json.dumps(step))} if step else {}) | files
        files = ({"answer": ("failure.json", json.dumps({"task": "triage", "reason": reason}))} if reason else {}) | files
        artifacts = []
        for place, (name, (member, text)) in enumerate(files.items()):
            packed = io.BytesIO()
            with zipfile.ZipFile(packed, "w") as archive:
                archive.writestr(member, text)
            ident = number * 10 + place
            self.answer(f"actions_artifacts_{ident}_zip", packed.getvalue())
            artifacts.append({"id": ident, "name": name, "expired": False, "size_in_bytes": len(packed.getvalue())})
        self.answer(f"actions_runs_{number}_artifacts", [{"total_count": len(artifacts), "artifacts": artifacts}])
        return number

    def calls(self):
        return self.lines("calls")

    def writes(self):
        return self.lines("writes")

    def lines(self, name):
        path = self.folder / name
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


@pytest.fixture
def github(tmp_path, monkeypatch):
    for name in ("pick", "docs_check", "reminders"):
        monkeypatch.setattr(import_module(name), "datetime", FixedTime)
    folder = tmp_path / "github"
    folder.mkdir()
    (folder / "stand_in.py").write_text(STAND_IN)
    gh = folder / "gh"
    gh.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} -I -S {shlex.quote(str(folder / "stand_in.py"))} "$@"\n')
    gh.chmod(0o755)
    env = {"PATH": f"{folder}:{os.environ['PATH']}", "HERE": str(folder), "GITHUB_REPOSITORY": "owner/repo", "GITHUB_RUN_ID": "1000"}
    env["GITHUB_RUN_NUMBER"] = "1000"
    env |= {"GITHUB_REPOSITORY_ID": str(REPO), "GITHUB_REPOSITORY_OWNER": "owner", "GITHUB_REPOSITORY_OWNER_ID": str(OWNER)}
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return GitHub(folder)


def some_runs(number, hours=1, **fields):
    created = NOW - timedelta(hours=hours)
    return [limits.Run(n, created, True, step=a_step(bot="checks", task="checks", state=f"x-{n}", **fields)) for n in range(number)]


def read():
    return limits.read_history(NOW)


@pytest.mark.parametrize(("runs", "held"), [(9, None), (10, "daily_limit"), (11, "daily_limit")])
def test_the_daily_limit(github, runs, held):
    for _ in range(runs):
        github.run(step=a_step(bot="checks", task="checks", state="x"))
    history = read()
    assert len(history.claude_runs()) == runs and not history.failed
    for cause in ("automatic", "manual"):
        assert history.hold(a_step(cause=cause)) == held
    assert history.hold(a_step(cause="command")) is None and history.hold(a_step(claude=False)) is None


@pytest.mark.parametrize(("runs", "held"), [(29, None), (30, "command_limit"), (31, "command_limit")])
def test_commands_have_their_own_daily_limit(runs, held):
    history = limits.History(NOW, some_runs(runs, cause="command"))
    assert history.hold(a_step(cause="command", item=8)) == held
    assert history.hold(a_step(cause="command", item=8, claude=False)) is None
    assert history.hold(a_step(cause="command", item=8, claude=False, bot=None, task="stop")) is None
    for cause in ("automatic", "manual"):
        assert history.hold(a_step(cause=cause, item=8)) is None


@pytest.mark.parametrize("cause", ["automatic", "manual"])
def test_other_runs_dont_hold_commands_back(cause):
    history = limits.History(NOW, some_runs(40, cause=cause))
    assert history.hold(a_step(cause="command", item=8)) is None
    assert history.hold(a_step(cause="manual", item=8)) == "daily_limit"


def test_a_run_with_an_unknown_cause_counts_towards_both_limits():
    unknown = limits.Run(99, NOW, True)
    history = limits.History(NOW, [*some_runs(9), *some_runs(29, cause="command"), unknown])
    assert history.hold(a_step(cause="manual", item=8)) == "daily_limit"
    assert history.hold(a_step(cause="command", item=8)) == "command_limit"
    assert len(history.runs_towards("manual")) == 10 and len(history.runs_towards("command")) == 30


@pytest.mark.parametrize(
    "made",
    [
        {"files": {"step": ("step.json", "oops")}},
        {"files": {"step": ("step.json", json.dumps(a_step(cause="other")))}},
        {"ask": "failure"},
        {"ask": "cancelled"},
        {"ask": "missing", "status": "in_progress"},
        {"ask": None, "status": "in_progress"},
        {"ask": "missing", "status": "queued", "jobs": []},
        {"ask": "missing", "status": "pending", "jobs": [], "run_attempt": 2},
    ],
)
@pytest.mark.parametrize("event", ["issue_comment", "schedule"])
def test_a_run_whose_cause_isnt_known_is_in_both_counts(github, event, made):
    github.run(event=event, **made)
    history = read()
    assert not history.failed and [len(history.runs_towards(cause)) for cause in ("automatic", "command")] == [1, 1]


@pytest.mark.parametrize("cause", ["automatic", "manual", "command"])
@pytest.mark.parametrize(
    "made",
    [
        {},
        {"ask": "failure"},
        {"ask": "cancelled"},
        {"ask": "missing", "status": "in_progress"},
        {"ask": None, "status": "in_progress"},
        {"status": "pending", "run_attempt": 2, "run_number": 2000},
        {"event": "schedule"},
        {"mode": "dry-run"},
    ],
)
def test_a_run_with_a_known_cause_is_in_one_count(github, cause, made):
    made = {"event": "issue_comment"} | made
    github.run(step=a_step(cause=cause, mode=made.pop("mode", "on")), **made)
    history = read()
    counted = {kind: len(history.runs_towards(kind)) for kind in ("automatic", "manual", "command")}
    command = int(cause == "command")
    assert counted == {"automatic": 1 - command, "manual": 1 - command, "command": command}


def test_a_held_back_command_isnt_a_claude_run(github):
    github.run("skipped", a_step(cause="command", task="held-back", claude=False), event="issue_comment")
    assert not read().claude_runs()


@pytest.mark.parametrize("second", [0, 1, 59])
def test_the_next_free_time_comes_from_the_runs_of_the_same_limit(second):
    now = NOW.replace(second=second)
    others = [limits.Run(n, now - timedelta(hours=20 - n), True, step=a_step()) for n in range(11)]
    commands = [limits.Run(100 + n, now - timedelta(minutes=600 - n), True, step=a_step(cause="command")) for n in range(32)]
    history = limits.History(NOW, [*commands, *others])

    def after(run):
        return (run.created + timedelta(hours=24, minutes=1)).replace(second=0)

    assert history.next_free("command") == after(commands[2])
    assert history.next_free("automatic") == history.next_free("manual") == after(others[1])
    assert limits.History(NOW, others).next_free("command") is None
    assert limits.History(NOW, commands).next_free("automatic") is None
    unknown = limits.Run(200, NOW - timedelta(hours=23), True)
    assert limits.History(NOW, [*commands[:29], unknown]).next_free("command") == after(unknown)
    assert limits.History(NOW, commands, failed=True).next_free("command") is None
    none_allowed = limits.History(NOW, commands)
    none_allowed.limits = none_allowed.limits | {"claude_runs_per_day": 0, "claude_runs_by_command_per_day": 0}
    assert none_allowed.next_free("automatic") is None and none_allowed.next_free("command") is None


@pytest.mark.parametrize(
    ("ask", "status", "counted"),
    [
        ("success", "completed", 1),
        ("failure", "completed", 1),
        ("cancelled", "completed", 1),
        ("skipped", "completed", 0),
        ("missing", "completed", 0),
        (None, "in_progress", 1),
        ("missing", "pending", 1),
        ("success", "pending", 1),
        ("skipped", "pending", 0),
        ("missing", "queued", 1),
        ("skipped", "in_progress", 0),
    ],
)
def test_a_run_counts_if_claude_started_or_still_may(github, ask, status, counted):
    github.run(ask, status=status)
    assert len(read().claude_runs()) == counted


def test_waiting_runs_cost_no_calls_and_hold_nothing_back(github):
    for _ in range(40):
        github.run(event="issues", status="pending", actor={"id": STRANGER}, jobs=[], run_number=2000)
    history = read()
    assert not history.failed and len(github.calls()) == len(limits.EVENTS)
    assert history.hold(a_step()) is None and history.hold(a_step(cause="command")) is None


def test_an_older_run_listed_as_waiting_is_read_before_it_is_left_out(github):
    for _ in range(10):
        github.run(event="issues", status="pending", jobs=[])
    history = read()
    assert not history.failed and not history.claude_runs() and len(github.calls()) == len(limits.EVENTS) + 10
    for number in range(3):
        github.run(event="issues", status="pending", step=a_step(item=number + 20, state=f"issue-{number + 20}"))
    history = read()
    assert len(history.claude_runs()) == 3 and history.hold(a_step(item=8)) == "bot_limit"
    (github.folder / "actions_runs_1_jobs").unlink()
    assert read().failed


@pytest.mark.parametrize(("attempt", "counted"), [(1, 0), (2, 1)])
def test_only_a_first_attempt_can_be_left_out_as_waiting(github, attempt, counted):
    github.run(status="pending", jobs=[], run_attempt=attempt)
    assert len(read().claude_runs()) == counted


def test_a_waiting_rerun_still_counts_for_its_first_attempt(github):
    github.run(step=a_step(), status="pending", run_attempt=2, run_number=2000)
    assert len(read().claude_runs()) == 1


@pytest.mark.parametrize(("created", "began", "counted"), [(42, 23, 1), (42, 25, 0), (29, 23, 1), (25, 25, 0), (23, 23, 1)])
def test_the_day_starts_when_claude_did(github, created, began, counted):
    github.run(step=a_step(), event="issues", hours=created, began=began)
    history = read()
    assert len(history.claude_runs()) == counted
    assert not counted or history.runs[0].created == NOW - timedelta(hours=began)


@pytest.mark.parametrize(
    ("asks", "hours"),
    [
        ([("success", 5), ("failure", 2)], 2),
        ([("failure", 2), ("success", 5)], 2),
        ([("success", 5), ("skipped", 1)], 5),
        ([("success", None)], 7),
    ],
)
def test_the_last_real_start_of_claude_counts(github, asks, hours):
    github.run(step=a_step(), hours=7, jobs=[("ask", end, began and when(began)) for end, began in asks])
    history = read()
    assert not history.failed and [run.created for run in history.claude_runs()] == [NOW - timedelta(hours=hours)]


NOTHING_DONE = [("pick", "success", None), ("claim", "skipped", None), ("ask", "skipped", None)]


@pytest.mark.parametrize(
    ("jobs", "calls"),
    [
        ([], 1),
        (NOTHING_DONE, 1),
        ([*NOTHING_DONE, ("post", "skipped", None), ("report", "success", None)], 1),
        ([*NOTHING_DONE, ("later", "success", None)], 3),
        ([*NOTHING_DONE, ("later", None, None)], 3),
        ([("pick", "failure", None), *NOTHING_DONE[1:]], 3),
        ([NOTHING_DONE[0], ("claim", "failure", None), NOTHING_DONE[2]], 3),
        ([*NOTHING_DONE, ("claim", "success", None)], 3),
        (NOTHING_DONE[::2], 3),
    ],
)
def test_the_files_of_a_run_that_did_nothing_arent_read(github, jobs, calls):
    github.run(step=a_step(), jobs=jobs)
    history = read()
    assert len(github.calls()) == len(limits.EVENTS) + calls
    assert history.hold(a_step()) == ("tried" if calls == 3 else None) and not history.claude_runs()


def test_a_wait_after_which_claude_is_still_counted_covers_a_full_queue():
    settings = limits.read_settings()["limits"]
    claude_runs = settings["claude_runs_per_day"] + settings["claude_runs_by_command_per_day"]
    assert limits.LONGEST_WAIT >= timedelta(minutes=100 + claude_runs * 25)


def test_the_document_names_the_hours_that_are_read():
    text = (ROOT / "docs/UPKEEP.md").read_text(encoding="utf-8")
    wait, every = (int(time / timedelta(hours=1)) for time in (limits.LONGEST_WAIT, limits.WINDOW + limits.LONGEST_WAIT))
    assert f"also if the run waited up to {wait} hours before" in text and f"opened by others in the last {every} hours" in text


@pytest.mark.parametrize(
    "fields",
    [
        {"head_repository": {"id": 5}},
        {"head_repository": None},
        {"head_branch": "other"},
        {"event": "push"},
        {"event": "pull_request"},
        {"id": 1000},
        {"conclusion": "skipped"},
    ],
)
def test_runs_that_arent_ours_are_ignored(github, fields):
    github.run(step=a_step())
    github.runs["schedule"][0] |= fields
    github.save_runs()
    history = read()
    assert not history.runs and not history.failed and len(github.calls()) == len(limits.EVENTS)


def test_comments_by_strangers_dont_count(github):
    github.run(event="issue_comment", actor={"id": STRANGER})
    github.run(event="issue_comment")
    assert [run.number for run in read().runs] == [2]


def test_runs_started_by_a_strangers_issue_count(github):
    for number in range(3):
        github.run(event="issues", actor={"id": STRANGER}, step=a_step(item=number + 20, state=f"issue-{number + 20}"))
    history = read()
    assert len(history.claude_runs()) == 3
    assert history.hold(a_step(item=8, state="issue-8")) == "bot_limit"


@pytest.mark.parametrize(("runs", "flooded"), [(9, False), (10, True)])
def test_too_many_new_issues(github, runs, flooded):
    for _ in range(runs):
        github.run("missing", event="issues", actor={"id": STRANGER})
    github.run(event="issues", status="pending", jobs=[])
    github.run("missing", event="issues", conclusion="skipped")
    github.run("missing", event="schedule")
    assert limits.too_many_new_issues(NOW) is flooded and len(github.calls()) == 1


@pytest.mark.parametrize("listed", [1000, 1200])
def test_a_list_that_github_cuts_off_is_a_flood(github, listed):
    github.run(event="issues", conclusion="skipped")
    (run,) = github.runs["issues"]
    github.runs["issues"] = [run | {"id": number} for number in range(2000, 2000 + listed)]
    github.save_runs()
    assert limits.too_many_new_issues(NOW) is True
    assert read().failed


def test_each_trigger_is_asked_for_by_itself(github):
    read()
    since = f">={when(43)}"
    path = "repos/owner/repo/actions/workflows/upkeep.yml/runs"
    assert github.calls() == [
        [path, {"per_page": "100", "event": "schedule", "created": since}],
        [path, {"per_page": "100", "event": "workflow_dispatch", "created": since}],
        [path, {"per_page": "100", "event": "issue_comment", "created": since, "actor": "owner"}],
        [path, {"per_page": "100", "event": "issues", "created": since}],
    ]


BROKEN = [None, b"", b"not json", b"[]", b"{}", b"[{}]", b"[[]]", b"[null]", b"\xff"]


@pytest.mark.parametrize("answer", BROKEN)
@pytest.mark.parametrize("name", [*(f"actions_workflows_upkeep.yml_runs_{event}" for event in limits.EVENTS), "actions_runs_1_jobs"])
def test_a_failed_count_is_a_reached_limit(github, name, answer):
    github.run(step=a_step())
    if answer is None:
        (github.folder / name).unlink()
    else:
        github.answer(name, answer)
    history = read()
    assert history.failed
    for cause in ("automatic", "command", "manual"):
        assert history.hold(a_step(cause=cause, item=8)) == "count_failed"
    assert history.hold(a_step(claude=False, item=8)) == "history_unknown"
    assert history.hold(a_step(claude=False, item=8, cause="command")) is None


def test_a_failed_list_of_artifacts_is_a_reached_limit(github):
    github.run(step=a_step())
    github.answer("actions_runs_1_artifacts", b"oops")
    assert read().failed


def test_a_list_that_is_cut_off_is_a_reached_limit(github):
    github.run()
    name = "actions_workflows_upkeep.yml_runs_schedule"
    github.answer(name, [{"total_count": 2, "workflow_runs": github.runs["schedule"]}])
    assert read().failed


@pytest.mark.parametrize(("listed", "failed"), [(999, False), (1000, True)])
def test_more_runs_than_github_lists(github, listed, failed):
    github.run(conclusion="skipped")
    (run,) = github.runs["schedule"]
    github.runs["schedule"] = [run | {"id": number} for number in range(2000, 2000 + listed)]
    github.save_runs()
    assert read().failed is failed


def test_all_attempts_and_pages_are_read(github):
    github.run()
    github.answer(
        "actions_runs_1_jobs",
        [
            {"total_count": 2, "jobs": [{"id": n, "name": "ask", "conclusion": c, "started_at": when(1)}]}
            for n, c in enumerate(("skipped", "success"))
        ],
    )
    assert len(read().claude_runs()) == 1
    assert ["repos/owner/repo/actions/runs/1/jobs", {"per_page": "100", "filter": "all"}] in github.calls()


def test_only_automatic_triage_has_its_own_limit(github):
    for _ in range(3):
        github.run(step=a_step())
    github.run(step=a_step(cause="command"))
    history = read()
    assert history.hold(a_step(item=8)) == "bot_limit"
    assert history.hold(a_step(item=8, cause="command")) is None
    assert history.hold(a_step(item=8, bot="checks", task="checks")) is None


def test_new_fixes_have_their_own_limit(github):
    fix = a_step(bot="fix", task="fix", cause="command")
    for number in range(3):
        github.run(step=fix | {"state": f"command-{number}"})
    history = read()
    assert history.hold(fix | {"item": 8}) == "bot_limit"
    assert history.hold(fix | {"item": 8, "task": "repair"}) is None


UNREADABLE = [
    {},
    {"step": ("step.json", "oops")},
    {"step": ("step.json", "{}")},
    {"step": ("step.json", json.dumps(a_step(item="5")))},
    {"step": ("step.json", json.dumps(a_step(state="a b")))},
    {"step": ("other.json", "{}")},
]


@pytest.mark.parametrize("files", UNREADABLE)
def test_a_run_without_a_readable_step_counts_for_every_bot(github, files):
    for _ in range(3):
        github.run(files=files)
    history = read()
    assert {run.unreadable for run in history.runs} == {("step.json",)} and not history.failed
    assert history.hold(a_step(item=8)) == "bot_limit"
    assert history.hold(a_step(item=8, bot="fix", task="fix")) == "bot_limit"
    assert history.hold(a_step(item=8, bot="checks", task="checks")) is None


@pytest.mark.parametrize("place", [0, 1])
def test_a_download_that_fails_makes_the_count_fail(github, place):
    github.run("failure", a_step(), "sign_in")
    assert read().hold(a_step(item=8)) == "all_paused"
    (github.folder / f"actions_artifacts_{10 + place}_zip").unlink()
    history = read()
    assert history.failed
    assert history.hold(a_step(item=8)) == "count_failed"
    assert history.hold(a_step(cause="command")) == "count_failed"
    assert history.hold(a_step(claude=False)) == "history_unknown"


@pytest.mark.parametrize("change", [{"expired": True}, {"size_in_bytes": 2_000_000}, {"size_in_bytes": None}])
def test_an_expired_or_huge_file_isnt_read(github, change):
    github.run(step=a_step())
    (page,) = json.loads((github.folder / "actions_runs_1_artifacts").read_text())
    page["artifacts"][0] |= change
    github.answer("actions_runs_1_artifacts", [page])
    assert read().runs[0].unreadable == ("step.json",)
    assert not [path for path, _ in github.calls() if path.endswith("/zip")]


def test_a_file_that_unpacks_to_too_much_isnt_read(github):
    github.run(files={"step": ("step.json", " " * 5_000_000 + json.dumps(a_step()))})
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("step.json", " " * 5_000_000 + json.dumps(a_step()))
    github.answer("actions_artifacts_10_zip", packed.getvalue())
    (page,) = json.loads((github.folder / "actions_runs_1_artifacts").read_text())
    page["artifacts"][0]["size_in_bytes"] = len(packed.getvalue())
    github.answer("actions_runs_1_artifacts", [page])
    assert read().runs[0].unreadable == ("step.json",)


@pytest.mark.parametrize(("failures", "held"), [(2, None), (3, "bot_paused")])
def test_failures_pause_only_their_own_bot(github, failures, held):
    checks = a_step(bot="checks", task="checks")
    for _ in range(failures):
        github.run("failure", checks, "unusable_answer")
    history = read()
    assert history.hold(checks | {"item": 8}) == held
    assert history.hold(checks | {"item": 8, "cause": "command"}) is None
    assert history.hold(checks | {"item": 8, "cause": "manual"}) is None
    assert history.hold(checks | {"item": 8, "claude": False}) is None
    assert history.hold(a_step(item=8)) is None


@pytest.mark.parametrize("reason", ["sign_in", "plan_used_up"])
def test_a_failed_sign_in_pauses_every_bot(github, reason):
    github.run("failure", a_step(), reason, hours=23)
    history = read()
    for bot in ("triage", "checks", "fix", "merge", None):
        step = a_step(bot=bot, task="x", item=8)
        assert history.hold(step) == "all_paused"
        assert history.hold(step | {"cause": "command"}) is None
        assert history.hold(step | {"cause": "manual"}) is None


@pytest.mark.parametrize("files", [{}, {"answer": ("failure.json", "oops")}, {"answer": ("failure.json", '{"reason": "made_up"}')}])
def test_a_failure_without_a_readable_reason_is_another_reason(github, files):
    for _ in range(3):
        github.run("failure", a_step(bot="checks", task="checks"), files=files)
    history = read()
    assert {(run.failure, run.unreadable) for run in history.runs} == {("other", ("failure.json",))}
    assert history.hold(a_step(bot="checks", task="checks", item=8)) == "bot_paused"
    assert history.hold(a_step(item=8)) is None


@pytest.mark.parametrize(
    ("change", "held"),
    [
        ({}, "tried"),
        ({"cause": "command"}, "tried"),
        ({"cause": "manual"}, None),
        ({"state": "issue-6"}, None),
        ({"item": 6}, None),
        ({"task": "other"}, None),
        ({"bot": "checks"}, None),
    ],
)
@pytest.mark.parametrize("ask", ["success", "failure", "skipped"])
def test_the_same_step_isnt_tried_twice(github, ask, change, held):
    github.run(ask, a_step(), "other" if ask == "failure" else None)
    assert read().hold(a_step(**change)) == held


def test_a_dry_run_counts_but_isnt_a_try(github):
    github.run(step=a_step(mode="dry-run"))
    history = read()
    assert len(history.claude_runs()) == 1 and history.hold(a_step()) is None


def test_two_artifacts_with_the_same_name_arent_read(github):
    github.run(step=a_step())
    (page,) = json.loads((github.folder / "actions_runs_1_artifacts").read_text())
    page["artifacts"].append(page["artifacts"][0] | {"id": 11})
    github.answer("actions_runs_1_artifacts", [page | {"total_count": 2}])
    (run,) = read().runs
    assert run.step is None and run.unreadable == ("step.json",)


@pytest.mark.parametrize(("reason", "held"), [("sign_in", "all_paused"), ("other", "bot_paused")])
@pytest.mark.parametrize("hours", [11, 13])
def test_a_pause_ends(reason, held, hours):
    runs = [limits.Run(n, NOW - timedelta(hours=hours), True, reason, a_step(cause="command")) for n in range(3)]
    history = limits.History(NOW, runs)
    history.limits = history.limits | {"pause_hours": 12}
    assert history.hold(a_step(item=8)) == (held if hours < 12 else None)


def test_a_pause_isnt_longer_than_the_runs_that_are_read():
    assert timedelta(0) < timedelta(hours=limits.read_settings()["limits"]["pause_hours"]) <= limits.WINDOW


def test_every_reason_for_waiting_has_a_sentence():
    import pick

    words = set(re.findall(r'return "(\w+)"', (ROOT / "scripts/bots/limits.py").read_text()))
    assert words >= {"count_failed"} and {"daily_limit", "command_limit"} | words <= set(pick.PASSED)
