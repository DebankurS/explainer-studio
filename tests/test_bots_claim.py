import json
import os
import subprocess
import sys

import pytest
from test_bots_limits import COMMIT, OWNER, ROOT, STRANGER, a_step, github, when  # noqa: F401

sys.path[:0] = [str(ROOT / "scripts/bots"), str(ROOT / "scripts/review")]

import claim  # noqa: E402
import status  # noqa: E402

MARKER = {"version": 1, "kind": "status", "command": {"id": 6, "time": when(3)}, "result": "done"}
LABELS = "repos/owner/repo/issues/12/labels"
COMMENTS = "repos/owner/repo/issues/12/comments"
NO_BOTS = [{"id": 1, "name": "bug"}, {"id": 2, "name": "no-bots"}]


def stop(**fields):
    step = {"bot": None, "task": "stop", "cause": "command", "claude": False, "item": 12, "state": "command-7"}
    return a_step(**step | {"command": {"id": 7, "time": when(1)}} | fields)


def bot_comment(number, marker, text="Old text", user=status.GITHUB_ACTIONS):
    line = marker if type(marker) is str else status.write_marker(marker)
    return {"id": number, "user": {"id": user}, "body": f"{line}\n{text}"}


@pytest.fixture
def run(github, tmp_path, monkeypatch, capfd):  # noqa: F811
    github.answer("POST_issues_12_labels", NO_BOTS)
    github.answer("POST_issues_12_comments", {"id": 50})
    for number in (40, 41, 42):
        github.answer(f"PATCH_issues_comments_{number}", {"id": number})

    def run(step):
        path, summary = tmp_path / "step.json", tmp_path / "summary"
        path.write_text(step if type(step) is str else json.dumps(step))
        summary.write_text("")
        monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
        monkeypatch.setattr(sys, "argv", ["claim.py", "--step", str(path)])
        code = claim.main()
        return {"code": code, "summary": summary.read_text(), "log": "".join(capfd.readouterr())}

    return run


def posted(write):
    return status.read_marker(write[2]["body"])


def test_stop_adds_the_label_and_answers(run, github):  # noqa: F811
    done = run(stop())
    label, answer = github.writes()
    assert done["code"] == 0 and "`no-bots`" in done["summary"]
    assert label == ["POST", LABELS, {"labels": ["no-bots"]}] and answer[:2] == ["POST", COMMENTS]
    assert posted(answer) == {"version": 1, "kind": "status", "command": stop()["command"], "result": "stopped"}
    assert "https://github.com/owner/repo/issues/12#issuecomment-7" in answer[2]["body"]


def test_the_one_status_comment_is_changed_in_place(run, github):  # noqa: F811
    old = MARKER | {"offered": ["<!--", "-->"], "later": {"a": 1}}
    comments = [bot_comment(39, old, user=STRANGER), bot_comment(40, old), bot_comment(41, "<!-- pr-review -->")]
    github.answer("issues_12_comments", [comments[:2], comments[2:]])
    assert run(stop())["code"] == 0
    _, answer = github.writes()
    assert answer[:2] == ["PATCH", "repos/owner/repo/issues/comments/40"] and "Old text" not in answer[2]["body"]
    assert posted(answer) == old | {"command": stop()["command"], "result": "stopped"}


def test_with_two_status_comments_the_newest_answer_counts(run, github):  # noqa: F811
    older = MARKER | {"command": {"id": 5, "time": when(4)}}
    github.answer("issues_12_comments", [[bot_comment(40, older), bot_comment(41, MARKER), bot_comment(42, "<!-- upkeep {} -->")]])
    assert status.read_status(12).comment == 41
    github.answer("issues_12_comments", [[bot_comment(42, MARKER), bot_comment(41, MARKER)]])
    assert status.read_status(12).comment == 41


def test_a_damaged_status_comment_is_repaired(run, github):  # noqa: F811
    github.answer("issues_12_comments", [[bot_comment(40, "<!-- upkeep {oops} -->")]])
    assert run(stop())["code"] == 0
    assert github.writes()[1][1].endswith("/comments/40") and posted(github.writes()[1])["command"]["id"] == 7


@pytest.mark.parametrize("last", [7, 8])
def test_an_answered_command_changes_nothing(run, github, last):  # noqa: F811
    github.answer("issues_12_comments", [[bot_comment(40, MARKER | {"command": {"id": last, "time": when(1)}}), bot_comment(41, MARKER)]])
    done = run(stop())
    assert done["code"] == 1 and "already answered" in done["summary"] and not github.writes()


@pytest.mark.parametrize("answer", [b"oops", b"{}", b"[]", b'[{"name": "bug"}]', None])
def test_a_label_that_isnt_confirmed_is_said_in_the_comment(run, github, answer):  # noqa: F811
    if answer is None:
        (github.folder / "POST_issues_12_labels").unlink()
    else:
        github.answer("POST_issues_12_labels", answer)
    done = run(stop())
    _, comment = github.writes()
    assert done["code"] == 1 and "didn't confirm" in done["summary"] and "SECRET-ERROR" not in done["log"] + done["summary"]
    assert posted(comment)["result"] == "failed" and posted(comment)["command"]["id"] == 7 and "didn't work" in comment[2]["body"]


