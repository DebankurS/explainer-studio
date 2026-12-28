import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
TEXT = (ROOT / ".github/workflows/agent-docs.yml").read_text()
FLOW = yaml.safe_load(TEXT)
JOBS = FLOW["jobs"]


def scripts(job):
    return "\n".join(step.get("run", "") for step in JOBS[job]["steps"])


def claude_step():
    (step,) = [step for step in JOBS["review"]["steps"] if step.get("uses", "").startswith("anthropics/claude-code-action@")]
    return step


def test_the_copy_on_main_always_runs():
    assert list(FLOW[True]) == ["pull_request_target"]
    trigger = FLOW[True]["pull_request_target"]
    assert trigger["branches"] == ["main"]
    assert trigger["types"] == ["opened", "synchronize", "reopened", "ready_for_review", "labeled"]
    assert "scripts/**" in trigger["paths"] and "AGENTS.md" in trigger["paths"]


def test_it_skips_drafts_forks_and_other_labels():
    assert JOBS["review"]["if"].strip() == (
        "!github.event.pull_request.draft && (github.event.action != 'labeled' || github.event.label.name == 'recheck-docs') && "
        "github.event.pull_request.head.repo.full_name == github.repository"
    )


def test_the_claude_token_never_meets_write_access():
    assert set(JOBS) == {"review", "post"} and FLOW["permissions"] == {}
    assert JOBS["review"]["environment"] == "claude-token"
    assert set(JOBS["review"]["permissions"].values()) == {"read"}
    assert JOBS["post"]["permissions"] == {"pull-requests": "write"} and "environment" not in JOBS["post"]
    assert not re.search(r"\bsecrets\b", json.dumps(JOBS["post"]))
    assert set(re.findall(r"\bsecrets\b[^ ]*", json.dumps(JOBS["review"]))) == {"secrets.CLAUDE_CODE_OAUTH_TOKEN"}


def test_pull_request_code_is_never_checked_out():
    checkouts = [step for job in JOBS.values() for step in job["steps"] if step.get("uses", "").startswith("actions/checkout@")]
    assert [step["with"] for step in checkouts] == [{"ref": "main", "persist-credentials": False, "fetch-depth": 0}]
    for job in JOBS:
        assert not re.search(r"\b(checkout|switch|worktree|archive|bash|sh|source|eval|python3)\b", scripts(job)), job
    allowed = re.search(r'--allowedTools "([^"]*)"', claude_step()["with"]["claude_args"])[1]
    assert allowed.split(",") == [
        *("Read", "Grep", "Glob", "Bash(git diff:*)", "Bash(git log:*)", "Bash(git show:*)"),
        *("Bash(gh pr view:*)", "Bash(gh pr diff:*)"),
    ]


def test_nothing_is_filled_into_a_shell_script():
    assert all("${{" not in scripts(job) for job in JOBS)


def test_every_action_is_pinned():
    lines = [line.strip().removeprefix("- ") for line in TEXT.splitlines() if re.search(r"\buses:", line)]
    assert lines and all(re.fullmatch(r"uses: [\w./-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+", line) for line in lines)


def test_the_label_is_removed_even_after_a_failed_review():
    assert JOBS["post"]["needs"] == "review"
    assert JOBS["post"]["if"] == "!cancelled() && needs.review.result != 'skipped'"
    label = JOBS["post"]["steps"][-1]
    assert label["if"] == "always() && github.event.action == 'labeled'" and "--remove-label recheck-docs" in label["run"]
