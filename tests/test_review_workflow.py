import json
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
TEXT = (ROOT / ".github/workflows/pr-review.yml").read_text()
FLOW = yaml.safe_load(TEXT)
JOBS = FLOW["jobs"]
CLAUDE_JOBS = {"review", "security"}
WRITES = {"mark": {"statuses"}, "comment": {"pull-requests"}, "report": {"statuses"}}
RESULTS = {"prepare", "review", "scan", "security", "approval"}


def steps(job):
    return JOBS[job].get("steps", [])


def scripts(job):
    return "\n".join(step.get("run", "") for step in steps(job))


def uses(job, action):
    return [step for step in steps(job) if step.get("uses", "").startswith(f"{action}@")]


def test_it_runs_from_main_on_the_right_events():
    types = ["opened", "reopened", "ready_for_review", "synchronize"]
    assert FLOW[True] == {"pull_request_target": {"branches": ["main", "gate-test"], "types": types}}
    assert FLOW["concurrency"]["cancel-in-progress"] is True
    assert "github.event.pull_request.number" in FLOW["concurrency"]["group"]


def test_only_the_expected_jobs_can_write():
    assert FLOW["permissions"] == {}
    for name, job in JOBS.items():
        permissions = job["permissions"]
        assert {key for key, value in permissions.items() if value != "read"} == WRITES.get(name, set()), name


def test_the_claude_token_never_meets_write_access():
    for name, job in JOBS.items():
        holds = "secrets." in json.dumps(job)
        assert holds == (name in CLAUDE_JOBS), name
        if holds:
            assert job["environment"] == "claude-token" and job["permissions"] == {"contents": "read"}
            assert "github.token" not in json.dumps(job) and "GITHUB_TOKEN" not in json.dumps(job)
            (step,) = [step for step in job["steps"] if "secrets." in json.dumps(step)]
            assert set(re.findall(r"secrets\.\w+", json.dumps(step))) == {"secrets.CLAUDE_CODE_OAUTH_TOKEN"}
            assert "scripts/review/live.py" in step["run"] and "uses" not in step


def test_nothing_is_filled_into_a_shell_script():
    for job in JOBS:
        assert "${{" not in scripts(job), job


def test_every_action_is_pinned():
    lines = [line.strip().removeprefix("- ") for line in TEXT.splitlines() if re.search(r"\buses:", line)]
    assert lines and all(re.fullmatch(r"uses: [\w./-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+", line) for line in lines)


def test_pull_request_code_is_never_checked_out():
    checkouts = [step for job in JOBS for step in uses(job, "actions/checkout")]
    assert len(checkouts) == TEXT.count("actions/checkout@")
    for step in checkouts:
        assert step["with"]["ref"] == "main" and step["with"]["persist-credentials"] is False
        assert set(step["with"]) <= {"ref", "persist-credentials", "fetch-depth"}
    assert not re.search(r"git (checkout|switch|worktree|merge|pull|reset)(?![\w-])", TEXT)
    assert [job for job in JOBS if "HEAD_SHA" in scripts(job) and "git fetch" in scripts(job)] == ["prepare"]


def test_the_result_job_always_runs():
    report = JOBS["report"]
    assert report["if"] == "always() && !github.event.pull_request.draft"
    assert set(report["needs"]) == set(JOBS) - {"report"}


@pytest.mark.parametrize("job", ["comment", "report"])
def test_the_gate_hears_about_every_job(job):
    (step,) = [step for step in steps(job) if "gate.py" in step.get("run", "")]
    told = set(re.findall(r'"(\w+)": "\$\{\{ needs\.\1\.result \}\}"', step["env"]["JOBS"]))
    assert told == (RESULTS if job == "report" else RESULTS - {"approval"})
    assert told <= set(JOBS[job]["needs"])


def test_the_status_goes_to_the_reviewed_commit():
    assert FLOW["env"]["HEAD_SHA"] == "${{ github.event.pull_request.head.sha }}"
    for job, state in (("mark", "pending"), ("report", "$STATE")):
        assert "statuses/$HEAD_SHA" in scripts(job) and state in scripts(job)
        assert "context=merge-gate" in scripts(job)
    assert "needs" not in JOBS["mark"] and "environment" not in JOBS["mark"]


def test_no_job_imitates_the_status():
    for name, job in JOBS.items():
        assert name != "merge-gate" and job.get("name") != "merge-gate"


def test_people_other_than_the_maintainer_wait_for_a_click():
    assert JOBS["wait"]["environment"] == "outside-contributor"
    assert "github.event.pull_request.user.login != github.repository_owner" in JOBS["wait"]["if"]
    for job in CLAUDE_JOBS:
        condition = JOBS[job]["if"]
        assert {"prepare", "wait"} <= set(JOBS[job]["needs"])
        assert "(github.event.pull_request.user.login == github.repository_owner || needs.wait.result == 'success')" in condition
        assert "github.event.pull_request.user.type != 'Bot'" in condition


def test_the_brief_comes_before_the_approval():
    approval = JOBS["approval"]
    assert approval["environment"] == "owner-approval" and "comment" in approval["needs"]
    assert "needs.comment.result == 'success'" in approval["if"] and "needs.comment.outputs.waiting == 'true'" in approval["if"]
    assert "GITHUB_STEP_SUMMARY" in scripts("comment")


def test_drafts_start_nothing():
    for name, job in JOBS.items():
        roots = "needs" not in job or name in ("comment", "report")
        assert not roots or "!github.event.pull_request.draft" in job["if"], name


def test_every_job_has_a_time_limit():
    assert all(job["timeout-minutes"] <= 30 for job in JOBS.values())


def test_the_scanner_uses_its_own_rules():
    text = scripts("scan")
    for option in ("zizmor@1.33.1", "--offline", "--no-ignores", "--no-config", "--strict-collection", "--no-exit-codes"):
        assert option in text


def test_claude_code_is_checked_before_it_runs():
    assert re.fullmatch(r"\d+\.\d+\.\d+", FLOW["env"]["CLAUDE_VERSION"]) and re.fullmatch("[0-9a-f]{64}", FLOW["env"]["CLAUDE_SHA256"])
    for job in CLAUDE_JOBS:
        text = scripts(job)
        assert text.index("sha256sum --check") < text.index("chmod +x") < text.index("live.py")


def test_hidden_folders_reach_the_other_jobs():
    (upload,) = uses("prepare", "actions/upload-artifact")
    assert upload["with"]["include-hidden-files"] is True
