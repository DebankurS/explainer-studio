import json
import os
import re
import subprocess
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


MINE = "github.event.pull_request.user.login == github.repository_owner && github.event.sender.login == github.repository_owner"
CLAUDE_IF = (
    "!cancelled() && needs.prepare.result == 'success' && needs.prepare.outputs.fits == 'true' && {}"
    "github.event.pull_request.user.type != 'Bot' && (needs.prepare.outputs.held == 'false' || needs.wait.result == 'success')"
)
CONDITIONS = {
    "mark": "!github.event.pull_request.draft",
    "prepare": "!github.event.pull_request.draft",
    "wait": "needs.prepare.outputs.held == 'true'",
    "review": CLAUDE_IF.format(""),
    "scan": "needs.prepare.outputs.protected == 'true'",
    "security": CLAUDE_IF.format("needs.prepare.outputs.protected == 'true' && "),
    "comment": "!cancelled() && !github.event.pull_request.draft",
    "approval": "!cancelled() && needs.comment.result == 'success' && needs.comment.outputs.waiting == 'true'",
    "report": "always() && !github.event.pull_request.draft",
}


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
        text = json.dumps(job)
        assert bool(re.search(r"\bsecrets\b", text)) == (name in CLAUDE_JOBS), name
        if name in CLAUDE_JOBS:
            assert job["environment"] == "claude-token" and job["permissions"] == {"contents": "read"}
            assert not re.search(r"github\.token|github\[|toJSON|GITHUB_TOKEN|GH_TOKEN", text)
            assert re.findall(r"\bsecrets\b[^ ]*", text) == ["secrets.CLAUDE_CODE_OAUTH_TOKEN"]
            (step,) = [step for step in job["steps"] if "secrets" in json.dumps(step)]
            assert "scripts/review/live.py" in step["run"] and "uses" not in step
    assert "secrets" not in json.dumps([FLOW["env"], FLOW["defaults"]])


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
    for job in JOBS:
        assert not re.search(r"\b(checkout|switch|worktree|archive|bash|sh|source|eval|xargs)\b|gh pr", scripts(job)), job
        assert job in ("mark", "prepare", "comment", "report") or "HEAD_SHA" not in scripts(job)
    commands = [line.strip() for line in scripts("prepare").splitlines()]
    assert [line for line in commands if "HEAD_SHA" in line or line.startswith("git")] == [
        'git fetch --quiet --no-tags --no-recurse-submodules origin "$HEAD_SHA"',
        'python3 scripts/review/inputs.py --base "$base" --head "$HEAD_SHA" \\',
        'start=$(git merge-base "$base" "$HEAD_SHA")',
    ]


def test_each_job_runs_exactly_when_it_should():
    assert {name: job["if"].strip() for name, job in JOBS.items()} == CONDITIONS


def test_the_result_is_always_posted_and_fails_closed():
    assert set(JOBS["report"]["needs"]) == set(JOBS) - {"report"}
    decide, post = steps("report")[-2:]
    assert decide["id"] == "gate" and decide["continue-on-error"] is True
    assert post["if"] == "always()" and post["env"]["STATE"] == "${{ steps.gate.outputs.state || 'failure' }}"
    assert post["env"]["REASON"] == "${{ steps.gate.outputs.reason || 'the result could not be worked out' }}"


def test_every_output_that_is_read_is_set():
    printed = {"claude": {"sign_in_failed"}, "gate": {"state", "reason", "waiting"}}
    for name, job in JOBS.items():
        for used, output in re.findall(r"needs\.(\w+)\.outputs\.(\w+)", json.dumps(job)):
            assert output in JOBS[used]["outputs"], (name, used, output)
        for step_id, output in re.findall(r"steps\.(\w+)\.outputs\.(\w+)", json.dumps(job)):
            (step,) = [step for step in steps(name) if step.get("id") == step_id]
            assert output in printed.get(step_id, ()) or f"{output}=" in step["run"], (name, output)
        for output, value in job.get("outputs", {}).items():
            assert re.fullmatch(rf"\$\{{\{{ steps\.\w+\.outputs\.{output} \}}\}}", value), (name, output)


