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
DOCS_JOBS = {"docs_prepare", "docs_ask", "docs"}
WRITES = {"mark": {"statuses"}, "comment": {"pull-requests"}, "report": {"statuses"}, "docs": {"pull-requests"}}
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
    "docs_prepare": CLAUDE_IF.format("").replace(" && needs.prepare.outputs.fits == 'true'", ""),
    "docs_ask": "!cancelled() && needs.docs_prepare.result == 'success' && needs.docs_prepare.outputs.state == 'check'",
    "docs": "!cancelled() && needs.docs_prepare.result != 'skipped'",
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
        assert bool(re.search(r"\bsecrets\b", text)) == (name in CLAUDE_JOBS | {"docs_ask"}), name
        if name in CLAUDE_JOBS | {"docs_ask"}:
            assert job["environment"] == "claude-token" and job["permissions"] == {"contents": "read"}
            assert not re.search(r"github\.token|github\[|toJSON|GITHUB_TOKEN|GH_TOKEN", text)
            assert re.findall(r"\bsecrets\b[^ ]*", text) == ["secrets.CLAUDE_CODE_OAUTH_TOKEN"]
            (step,) = [step for step in job["steps"] if "secrets" in json.dumps(step)]
            assert ("scripts/bots/ask.py" if name == "docs_ask" else "scripts/review/live.py") in step["run"] and "uses" not in step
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
        assert job in ("mark", "prepare", "comment", "report") or job in DOCS_JOBS or "HEAD_SHA" not in scripts(job)
    commands = [line.strip() for line in scripts("prepare").splitlines()]
    assert [line for line in commands if "HEAD_SHA" in line or line.startswith("git")] == [
        'git fetch --quiet --no-tags --no-recurse-submodules origin "$HEAD_SHA"',
        'python3 scripts/review/inputs.py --base "$base" --head "$HEAD_SHA" \\',
        'start=$(git merge-base "$base" "$HEAD_SHA")',
    ]


def test_each_job_runs_exactly_when_it_should():
    assert {name: job["if"].strip() for name, job in JOBS.items()} == CONDITIONS


def test_the_result_is_always_posted_and_fails_closed():
    assert set(JOBS["report"]["needs"]) == set(JOBS) - {"report"} - DOCS_JOBS
    decide, post = steps("report")[-2:]
    assert decide["id"] == "gate" and decide["continue-on-error"] is True
    assert post["if"] == "always()" and post["env"]["STATE"] == "${{ steps.gate.outputs.state || 'failure' }}"
    assert post["env"]["REASON"] == "${{ steps.gate.outputs.reason || 'the result could not be worked out' }}"


def test_every_output_that_is_read_is_set():
    printed = {"claude": {"sign_in_failed"}, "gate": {"state", "reason", "waiting"}, "docs": {"state"}, "confirm": {"state"}}
    for name, job in JOBS.items():
        for used, output in re.findall(r"needs\.(\w+)\.outputs\.(\w+)", json.dumps(job)):
            assert output in JOBS[used]["outputs"], (name, used, output)
        for step_id, output in re.findall(r"steps\.(\w+)\.outputs\.(\w+)", json.dumps(job)):
            (step,) = [step for step in steps(name) if step.get("id") == step_id]
            assert output in printed.get(step_id, ()) or f"{output}=" in step["run"], (name, output)
        for output, value in job.get("outputs", {}).items():
            assert re.fullmatch(rf"\$\{{\{{ steps\.\w+\.outputs\.{output}( \|\| steps\.\w+\.outputs\.{output})? \}}\}}", value), (
                name,
                output,
            )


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
        "docs_ask": "claude-token",
    }
    assert all(set(JOBS[job]["needs"]) == {"prepare", "wait"} for job in CLAUDE_JOBS)
    assert FLOW["env"]["OUTSIDE_LIMIT"] == 10


def limit_step():
    (step,) = [step for step in steps("prepare") if step.get("id") == "limit"]
    return step


BOT_STEP = "Note that a bot opened this pull request"
FAKE_GH = """#!/bin/bash
for word in "$@"; do
  case "$word" in
    *pr-review.yml/runs) file=runs ;;
    */actions/runs/*/jobs) file=${word%/jobs}; file=jobs-${file##*/} ;;
  esac
done
echo "$file" >> "$HERE/calls"
[ -f "$HERE/$file.json" ] || exit 1
while [ $# -gt 1 ]; do [ "$1" = --jq ] && { jq -r "$2" "$HERE/$file.json" || exit 1; }; shift; done
exit 0
"""


