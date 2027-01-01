import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from test_bots_claim import MOST_CALLS
from test_bots_limits import github  # noqa: F401
from test_bots_triage import MOST_CALLS as MOST_CALLS_IN_POST

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts/bots"), str(ROOT / "scripts/review")]

import pick  # noqa: E402
from github_api import SECONDS  # noqa: E402

TEXT = (ROOT / ".github/workflows/upkeep.yml").read_text()
FLOW = yaml.safe_load(TEXT)
JOBS = FLOW["jobs"]
COMMAND = "github.event.comment.user.id == github.repository_owner_id && startsWith(github.event.comment.body, '/bot')"
ISSUE = (
    "vars.UPKEEP == 'on' && vars.UPKEEP_TRIAGE == 'on' && "
    + "github.event.issue.user.id != github.repository_owner_id && github.event.issue.user.type != 'Bot'"
)
OURS = (
    "(github.event_name != 'issue_comment' && github.event_name != 'issues') || "
    f"(github.event_name == 'issue_comment' && {COMMAND}) || (github.event_name == 'issues' && {ISSUE})"
)
RIGHTS = {"pick": {"actions": "read", "contents": "read", "issues": "read", "pull-requests": "read"}, "report": {}}
RIGHTS["claim"] = {"contents": "read", "issues": "write", "pull-requests": "write"}
RIGHTS["post"] = {"contents": "read", "issues": "write"}
RIGHTS["ask"] = {"contents": "read"}
RIGHTS["rerun"] = {"actions": "write", "contents": "read"}
WRITERS = {"claim", "post", "rerun"}
REVIEW = yaml.safe_load((ROOT / ".github/workflows/pr-review.yml").read_text())


def scripts(job):
    return "\n".join(step.get("run", "") for step in JOBS[job]["steps"])


def uses(job, action):
    return [step for step in JOBS[job]["steps"] if step.get("uses", "").startswith(f"{action}@")]


def test_the_triggers():
    triggers = FLOW[True]
    assert set(triggers) == {"schedule", "issues", "issue_comment", "workflow_dispatch"}
    ((cron,),) = [[entry["cron"] for entry in triggers["schedule"]]]
    minute, rest = cron.split(" ", 1)
    assert 0 < int(minute) < 60 and rest == "*/3 * * *"
    assert triggers["issue_comment"] == {"types": ["created"]} and triggers["issues"] == {"types": ["opened"]}


def test_a_start_by_hand_offers_the_known_tasks():
    inputs = FLOW[True]["workflow_dispatch"]["inputs"]
    assert set(inputs) == {"task", "number"} and inputs["task"]["type"] == "choice"
    assert inputs["task"]["options"] == ["", *pick.TASKS] and inputs["task"]["default"] == ""
    assert not any(value.get("required") for value in inputs.values())


STARTS = [
    ("schedule", {}, True),
    ("workflow_dispatch", {}, True),
    ("issues", {"issue.user.id": 2}, True),
    ("issues", {"issue.user.id": 1}, False),
    ("issues", {"issue.user.id": 3, "issue.user.type": "Bot"}, False),
    ("issues", {"issue.user.id": 2, "UPKEEP": "off"}, False),
    ("issues", {"issue.user.id": 2, "UPKEEP_TRIAGE": "dry-run"}, False),
    ("issues", {"issue.user.id": 2, "UPKEEP_TRIAGE": ""}, False),
    ("issue_comment", {"comment.user.id": 1, "comment.body": "/bot stop", "UPKEEP_TRIAGE": ""}, True),
    ("issue_comment", {"comment.user.id": 1, "comment.body": "Thanks"}, False),
    ("issue_comment", {"comment.user.id": 2, "comment.body": "/bot triage"}, False),
    ("issue_comment", {"comment.user.id": 2, "comment.body": "/bot triage", "issue.user.id": 2}, False),
]


@pytest.mark.parametrize(("event", "facts", "starts"), STARTS)
def test_who_can_start_a_run(event, facts, starts):
    known = {"comment.user.id": None, "comment.body": "", "issue.user.id": None, "issue.user.type": "User"}
    known |= {"UPKEEP": "on", "UPKEEP_TRIAGE": "on"} | facts
    values = {f"vars.{name}" if name.isupper() else f"github.event.{name}": value for name, value in known.items()}
    values |= {"github.repository_owner_id": 1, "github.event_name": event}
    condition = re.sub(r"(?:github|vars)\.[\w.]+", lambda name: repr(values[name[0]]), JOBS["pick"]["if"])
    condition = re.sub(r"startsWith\(([^()]*), ([^()]*)\)", r"(\1).startswith(\2)", condition)
    assert eval(condition.replace("&&", "and").replace("||", "or")) is starts


