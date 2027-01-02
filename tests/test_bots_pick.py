import json
import shutil
import subprocess
import sys

import pytest
from test_bots_limits import OWNER, ROOT, STRANGER, a_step, an_issue, github, when  # noqa: F401

sys.path[:0] = [str(ROOT / "scripts/bots"), str(ROOT / "scripts/review")]

import checks  # noqa: E402
import pick  # noqa: E402
import steps  # noqa: E402
from github_api import Unavailable  # noqa: E402
from status import GITHUB_ACTIONS, write_marker  # noqa: E402

HEAD = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
NASTY = "$(id) `id`\n::error::SECRET-TITLE\n::set-output name=task::fix"
VARIABLES = ("UPKEEP", *(f"UPKEEP_{bot.upper()}" for bot in steps.BOTS))


@pytest.fixture
def start(github, tmp_path, monkeypatch, capfd):  # noqa: F811
    for name, events in checks.EVENTS.items():
        for event in events:
            github.answer(f"actions_workflows_{name}_runs_{event}", [{"total_count": 0, "workflow_runs": []}])

    def start(event="workflow_dispatch", task="", number="", **variables):
        for name in VARIABLES:
            monkeypatch.setenv(name, variables.get(name, ""))
        files = {"GITHUB_OUTPUT": tmp_path / "output", "GITHUB_STEP_SUMMARY": tmp_path / "summary"}
        for name, path in files.items():
            path.write_text("")
            monkeypatch.setenv(name, str(path))
        for name, value in {"GITHUB_EVENT_NAME": event, "TASK": task, "NUMBER": number}.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setattr(sys, "argv", ["pick.py", "--out", str(tmp_path / "step"), "--data", str(tmp_path / "task")])
        for name in ("step", "task"):
            shutil.rmtree(tmp_path / name, ignore_errors=True)
        code = pick.main()
        step = tmp_path / "step/step.json"
        done = {"code": code, "summary": files["GITHUB_STEP_SUMMARY"].read_text(), "log": "".join(capfd.readouterr())}
        done["output"] = dict(line.split("=", 1) for line in files["GITHUB_OUTPUT"].read_text().splitlines())
        return done | {"step": json.loads(step.read_text()) if step.exists() else None, "data": tmp_path / "task"}

    return start


def comment(number, body, hours=1, user=OWNER, issue=12):
    url = f"https://api.github.com/repos/owner/repo/issues/{issue}"
    return {"id": number, "body": body, "created_at": when(hours), "user": {"id": user}, "issue_url": url}


def candidate(**fields):
    known = {"bot": "triage", "task": "triage", "cause": "automatic", "claude": True, "item": 5, "state": "issue-5", "reason": "command"}
    return pick.Candidate(**{"data": lambda: {"issue.json": {"title": NASTY}}} | known | fields)


@pytest.fixture
def offer(monkeypatch):
    return lambda *found: monkeypatch.setattr(pick, "SOURCES", {"made-up steps": lambda context: iter(found)})


ON = {name: "on" for name in VARIABLES}


@pytest.mark.parametrize("value", ["", "off", "ON", " on", "true", "dry_run"])
def test_off_makes_no_calls(start, github, value):  # noqa: F811
    done = start("schedule", UPKEEP=value, UPKEEP_TRIAGE="on")
    assert done["code"] == 0 and "Upkeep: off" in done["summary"] and done["step"] is None
    assert done["output"] == {"mode": "off", "commit": HEAD} and not github.calls()


@pytest.mark.parametrize(
    ("every", "own", "mode"),
    [
        ("on", "on", "on"),
        ("on", "dry-run", "dry-run"),
        ("dry-run", "on", "dry-run"),
        ("off", "on", "off"),
        ("on", "", "off"),
        ("on", "yes", "off"),
    ],
)
def test_the_stricter_variable_counts(every, own, mode):
    modes = pick.read_modes({"UPKEEP": every, "UPKEEP_FIX": own})
    assert modes["fix"] == mode and modes["checks"] == "off" and set(modes) == {None, *steps.BOTS}