def a_run(login="someone", conclusion="success", marker="skipped"):
    named = [{"name": "Set up job", "conclusion": "success"}, {"name": BOT_STEP, "conclusion": marker}]
    jobs = [{"name": "mark", "steps": []}, {"name": "prepare", "steps": named}, {"name": "review", "steps": None}]
    return {"actor": {"login": login}, "conclusion": conclusion}, {"jobs": jobs}


REAL = a_run()
RUNNING = a_run(conclusion=None, marker=None)
DRAFT = (a_run(conclusion="skipped")[0], {"jobs": [{"name": "prepare", "conclusion": "skipped", "steps": []}]})
BOT = a_run("helper[bot]", marker="success")
BOT_PUSH = a_run("helper[bot]")
PERSON_ON_BOT = a_run(marker="success")
OWNER = a_run("owner")
QUEUED = (a_run(conclusion=None)[0], {"jobs": []})


def count_reviews(tmp_path, runs, outside="true"):
    listed = [run | {"id": number} for number, (run, _) in enumerate(runs, 1)]
    (tmp_path / "runs.json").write_text(json.dumps({"workflow_runs": listed}))
    for number, (_, jobs) in enumerate(runs, 1):
        if jobs is not None:
            (tmp_path / f"jobs-{number}.json").write_text(json.dumps(jobs))
    return run_limit(tmp_path, outside)


def run_limit(tmp_path, outside="true"):
    (tmp_path / "gh").write_text(FAKE_GH)
    (tmp_path / "gh").chmod(0o755)
    env = {
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "HERE": str(tmp_path),
        "OUTSIDE": outside,
        "OUTSIDE_LIMIT": "10",
        "BOT_STEP": BOT_STEP,
    }
    env |= {"GITHUB_REPOSITORY": "owner/repo", "GITHUB_REPOSITORY_OWNER": "owner", "GITHUB_OUTPUT": str(tmp_path / "out")}
    done = subprocess.run(["bash", "-eo", "pipefail", "-c", limit_step()["run"]], env=env, capture_output=True, text=True)
    return done, (tmp_path / "out").read_text() if (tmp_path / "out").exists() else None


@pytest.mark.parametrize(
    ("runs", "outside", "held"),
    [
        ([REAL] * 11 + [OWNER] * 11, "true", "true"),
        ([REAL] * 10 + [OWNER] * 11, "true", "false"),
        ([REAL] * 50, "false", "false"),
        ([REAL] * 50, "", "true"),
        ([], "true", "false"),
    ],
)
def test_other_peoples_reviews_are_counted(tmp_path, runs, outside, held):
    done, output = count_reviews(tmp_path, runs, outside)
    assert done.returncode == 0, done.stderr
    assert output == f"held={held}\n"


@pytest.mark.parametrize("free", [DRAFT, BOT, PERSON_ON_BOT], ids=["draft", "bot", "person-on-bot"])
def test_drafts_and_bots_dont_use_up_the_limit(tmp_path, free):
    done, output = count_reviews(tmp_path, [free] * 20 + [REAL] * 10)
    assert done.returncode == 0, done.stderr
    assert output == "held=false\n" and "10 of 10 reviews" in done.stdout


@pytest.mark.parametrize("free", [DRAFT, BOT, PERSON_ON_BOT], ids=["draft", "bot", "person-on-bot"])
def test_reviews_among_drafts_and_bots_still_count(tmp_path, free):
    done, output = count_reviews(tmp_path, [free, REAL] * 11)
    assert done.returncode == 0 and output == "held=true\n"


@pytest.mark.parametrize("run", [RUNNING, QUEUED, BOT_PUSH, a_run(conclusion="cancelled"), a_run(conclusion="failure")])
def test_a_run_that_could_start_a_review_counts(tmp_path, run):
    assert count_reviews(tmp_path, [run] * 11)[1] == "held=true\n"


def test_too_many_runs_to_list_holds_the_review(tmp_path):
    assert count_reviews(tmp_path, [DRAFT] * 999)[1] == "held=false\n"
    (tmp_path / "out").unlink()
    assert count_reviews(tmp_path, [DRAFT] * 1000)[1] == "held=true\n"


def test_counting_stops_once_the_limit_is_passed(tmp_path):
    assert count_reviews(tmp_path, [REAL] * 40)[1] == "held=true\n"
    assert len((tmp_path / "calls").read_text().splitlines()) == 12