def test_runs_wait_for_each_other_and_ignored_ones_dont():
    group = f"${{{{ ({OURS}) && 'upkeep' || format('upkeep-ignored-{{0}}', github.run_id) }}}}"
    assert FLOW["concurrency"] == {"group": group, "queue": "max", "cancel-in-progress": False}
    assert not any("concurrency" in job for job in JOBS.values())


def test_each_job_runs_exactly_when_it_should():
    assert JOBS["pick"]["if"] == OURS and JOBS["report"]["if"] == f"always() && ({OURS})"
    assert JOBS["claim"]["if"] == ("needs.pick.outputs.mode == 'on' && needs.pick.outputs.task != '' && needs.pick.outputs.task != 'rerun'")
    assert JOBS["rerun"]["if"] == "needs.pick.outputs.mode == 'on' && needs.pick.outputs.task == 'rerun'"
    for name, job in JOBS.items():
        assert name in ("pick", "report") or "pick" in job["needs"]
        if name in ("ask", "post"):
            assert job["if"] == (
                "!cancelled() && needs.pick.result == 'success' && "
                "(needs.pick.outputs.task == 'triage' || needs.pick.outputs.task == 'checks' || needs.pick.outputs.task == 'docs') && "
                "(needs.pick.outputs.mode == 'dry-run' || needs.claim.outputs.started == 'true')"
            )
        if name not in ("pick", "claim", "rerun", "report"):
            assert "claim" in job["needs"] and "needs.claim.outputs.started == 'true'" in job["if"], name


def test_a_failing_step_fails_its_job_and_no_step_is_left_out():
    assert FLOW["defaults"] == {"run": {"shell": "bash"}}
    may_fail, conditions = [], []
    for name, job in JOBS.items():
        assert not {"continue-on-error", "defaults"} & set(job), name
        assert not any("shell" in step for step in job["steps"]), name
        may_fail += [(name, step["with"]["name"]) for step in job["steps"] if "continue-on-error" in step]
        conditions += [(name, step.get("name") or step["with"]["name"]) for step in job["steps"] if "if" in step]
    assert may_fail == [("post", "answer")]
    refusals = [(name, "Refuse a re-run") for name in JOBS]
    assert sorted(conditions) == sorted([*refusals, ("pick", "step"), ("pick", "task"), ("ask", "answer")])


def test_no_job_has_both_a_secret_and_write_access():
    assert FLOW["permissions"] == {}
    assert {name: job["permissions"] for name, job in JOBS.items()} == RIGHTS
    assert {name for name, job in JOBS.items() if "write" in job["permissions"].values()} == WRITERS
    with_secrets = {name for name, job in JOBS.items() if "environment" in job or re.search(r"\bsecrets\b", json.dumps(job))}
    assert with_secrets == {"ask"} and not with_secrets & WRITERS
    assert JOBS["ask"]["environment"] == "claude-token" and len(re.findall(r"\bsecrets\b", TEXT)) == 1


def test_ask_has_no_github_token_and_runs_only_claude_and_our_script():
    text = json.dumps(JOBS["ask"])
    assert "github.token" not in text and "GH_TOKEN" not in text and "GITHUB_TOKEN" not in text
    _, install, ask = [step for step in JOBS["ask"]["steps"] if "run" in step]
    assert ask["env"] == {
        "CLAUDE_CODE_OAUTH_TOKEN": "${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}",
        "TASK": "${{ needs.pick.outputs.task }}",
        "COMMIT": "${{ needs.pick.outputs.commit }}",
    }
    assert ask["run"] == (
        'PATH="$RUNNER_TEMP/bin:$PATH" python3 scripts/bots/ask.py --task "$TASK" --commit "$COMMIT" \\\n'
        '  --data "$RUNNER_TEMP/task" --out "$RUNNER_TEMP/answer"\n'
    )
    (reviewers,) = [step for step in REVIEW["jobs"]["review"]["steps"] if step.get("name") == "Install Claude Code"]
    assert install == reviewers
    (checkout,) = uses("ask", "actions/checkout")
    assert checkout["with"]["fetch-depth"] == 0