def test_a_dry_run_names_every_command_and_the_count(start, github):  # noqa: F811
    comments = [comment(3, "/bot stop"), comment(1, "/bot fix please\r\nmore", 5), comment(2, "/bot triage", 3), comment(4, "/bot dance")]
    github.answer("issues_comments", [comments[:2], comments[2:]])
    done = start("schedule", UPKEEP="dry-run")
    assert done["code"] == 0 and done["step"] is None and done["output"] == {"mode": "dry-run", "commit": HEAD}
    assert "nothing to do" in done["summary"] and "0 of 10" in done["summary"]
    link = "[#12](https://github.com/owner/repo/issues/12#issuecomment-{})"
    assert [line for line in done["summary"].splitlines() if "Passed over" in line] == [
        f"- **Passed over:** `/bot fix` on {link.format(1)}: it isn't available yet",
        f"- **Passed over:** `/bot triage` on {link.format(2)}: its bot is off",
        f"- **Passed over:** `/bot stop` on {link.format(3)}: a dry run works only when it is started by hand",
        f"- **Passed over:** A `/bot` command on {link.format(4)}: there is no such command",
    ]


@pytest.mark.parametrize(
    "ignored",
    [
        comment(1, "/bot fix", user=STRANGER),
        comment(1, "/bot fix", 25),
        comment(1, "try /bot fix"),
        comment(1, " /bot fix"),
        comment(1, "/bottle"),
        comment(1, None),
    ]
    + [comment(1, "/bot fix") | {"user": None}],
)
def test_other_comments_arent_commands(start, github, ignored):  # noqa: F811
    github.answer("issues_comments", [[ignored]])
    done = start(UPKEEP="on")
    assert done["code"] == 0 and "Passed over" not in done["summary"]


def test_an_available_command_is_chosen_oldest_first(start, github, monkeypatch):  # noqa: F811
    github.answer("issues_comments", [[comment(7, "/bot stop", 1), comment(6, "/bot stop", 2, issue=9), comment(5, "/bot triage", 3)]])
    done = start("issue_comment", UPKEEP="on")
    assert done["step"] == {
        **{"version": 1, "mode": "on", "bot": None, "task": "stop", "cause": "command", "claude": False, "item": 9},
        **{"state": "command-6", "commit": HEAD, "command": {"id": 6, "time": when(2)}, "reason": "command"},
    }
    assert "`/bot triage`" in done["summary"] and "its bot is off" in done["summary"]
    assert done["output"] == {"mode": "on", "commit": HEAD, "task": "stop", "item": "9"}


def status_comment(number, last, user=GITHUB_ACTIONS, before="", result="stopped"):
    marker = write_marker({"version": 1, "kind": "status", "command": last and {"id": last, "time": when(2)}, "result": result})
    return {"id": number, "user": {"id": user}, "body": f"{before}{marker}\nText"}


@pytest.mark.parametrize("result", ["stopped", "failed", "held_back", "done", "started"])
def test_an_answered_command_isnt_handled_again(start, github, result):  # noqa: F811
    github.answer("issues_comments", [[comment(5, "/bot stop", 2), comment(6, "/bot fix", 1), comment(4, "/bot stop", 2, issue=9)]])
    github.answer("issues_12_comments", [[status_comment(7, 6, result=result)]])
    done = start(UPKEEP="on")
    assert done["step"]["item"] == 9 and "#12" not in done["summary"]
    github.answer("issues_comments", [[comment(5, "/bot stop", 3), comment(6, "/bot dance", 2)]])
    done = start(UPKEEP="on")
    assert done["code"] == 0 and done["step"] is None and "Passed over" not in done["summary"]
    github.answer("issues_comments", [[comment(5, "/bot stop", 2), comment(8, "/bot stop", 1)]])
    assert start(UPKEEP="on")["step"]["command"]["id"] == 8