def test_a_status_that_cant_be_read_changes_nothing(run, github):  # noqa: F811
    github.answer("issues_12_comments", b"oops")
    done = run(stop())
    assert done["code"] == 1 and "usable answer" in done["summary"] and not github.writes()


def test_a_comment_that_cant_be_written_is_red(run, github):  # noqa: F811
    (github.folder / "POST_issues_12_comments").unlink()
    done = run(stop())
    assert done["code"] == 1 and "partly recorded" in done["summary"] and "SECRET-ERROR" not in done["log"]


@pytest.mark.parametrize(
    "step",
    [
        stop(mode="dry-run"),
        stop(item=None),
        stop(command=None),
        stop(task="rerun"),
        stop(item="12; $(id)"),
        stop(commit="main"),
        "SECRET-TEXT",
        "[]",
    ],
)
def test_other_steps_change_nothing(run, github, step):  # noqa: F811
    done = run(step)
    assert done["code"] == 1 and "not recorded" in done["summary"] and not github.calls()
    assert "SECRET" not in done["log"] + done["summary"] and "$(" not in done["log"] + done["summary"]


def test_an_attempt_is_recorded_before_claude_starts(run, github):  # noqa: F811
    assert run(stop(bot="triage", task="triage", claude=True))["code"] == 0
    (answer,) = github.writes()
    assert posted(answer)["result"] == "started" and posted(answer)["command"]["id"] == 7
    assert "https://github.com/owner/repo/actions/runs/1000" in answer[2]["body"]


@pytest.mark.parametrize(("before", "kept"), [(None, None), (MARKER, MARKER["command"])])
def test_an_automatic_attempt_keeps_the_last_command(run, github, before, kept):  # noqa: F811
    github.answer("issues_12_comments", [[bot_comment(40, before)] if before else []])
    assert run(a_step(item=12))["code"] == 0
    assert posted(github.writes()[0])["command"] == kept


def test_a_stop_isnt_handled_twice(run, github, tmp_path, monkeypatch):  # noqa: F811
    import pick

    command = {"id": 7, "body": "/bot stop", "created_at": when(1), "user": {"id": OWNER}}
    github.answer("issues_comments", [[command | {"issue_url": "https://api.github.com/repos/owner/repo/issues/12"}]])
    context = pick.Context(pick.datetime.now(pick.UTC), "schedule", {None: "on"}, pick.History(pick.datetime.now(pick.UTC)))
    (found,) = pick.find_commands(context)
    assert run(found.step("on", COMMIT))["code"] == 0
    github.answer("issues_12_comments", [[{"id": 50, "user": {"id": status.GITHUB_ACTIONS}, "body": github.writes()[1][2]["body"]}]])
    assert list(pick.find_commands(context)) == []


def test_the_marker_cant_be_ended_early():
    marker = MARKER | {"text": "--> <script> --!>\n"}
    line = status.write_marker(marker)
    assert line.count("<") == line.count(">") == 1 and "\n" not in line and "\\u003e" in line and "\\u003cscript" in line
    assert status.read_marker(f"{line}\r\ntext") == marker


@pytest.mark.parametrize(
    "change",
    [{"version": 2}, {"version": True}, {"kind": "other"}, {"result": "x"}, {"result": []}, {"command": {"id": 1}}, {"command": 5}],
)
def test_a_wrong_marker_is_neither_written_nor_read(change):
    with pytest.raises(ValueError):
        status.write_marker(MARKER | change)
    assert status.read_marker(f"<!-- upkeep {json.dumps(MARKER | change)} -->") is None
    missing = {name: value for name, value in MARKER.items() if name not in change}
    assert status.read_marker(f"<!-- upkeep {json.dumps(missing)} -->") is None


@pytest.mark.parametrize("body", [None, "", "text\n{}", " {}", "{} text", "> {}", '<!-- upkeep {{"version": 1, "version": 1}} -->'])
def test_only_a_whole_first_line_is_a_marker(body):
    assert status.read_marker(body and body.replace("{}", status.write_marker(MARKER))) is None


def test_every_result_has_its_texts():
    assert set(claim.TEXTS) == set(claim.SUMMARIES) <= set(status.RESULTS)


def test_claim_runs_as_the_workflow_starts_it(run, github, tmp_path):  # noqa: F811
    import yaml

    job = yaml.safe_load((ROOT / ".github/workflows/upkeep.yml").read_text())["jobs"]["claim"]
    (tmp_path / "step").mkdir()
    (tmp_path / "step/step.json").write_text(json.dumps(stop()))
    env = os.environ | {"RUNNER_TEMP": str(tmp_path), "GITHUB_STEP_SUMMARY": str(tmp_path / "summary")}
    command = ["bash", "-eo", "pipefail", "-c", job["steps"][-1]["run"]]
    done = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert len(github.writes()) == 2 and "`no-bots`" in (tmp_path / "summary").read_text()