def test_the_bots_use_the_reviewers_claude_code():
    names = ("CLAUDE_VERSION", "CLAUDE_SHA256")
    assert FLOW["env"] == {name: REVIEW["env"][name] for name in names}
    text = (ROOT / "docs/PR_REVIEW.md").read_text()
    (line,) = [line for line in text.splitlines() if "**Updating Claude Code:**" in line]
    assert all(name in line for name in (*names, "pr-review.yml", "upkeep.yml"))


def test_ask_gets_the_data_and_post_doesnt():
    def downloads(job):
        return {step["with"]["name"]: step for step in uses(job, "actions/download-artifact")}

    assert set(downloads("ask")) == {"task"} and set(downloads("post")) == {"step", "answer"}
    assert downloads("post")["answer"]["continue-on-error"] is True and "continue-on-error" not in downloads("post")["step"]
    (upload,) = uses("ask", "actions/upload-artifact")
    path = "${{ runner.temp }}/answer"
    assert upload["if"] == "always()"
    assert upload["with"] == {"name": "answer", "path": path, "if-no-files-found": "ignore", "retention-days": 1}


def test_post_runs_our_script_and_has_time_for_every_call():
    last = JOBS["post"]["steps"][-1]
    assert last["env"] == {"GH_TOKEN": "${{ github.token }}", "ISSUE": "${{ needs.claim.outputs.issue }}"}
    assert last["run"] == (
        'python3 scripts/bots/post.py --step "$RUNNER_TEMP/step/step.json" --answer "$RUNNER_TEMP/answer" --issue "$ISSUE"'
    )
    assert (MOST_CALLS_IN_POST * SECONDS + 120) / 60 <= JOBS["post"]["timeout-minutes"]


def test_claude_has_time_to_reach_its_own_limit():
    tasks = json.loads((ROOT / "scripts/bots/settings.json").read_text())["tasks"]
    assert max(tasks[name]["minutes"] for name in ("triage", "checks", "docs")) + 5 <= JOBS["ask"]["timeout-minutes"]


def test_rerun_gets_only_a_run_number_and_has_time_for_every_call():
    steps = JOBS["rerun"]["steps"]
    assert [step.get("uses", "").split("@")[0] for step in steps] == ["", "actions/checkout", ""]
    assert steps[-1]["env"] == {"GH_TOKEN": "${{ github.token }}", "RUN": "${{ needs.pick.outputs.item }}"}
    assert steps[-1]["run"] == 'python3 scripts/bots/rerun.py --run "$RUN"' and (2 * SECONDS + 120) / 60 <= JOBS["rerun"]["timeout-minutes"]


def test_the_token_reaches_only_our_scripts():
    holders = {name: [step["run"] for step in job["steps"] if "github.token" in json.dumps(step)] for name, job in JOBS.items()}
    assert holders.pop("report") == []
    assert {name: [run.split(" --")[0] for run in runs] for name, runs in holders.items()} == {
        name: [f"python3 scripts/bots/{name}.py"] for name in ("pick", "claim", "post", "rerun")
    } | {"ask": []}


def test_claim_has_time_for_every_call_and_says_if_it_started():
    assert JOBS["claim"]["outputs"] == {name: f"${{{{ steps.claim.outputs.{name} }}}}" for name in ("started", "issue")}
    assert JOBS["claim"]["steps"][-1]["id"] == "claim"
    assert (MOST_CALLS * SECONDS + 120) / 60 <= JOBS["claim"]["timeout-minutes"]


def test_claim_gets_only_the_step():
    (step,) = uses("claim", "actions/download-artifact")
    assert step["with"] == {"name": "step", "path": "${{ runner.temp }}/step"}
    last = JOBS["claim"]["steps"][-1]
    assert last["env"] == {"GH_TOKEN": "${{ github.token }}"}
    assert last["run"] == 'python3 scripts/bots/claim.py --step "$RUNNER_TEMP/step/step.json"'


def test_outside_text_is_never_filled_in():
    for name in JOBS:
        assert "${{" not in scripts(name), name
        steps = json.dumps(JOBS[name]["steps"])
        assert "github.event" not in steps and "toJSON(github" not in steps, name
    assert TEXT.count("github.event.comment.body") == 3


def test_every_action_is_pinned():
    lines = [line.strip().removeprefix("- ") for line in TEXT.splitlines() if re.search(r"\buses:", line)]
    assert lines and all(re.fullmatch(r"uses: [\w./-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+", line) for line in lines)
    review = (ROOT / ".github/workflows/pr-review.yml").read_text()
    assert all(line in review for line in lines)


def test_every_job_has_a_time_limit():
    assert all(job["timeout-minutes"] <= 30 for job in JOBS.values())