@pytest.mark.parametrize(
    "copied",
    [
        status_comment(7, 6, user=STRANGER),
        status_comment(7, 6, user=OWNER),
        status_comment(7, 6, before="Hello\n"),
        status_comment(7, 6, before=" "),
        status_comment(7, 6) | {"user": None},
        status_comment(7, 6) | {"body": None},
    ],
)
def test_a_copied_marker_changes_nothing(start, github, copied):  # noqa: F811
    github.answer("issues_comments", [[comment(6, "/bot stop")]])
    github.answer("issues_12_comments", [[copied]])
    assert start(UPKEEP="on")["step"]["command"]["id"] == 6


@pytest.mark.parametrize("labels", [[{"name": "bug"}, {"name": "no-bots"}], [{"name": "No-Bots"}]])
def test_the_label_keeps_every_command_but_stop_away(start, github, monkeypatch, labels):  # noqa: F811
    github.answer("issues_12", an_issue(12, labels=labels))
    github.answer("issues_comments", [[comment(5, "/bot triage", 3), comment(6, "/bot fix", 2)]])
    done = start(**ON)
    assert done["code"] == 0 and done["step"] is None and done["summary"].count(pick.PASSED["no_bots"]) == 2
    github.answer("issues_comments", [[comment(7, "/bot stop", 1)]])
    assert start(**ON)["step"]["task"] == "stop"
    github.answer("issues_12", an_issue(12, labels=[{"name": "no-bots-please"}]))
    github.answer("issues_comments", [[comment(5, "/bot triage", 3)]])
    assert start(**ON)["step"]["task"] == "triage"


@pytest.mark.parametrize("conclusion", ["failure", "cancelled"])
@pytest.mark.parametrize(("earlier", "chosen"), [(1, True), (2, True), (3, False)])
def test_an_unanswered_stop_is_tried_again_but_not_forever(start, github, conclusion, earlier, chosen):  # noqa: F811
    old = a_step(bot=None, task="stop", cause="command", claude=False, item=12, state="command-1")
    for _ in range(earlier):
        github.run("skipped", old, conclusion=conclusion)
    github.run("skipped", old | {"state": "command-0"})
    github.answer("issues_comments", [[comment(1, "/bot stop", 3), comment(2, "/bot stop", 2, issue=9)]])
    done = start("schedule", UPKEEP="on")
    assert done["code"] == 0 and done["step"]["command"]["id"] == (1 if chosen else 2)
    assert (pick.PASSED["stop_tried"] in done["summary"]) != chosen


@pytest.mark.parametrize("name", ["issues_12_comments", "issues_12"])
def test_a_newer_command_doesnt_swallow_one_that_couldnt_be_read(start, github, monkeypatch, name):  # noqa: F811
    reader = {"issues_12_comments": "read_status", "issues_12": "read_issue"}[name]
    real, calls = getattr(pick, reader), []

    def once(number):
        calls.append(number)
        if len(calls) == 1:
            raise Unavailable
        return real(number)

    monkeypatch.setattr(pick, reader, once)
    first = "/bot stop" if reader == "read_status" else "/bot triage"
    github.answer("issues_comments", [[comment(5, first, 3), comment(6, "/bot triage", 2)]])
    done = start(**ON)
    assert done["code"] == 1 and done["step"] is None and done["summary"].count(pick.PASSED["unreadable"]) == 2
    calls.clear()
    github.answer("issues_comments", [[comment(5, first, 3), comment(6, "/bot triage", 2), comment(7, "/bot stop", 1)]])
    assert start(**ON)["step"]["command"]["id"] == 7


def at_the_limit(github):  # noqa: F811
    fill_up(github)
    fill_up(github, 30, "command")


def in_a_pause(github):  # noqa: F811
    github.run("failure", a_step(), "sign_in")


def without_a_history(github):  # noqa: F811
    for path in github.folder.glob("actions_workflows_*"):
        path.unlink()