@pytest.mark.parametrize("answer", [None, "{}", "not json"])
@pytest.mark.parametrize("broken", ["runs", "jobs-2"])
def test_a_failed_count_never_starts_a_review(tmp_path, broken, answer):
    count_reviews(tmp_path, [REAL] * 3)
    (tmp_path / "out").unlink()
    (tmp_path / f"{broken}.json").unlink()
    if answer is not None:
        (tmp_path / f"{broken}.json").write_text(answer)
    done, output = run_limit(tmp_path)
    assert done.returncode and output is None
    assert "continue-on-error" not in json.dumps(JOBS["prepare"])
    for job in CLAUDE_JOBS:
        assert "prepare" in JOBS[job]["needs"] and "needs.prepare.result == 'success'" in JOBS[job]["if"]


def test_only_pull_requests_that_get_no_review_are_marked_as_a_bots():
    first = steps("prepare")[0]
    assert first["name"] == BOT_STEP and first["if"] == "github.event.pull_request.user.type == 'Bot'"
    assert set(first) == {"name", "if", "run"} and limit_step()["env"]["BOT_STEP"] == BOT_STEP
    assert all("github.event.pull_request.user.type != 'Bot'" in JOBS[job]["if"] for job in CLAUDE_JOBS)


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
    (ours,), (theirs,) = ([step for step in steps(job) if step.get("name") == "Install Claude Code"] for job in ("docs_ask", "review"))
    assert ours == theirs


def test_the_check_of_the_documents_never_touches_the_merge_gate():
    for name, job in JOBS.items():
        needed = {job["needs"]} if type(job.get("needs")) is str else set(job.get("needs", ()))
        assert name in DOCS_JOBS or not needed & DOCS_JOBS, name
        assert name not in DOCS_JOBS or "statuses" not in json.dumps(job), name


def test_the_documents_are_checked_under_the_same_conditions_as_the_review():
    same = JOBS["review"]["if"].replace("needs.prepare.outputs.fits == 'true' && ", "")
    assert JOBS["docs_prepare"]["if"] == same and JOBS["docs_prepare"]["needs"] == JOBS["review"]["needs"]
    assert JOBS["docs_ask"]["needs"] == "docs_prepare" and JOBS["docs"]["needs"] == ["docs_prepare", "docs_ask"]


def test_the_pull_requests_files_are_only_fetched_and_only_our_scripts_run():
    runs = {job: [step["run"] for step in steps(job) if "run" in step] for job in DOCS_JOBS}
    for job, commands in runs.items():
        assert commands[0] == 'git fetch --quiet --no-tags --no-recurse-submodules origin "$HEAD_SHA"', job
        assert "git " not in " ".join(commands[1:]) and "env" not in steps(job)[1]
        ours = "scripts/bots/docs_check.py"
        expected = {"docs_prepare": [f"{ours} prepare", f"{ours} confirm"], "docs_ask": ["scripts/bots/ask.py "], "docs": [f"{ours} post"]}
        assert [found for command in commands for found in re.findall(r"python3 (\S+ ?\w*)", command)] == expected[job]
    assert JOBS["docs_prepare"]["permissions"] == {"actions": "read", "contents": "read", "pull-requests": "read"}
    assert JOBS["docs"]["permissions"] == {"contents": "read", "pull-requests": "write"}


def test_a_check_is_recorded_under_the_counted_name_and_counted_again_before_claude_starts():
    *_, upload, again = steps("docs_prepare")
    assert upload["with"]["name"] == "docs-task" and 'STARTED = "docs-task"\n' in (ROOT / "scripts/bots/docs_check.py").read_text()
    assert again["id"] == "confirm" and upload["if"] == again["if"] == "steps.docs.outputs.state == 'check'"
    assert JOBS["docs_prepare"]["outputs"]["state"] == "${{ steps.confirm.outputs.state || steps.docs.outputs.state }}"


def test_claude_has_time_to_reach_its_own_limit_for_the_documents():
    minutes = json.loads((ROOT / "scripts/bots/settings.json").read_text())["tasks"]["docs"]["minutes"]
    assert minutes + 5 <= JOBS["docs_ask"]["timeout-minutes"]


def test_the_answer_of_an_earlier_try_is_replaced():
    for job in ("docs_prepare", "docs_ask"):
        (upload,) = uses(job, "actions/upload-artifact")
        assert upload["with"]["overwrite"] is True and upload["with"]["retention-days"] == (2 if job == "docs_prepare" else 1)
        assert not upload["with"]["name"].startswith("result-")


def test_hidden_folders_reach_the_other_jobs():
    (upload,) = uses("prepare", "actions/upload-artifact")
    assert upload["with"]["include-hidden-files"] is True