def test_later_jobs_check_out_the_recorded_commit():
    for name in JOBS:
        for step in uses(name, "actions/checkout"):
            ref = "main" if name == "pick" else "${{ needs.pick.outputs.commit }}"
            assert step["with"]["ref"] == ref and step["with"]["persist-credentials"] is False
            assert set(step["with"]) <= {"ref", "persist-credentials", "fetch-depth"}
        assert not re.search(r"\bgit\b", scripts(name))
    (checkout,) = uses("pick", "actions/checkout")
    assert checkout["with"]["fetch-depth"] == 0


@pytest.mark.parametrize("job", JOBS)
def test_a_rerun_stops_in_every_job(job):
    first = JOBS[job]["steps"][0]
    assert first["if"] == "github.run_attempt != 1" and set(first) == {"name", "if", "run"}
    done = subprocess.run(["bash", "-eo", "pipefail", "-c", first["run"]], capture_output=True, text=True)
    assert done.returncode == 1 and "Start a new run instead" in done.stdout


def test_what_pick_hands_over():
    assert JOBS["pick"]["outputs"] == {
        name: f"${{{{ steps.pick.outputs.{name} }}}}" for name in ("mode", "commit", "task", "item", "broken")
    }
    uploads = uses("pick", "actions/upload-artifact")
    missing = {"step": "error", "task": "ignore"}
    assert len(uploads) == 2
    for step in uploads:
        name = step["with"]["name"]
        assert step["if"] == "steps.pick.outputs.task != ''"
        path = f"${{{{ runner.temp }}}}/{name}"
        assert step["with"] == {"name": name, "path": path, "if-no-files-found": missing.pop(name), "retention-days": 1}
        assert f'"$RUNNER_TEMP/{name}"' in scripts("pick")


def test_every_upload_is_kept_for_a_day():
    assert all(step["with"]["retention-days"] == 1 for job in JOBS for step in uses(job, "actions/upload-artifact"))


def test_pick_gets_every_variable():
    (step,) = [step for step in JOBS["pick"]["steps"] if step.get("id") == "pick"]
    variables = {"UPKEEP", *(f"UPKEEP_{bot.upper()}" for bot in pick.BOTS)}
    expected = {name: f"${{{{ vars.{name} }}}}" for name in variables}
    expected |= {"GH_TOKEN": "${{ github.token }}", "TASK": "${{ inputs.task }}", "NUMBER": "${{ inputs.number }}"}
    assert step["env"] == expected


def test_pick_runs_as_the_workflow_starts_it(github, tmp_path):  # noqa: F811
    (step,) = [step for step in JOBS["pick"]["steps"] if step.get("id") == "pick"]
    env = os.environ | {"UPKEEP": "dry-run", "GITHUB_EVENT_NAME": "schedule", "RUNNER_TEMP": str(tmp_path)}
    env |= {"GITHUB_OUTPUT": str(tmp_path / "out"), "GITHUB_STEP_SUMMARY": str(tmp_path / "summary")}
    done = subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], cwd=ROOT, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert "nothing to do" in done.stdout and "0 of 10" in (tmp_path / "summary").read_text()


@pytest.mark.parametrize(
    ("results", "named"),
    [
        ({"pick": "success", "ask": "skipped"}, None),
        ({"pick": "failure", "ask": "skipped"}, "pick (failure)"),
        ({"pick": "success", "ask": "cancelled", "post": "failure"}, "ask (cancelled), post (failure)"),
    ],
)
@pytest.mark.parametrize("broken", [None, "2"])
def test_the_report_names_what_went_wrong(tmp_path, results, named, broken):
    assert set(JOBS["report"]["needs"]) == set(JOBS) - {"report"}
    step = JOBS["report"]["steps"][-1]
    assert step["env"] == {"JOBS": "${{ toJSON(needs) }}"}
    needs = {name: {"result": result, "outputs": {}} for name, result in results.items()}
    if broken:
        needs["pick"]["outputs"]["broken"] = broken
    env = {"PATH": os.environ["PATH"], "JOBS": json.dumps(needs), "GITHUB_STEP_SUMMARY": str(tmp_path / "summary")}
    done = subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], env=env, capture_output=True, text=True)
    assert done.returncode == (1 if named or broken else 0)
    assert ("passed over something broken" in done.stdout) == bool(broken)
    if broken:
        assert "Something broken was passed over" in (tmp_path / "summary").read_text()
    if named:
        assert f"didn't finish: {named}\n" in done.stdout and named in (tmp_path / "summary").read_text()