@pytest.mark.parametrize("trouble", [at_the_limit, in_a_pause, without_a_history])
def test_stop_works_whenever_the_bots_are_on(start, github, trouble):  # noqa: F811
    trouble(github)
    github.answer("issues_comments", [[comment(1, "/bot stop")]])
    done = start("issue_comment", UPKEEP="on")
    assert done["code"] == 0 and done["step"]["task"] == "stop" and done["step"]["claude"] is False


@pytest.mark.parametrize("answer", [b"oops", b"[[{}]]", b'[[{"id": 1, "user": 5}]]', b""])
def test_a_status_that_cant_be_read_holds_up_only_its_own_command(start, github, answer):  # noqa: F811
    github.answer("issues_comments", [[comment(1, "/bot stop", 3), comment(2, "/bot stop", 2, issue=9)]])
    github.answer("issues_12_comments", answer)
    done = start(**ON)
    assert done["code"] == 0 and done["step"]["item"] == 9 and pick.PASSED["unreadable"] in done["summary"]
    github.answer("issues_comments", [[comment(1, "/bot stop", 3)]])
    done = start(**ON)
    assert done["code"] == 1 and done["step"] is None and "the maintainer's commands" in done["summary"]


@pytest.mark.parametrize(
    "answer",
    [b"oops", b"[]", b"{}", b'{"number": 12, "labels": null}', b'{"number": 12, "labels": ["no-bots"]}', b'{"number": 13, "labels": []}'],
)
def test_labels_that_cant_be_read_start_nothing(start, github, monkeypatch, answer):  # noqa: F811
    github.answer("issues_comments", [[comment(1, "/bot triage")]])
    github.answer("issues_12", answer)
    done = start(**ON)
    assert done["code"] == 1 and done["step"] is None and pick.PASSED["unreadable"] in done["summary"]


def test_the_next_step_is_named(start, offer):
    offer(candidate())
    done = start(UPKEEP="dry-run", UPKEEP_TRIAGE="on")
    assert "next step" in done["summary"] and "`triage` on [#5]" in done["summary"] and "0 of 10" in done["summary"]
    assert steps.REASONS["command"] in done["summary"]
    assert done["step"]["mode"] == done["output"]["mode"] == "dry-run" and done["step"]["commit"] == HEAD


@pytest.mark.parametrize("event", ["schedule", "issue_comment"])
def test_a_dry_run_works_only_by_hand(start, offer, event):
    offer(candidate())
    done = start(event, UPKEEP="on", UPKEEP_TRIAGE="dry-run")
    assert done["step"] is None and pick.PASSED["dry_run"] in done["summary"]


def test_an_unavailable_fix_doesnt_hold_up_other_work(start, github, monkeypatch):  # noqa: F811
    github.answer("issues_comments", [[comment(1, "/bot fix")]])
    monkeypatch.setattr(pick, "SOURCES", pick.SOURCES | {"made-up steps": lambda context: [candidate()]})
    done = start(**ON)
    assert done["step"]["item"] == 5 and "`/bot fix`" in done["summary"] and pick.PASSED["not_available"] in done["summary"]


def fill_up(github, runs=10, cause="manual"):  # noqa: F811
    for number in range(runs):
        github.run(step=a_step(bot="checks", task="checks", cause=cause, state=f"x-{number}"))


def test_a_command_works_when_the_other_runs_are_used_up(start, github):  # noqa: F811
    fill_up(github)
    github.answer("issues_comments", [[comment(1, "/bot triage")]])
    done = start("issue_comment", **ON)
    assert done["step"]["task"] == "triage" and done["step"]["cause"] == "command" and done["step"]["claude"] is True
    assert "- **Claude runs in the last 24 hours, without those by command:** 10 of 10\n" in done["summary"]
    assert "- **Claude runs by command in the last 24 hours:** 0 of 30\n" in done["summary"]
    assert "In both counts" not in done["summary"]