@pytest.mark.parametrize("job", ["comment", "report"])
def test_the_gate_gets_the_results_and_facts(job):
    data, results = uses(job, "actions/download-artifact")
    assert data["with"]["name"] == "pull-request" and data["with"]["path"].endswith("/pull-request")
    assert results["with"]["pattern"] == "result-*" and results["with"]["merge-multiple"] is True
    assert data["continue-on-error"] is True and results["continue-on-error"] is True
    (step,) = [step for step in steps(job) if "gate.py" in step.get("run", "")]
    failed = "${{ needs.review.outputs.sign_in_failed == 'true' || needs.security.outputs.sign_in_failed == 'true' }}"
    assert step["env"]["SIGN_IN_FAILED"] == failed and step["env"]["FIRST_TIME"] == "${{ needs.prepare.outputs.first_time }}"
    assert step["env"]["OUTSIDE"] == f"${{{{ !({MINE}) }}}}"
    assert '--first-time "$FIRST_TIME" --sign-in-failed "$SIGN_IN_FAILED" --outside "$OUTSIDE"' in step["run"]


def test_an_outdated_review_isnt_posted():
    text = scripts("comment")
    check = 'if [ "$newest" != "$HEAD_SHA" ]; then'
    assert text.index("--jq .head.sha") < text.index(check) < text.index("exit 1") < text.index("-F body=")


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


def test_only_reviews_over_the_limit_wait_for_a_click():
    assert {name: job["environment"] for name, job in JOBS.items() if "environment" in job} == {
        "wait": "outside-contributor",
        "review": "claude-token",
        "security": "claude-token",
        "approval": "owner-approval",
    }
    assert all(set(JOBS[job]["needs"]) == {"prepare", "wait"} for job in CLAUDE_JOBS)
    assert FLOW["env"]["OUTSIDE_LIMIT"] == 10


def limit_step():
    (step,) = [step for step in steps("prepare") if step.get("id") == "limit"]
    return step


@pytest.mark.parametrize(
    ("outside", "others", "held"),
    [("true", 10, "true\n"), ("true", 9, "false\n"), ("false", 50, "false\n"), ("true", None, None), ("", 50, "true\n")],
)
def test_other_peoples_reviews_are_counted(tmp_path, outside, others, held):
    runs = [{"id": i, "actor": {"login": "owner" if i % 2 else f"someone{i}"}} for i in range(2 * (others or 0) + 2)]
    (tmp_path / "runs.json").write_text(json.dumps({"workflow_runs": runs}))
    (tmp_path / "gh").write_text(
        '#!/bin/bash\n[ -n "$BROKEN" ] && exit 1\n'
        'while [ $# -gt 1 ]; do [ "$1" = --jq ] && jq -r "$2" "$HERE/runs.json"; shift; done\nexit 0\n'
    )
    (tmp_path / "gh").chmod(0o755)
    env = {"PATH": f"{tmp_path}:{os.environ['PATH']}", "HERE": str(tmp_path), "OUTSIDE": outside, "OUTSIDE_LIMIT": "10"}
    env |= {"GITHUB_REPOSITORY": "owner/repo", "GITHUB_REPOSITORY_OWNER": "owner", "GITHUB_OUTPUT": str(tmp_path / "out")}
    env |= {"BROKEN": "" if others is not None else "1"}
    done = subprocess.run(["bash", "-eo", "pipefail", "-c", limit_step()["run"]], env=env, capture_output=True, text=True)
    if held is None:
        assert done.returncode and not (tmp_path / "out").exists()
        return
    assert done.returncode == 0, done.stderr
    assert (tmp_path / "out").read_text() == f"held={held}"


def test_the_limit_knows_who_the_maintainer_is():
    assert limit_step()["env"]["OUTSIDE"] == f"${{{{ !({MINE}) }}}}"
    assert JOBS["prepare"]["permissions"] == {"actions": "read", "contents": "read", "pull-requests": "read"}


def test_the_brief_comes_before_the_approval():
    approval = JOBS["approval"]
    assert approval["environment"] == "owner-approval" and "comment" in approval["needs"]
    assert "GITHUB_STEP_SUMMARY" in scripts("comment")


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