def test_other_steps_work_when_the_commands_are_used_up(start, github, offer):  # noqa: F811
    fill_up(github, 30, "command")
    offer(candidate(cause="command", state="command-9", command={"id": 9, "time": when(1)}))
    done = start("schedule", **ON)
    assert done["step"]["task"] == "held-back" and pick.PASSED["command_limit"] in done["summary"]
    offer(candidate())
    done = start("schedule", **ON)
    assert done["step"]["task"] == "triage" and "0 of 10" in done["summary"] and "30 of 30" in done["summary"]


def test_a_run_that_counts_towards_both_limits_is_explained(start, github, offer):  # noqa: F811
    github.run("missing", status="in_progress", jobs=[])
    fill_up(github, 2, "command")
    offer(candidate())
    done = start("schedule", **ON)
    assert "1 of 10" in done["summary"] and "3 of 30" in done["summary"]
    assert "- **In both counts:** 1, because it isn't known whether a command started it\n" in done["summary"]


@pytest.mark.parametrize(
    ("first", "earlier", "why"),
    [
        ({"blocked": "nothing_to_do"}, None, "nothing_to_do"),
        ({}, fill_up, "daily_limit"),
        ({}, lambda made_up: made_up.run(step=a_step()), "tried"),
        ({}, lambda made_up: made_up.run("failure", a_step(), "sign_in"), "all_paused"),
        ({"bot": "merge", "claude": False, "data": lambda: (_ for _ in ()).throw(Unavailable())}, None, "unreadable"),
    ],
)
def test_the_next_candidate_gets_its_turn(start, github, offer, first, earlier, why):  # noqa: F811
    if earlier:
        earlier(github)
    offer(candidate(**first), candidate(task="rerun", bot="checks", claude=False, item=8, state="run-8", data=dict))
    done = start("schedule", **ON)
    assert done["code"] == 0 and done["step"]["task"] == "rerun" and pick.PASSED[why] in done["summary"]
    assert "[run 8]" in done["summary"] and not done["data"].exists()


@pytest.mark.parametrize("change", [{"state": "commit-2"}, {"item": 6}, {"cause": "command", "state": "command-9"}])
def test_something_new_makes_it_a_candidate_again(start, github, offer, change):  # noqa: F811
    github.run(step=a_step())
    offer(candidate(), candidate(**change))
    done = start("schedule", **ON)
    assert {name: done["step"][name] for name in change} == change and pick.PASSED["tried"] in done["summary"]


def test_an_unreadable_file_is_named(start, github, offer):  # noqa: F811
    number = github.run(files={"step": ("step.json", "oops")})
    offer(candidate())
    done = start("schedule", **ON)
    assert (
        done["step"]["item"] == 5
        and f"`step.json` of run {number}, {pick.UNREADABLE['step.json']}" in done["summary"]
        and "1 of 10" in done["summary"]
        and "1 of 30" in done["summary"]
    )


def test_a_failed_count_is_red_and_starts_nothing(start, github, offer):  # noqa: F811
    (github.folder / "actions_workflows_upkeep.yml_runs_schedule").unlink()
    offer(candidate())
    done = start("schedule", **ON)
    assert done["code"] == 1 and done["step"] is None and "the count failed" in done["summary"]
    assert "the limits of 10, and of 30 by command, count as reached" in done["summary"] and "0 of " not in done["summary"]
    assert "SECRET-ERROR" not in done["log"]


@pytest.mark.parametrize("answer", [b"oops", b"[[{}]]", b'[{"message": "SECRET-ERROR"}]'])
def test_commands_that_cant_be_read_are_a_problem(start, github, monkeypatch, answer):  # noqa: F811
    github.answer("issues_comments", answer)
    done = start(**ON)
    assert done["code"] == 1 and "the maintainer's commands" in done["summary"] and "SECRET-ERROR" not in done["log"] + done["summary"]
    monkeypatch.setattr(pick, "SOURCES", pick.SOURCES | {"made-up steps": lambda context: [candidate()]})
    done = start(**ON)
    assert done["code"] == 0 and done["step"]["item"] == 5 and "the maintainer's commands" in done["summary"]


def test_a_manual_task_looks_only_at_that_kind(start, github, offer, monkeypatch):  # noqa: F811
    github.run(step=a_step(item=7, state="issue-7"))
    offer(candidate())
    monkeypatch.setattr(
        pick,
        "TASKS",
        {"triage": lambda context, number: [candidate(item=number, state=f"issue-{number}", cause="manual", reason="manual")]},
    )
    done = start(task="triage", number="7", **ON)
    assert done["step"]["item"] == 7 and done["step"]["cause"] == "manual"


@pytest.mark.parametrize(("task", "number"), [("made-up", ""), ("", "7"), ("known", "$(id)"), ("known", "-1"), ("known", "٣")])
def test_a_wrong_start_by_hand_is_refused(start, github, monkeypatch, task, number):  # noqa: F811
    monkeypatch.setattr(pick, "TASKS", {"known": lambda context, number: []})
    done = start(task=task, number=number, UPKEEP="dry-run")
    assert done["code"] == 1 and "stopped" in done["summary"] and not done["output"] and not github.calls()


def test_hostile_text_stays_in_the_data_files(start, github, monkeypatch):  # noqa: F811
    github.answer("issues_comments", [[comment(1, f"/bot fix {NASTY}"), comment(2, f"/bot {NASTY}"), comment(3, NASTY, user=STRANGER)]])
    monkeypatch.setattr(pick, "SOURCES", pick.SOURCES | {"made-up steps": lambda context: [candidate()]})
    done = start(**ON)
    seen = done["log"] + done["summary"] + json.dumps([done["output"], done["step"]])
    assert not any(part in seen for part in ("$(", "`id`", "SECRET", "::"))
    assert done["output"] == {"mode": "on", "commit": HEAD, "task": "triage", "item": "5"}
    (file,) = done["data"].iterdir()
    assert json.loads(file.read_text()) == {"title": NASTY} and "\n::" not in file.read_text()


def crash(*_):
    raise RuntimeError(NASTY)


def leave(*_):
    raise SystemExit(NASTY)


BROKEN = [
    {"data": dict},
    {"data": crash},
    {"data": leave},
    {"data": lambda: {"../x.json": 1}},
    {"data": lambda: {"x.json": {1, 2}}},
    {"state": NASTY},
    {"task": NASTY},
    {"reason": "made-up"},
    {"blocked": "made-up"},
    {"blocked": "nothing_to_do", "item": NASTY},
    {"bot": "other"},
    {"extra": {"made-up": 1}},
    {"extra": {"mode": "on"}},
]


def is_hidden(done):
    seen = done["log"] + done["summary"] + json.dumps([done["output"], done["step"]])
    return not any(part in seen for part in ("$(", "`id`", "SECRET", "::set-output"))


@pytest.mark.parametrize("change", BROKEN)
def test_a_broken_candidate_is_named_and_the_next_one_runs(start, offer, change):
    offer(candidate(**{"item": 7} | change), candidate())
    done = start("schedule", **ON)
    assert done["code"] == 0 and done["step"]["item"] == 5 and is_hidden(done)
    assert done["output"] == {"mode": "on", "commit": HEAD, "task": "triage", "item": "5", "broken": "1"}
    number = "" if change.get("item") else ", number 7"
    assert f"- **Broken:** One step from made-up steps{number}: our code can't handle it" in done["summary"]
    assert "::warning::Something broken was passed over: " in done["log"]


@pytest.mark.parametrize("found", [None, "text", candidate(state=NASTY)])
def test_only_something_broken_is_red(start, offer, found):
    offer(found)
    done = start("schedule", **ON)
    assert done["code"] == 1 and done["step"] is None and is_hidden(done) and not done["data"].exists()
    assert done["output"] == {"mode": "on", "commit": HEAD, "broken": "1"} and "One step from made-up steps" in done["summary"]


@pytest.mark.parametrize("stop", [crash, leave])
def test_a_broken_source_doesnt_hold_up_the_next(start, github, monkeypatch, stop):  # noqa: F811
    def half(context):
        yield candidate(blocked="nothing_to_do", item=8)
        stop()

    monkeypatch.setattr(pick, "SOURCES", {"first steps": stop, "half the steps": half, "last steps": lambda context: [candidate()]})
    done = start("schedule", **ON)
    assert done["code"] == 0 and done["step"]["item"] == 5 and done["output"]["broken"] == "2" and is_hidden(done)
    assert "The search for first steps stopped" in done["summary"] and "The search for half the steps stopped" in done["summary"]
    assert "[#8]" in done["summary"]


@pytest.mark.parametrize("stop", [crash, leave])
def test_a_crash_is_explained_without_its_text(start, github, monkeypatch, stop):  # noqa: F811
    monkeypatch.setattr(pick, "read_history", stop)
    done = start(**ON)
    assert done["code"] == 1 and done["step"] is None and not done["output"] and is_hidden(done)
    assert "Upkeep: stopped" in done["summary"] and "Error at test_bots_pick.py:" in done["summary"].replace("SystemExit", "Error")
    assert "::error::pick stopped with " in done["log"]


@pytest.mark.parametrize("answer", ["main", "abc123", "A" * 40, ""])
def test_a_commit_in_a_wrong_format_is_refused(start, github, answer):  # noqa: F811
    git = github.folder / "git"
    git.write_text(f"#!/bin/sh\necho '{answer}'\n")
    git.chmod(0o755)
    done = start(**ON)
    assert done["code"] == 1 and "stopped" in done["summary"] and not done["output"] and not github.calls()


def test_a_source_sees_the_history(start, github, monkeypatch):  # noqa: F811
    github.run(step=a_step())
    seen = []
    monkeypatch.setattr(pick, "SOURCES", {"made-up steps": lambda context: seen.append(context.history) or []})
    start(**ON)
    assert len(seen[0].claude_runs()) == 1 and seen[0].tried(a_step())


def test_a_later_field_may_be_missing_but_not_wrong(start, offer, monkeypatch, tmp_path):
    monkeypatch.setitem(steps.OPTIONAL, "offered", lambda value: type(value) is list)
    assert steps.check_step(a_step()) and steps.check_step(a_step(offered=[1]))
    with pytest.raises(ValueError):
        steps.check_step(a_step(offered="1"))
    offer(candidate(extra={"offered": "1"}, item=7), candidate(extra={"offered": [1]}))
    done = start(**ON)
    assert done["step"]["offered"] == [1] and done["step"]["item"] == 5


def test_an_unknown_field_isnt_written(tmp_path):
    with pytest.raises(ValueError):
        steps.write_step(tmp_path / "step.json", a_step(later_field=1))
    assert not (tmp_path / "step.json").exists()
    steps.write_step(tmp_path / "step.json", a_step())
    assert steps.check_step(json.loads((tmp_path / "step.json").read_text())) == a_step()


@pytest.mark.parametrize(
    "change",
    [{"version": 2}, {"version": True}, {"mode": "off"}, {"bot": "other"}, {"cause": "x"}, {"claude": 1}, {"item": 0}, {"commit": "main"}]
    + [{"task": "a\nb"}, {"state": NASTY}, {"command": {"id": 1}}, {"command": {"id": 1, "time": "now"}}, {"mode": []}],
)
def test_the_format_of_a_step(change):
    assert steps.check_step(a_step(later_field=1))
    with pytest.raises(ValueError):
        steps.check_step(a_step(**change))
    with pytest.raises(ValueError):
        steps.check_step({name: value for name, value in a_step().items() if name not in change})
