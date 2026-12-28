import importlib.util
import json
import shutil
import subprocess
import sys

import pytest
from test_review_evals import AGREE, BRIEF, BUGGY, CLEAN, FAILED, PROBLEM, ROOT, SONNET, Repo, answered, claude  # noqa: F401

SCRIPTS = ROOT / "scripts/review"
sys.path.insert(0, str(SCRIPTS))


@pytest.fixture
def live(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("review_live", SCRIPTS / "live.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "sk-ant-" + "oat01-" + "xY9z" * 20)
    return module


@pytest.fixture
def pull(live, monkeypatch, tmp_path):
    repo = Repo(tmp_path / "source")
    repo.write("app.py", "print(1)\n")
    repo.write("AGENTS.md", "old rules\n")
    repo.write("CONTRIBUTING.md", "old help\n")
    repo.write("scripts/review/evals/thresholds.json", "ANSWER")
    repo.start = repo.commit("Start")
    repo.git("switch", "-q", "-c", "change")
    repo.write("app.py", "print(1 / 0)\n")
    repo.head = repo.commit("Print more")
    repo.git("switch", "-q", "main")
    repo.write("AGENTS.md", "new rules\n")
    repo.write("later.py", "print(2)\n")
    repo.main = repo.commit("Later")
    (tmp_path / "pull.json").write_text(json.dumps({"number": 137, "title": "t", "body": "b", "user": {"login": "someone"}}))
    command = [sys.executable, str(SCRIPTS / "inputs.py"), "--base", repo.main, "--head", repo.head]
    command += ["--pr-file", str(tmp_path / "pull.json"), "--out", str(tmp_path / "data")]
    subprocess.run(command, cwd=repo.path, check=True)
    repo.data, repo.outputs = tmp_path / "data", tmp_path / "outputs"
    monkeypatch.setattr(live, "ROOT", repo.path)
    return repo


def review(live, monkeypatch, pull, job="review", start=None):
    argv = ["live.py", "--job", job, "--start", start or pull.start, "--data", str(pull.data), "--outputs", str(pull.outputs)]
    monkeypatch.setattr(sys, "argv", argv)
    live.main()


def test_claude_sees_the_repo_before_the_change_with_the_current_rules(live, pull, claude, monkeypatch):  # noqa: F811
    claude.will_say(answered(CLEAN))
    review(live, monkeypatch, pull)
    (call,) = claude.calls
    files = call["files"]
    assert files["app.py"] == "print(1)\n" and "later.py" not in files
    assert files["AGENTS.md"] == "new rules\n" and files["CONTRIBUTING.md"] == "old help\n"
    assert not any(name.startswith((".git/", "scripts/review/evals")) for name in files)
    assert "print(1 / 0)" in files["pull-request/diff.patch"]
    assert call["prompt"] == live.reviewer.read_prompt("review")


def test_claude_gets_no_github_login(live, pull, claude, monkeypatch):  # noqa: F811
    for name in ("GITHUB_TOKEN", "GH_TOKEN", "ACTIONS_RUNTIME_TOKEN", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(name, "SECRET-ENV")
    claude.will_say(answered(CLEAN))
    review(live, monkeypatch, pull)
    assert "SECRET-ENV" not in json.dumps(claude.calls)


def test_a_finding_gets_a_second_look(live, pull, claude, monkeypatch, capsys):  # noqa: F811
    claude.will_say(answered(BUGGY), answered(AGREE))
    review(live, monkeypatch, pull, "security")
    assert [call["prompt"] for call in claude.calls] == [live.reviewer.read_prompt(name) for name in ("security", "verify")]
    assert json.loads((pull.outputs / "security.find.json").read_text()) == BUGGY
    assert json.loads((pull.outputs / "security.verify.json").read_text()) == AGREE
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    "failure",
    [
        FAILED | {"api_error_status": 401, "terminal_reason": "api_error", "result": "Failed to authenticate"},
        FAILED | {"api_error_status": 403, "terminal_reason": "api_error", "result": "OAuth token has been revoked"},
        FAILED | {"api_error_status": None, "terminal_reason": "api_error", "result": "Not logged in · Please run /login"},
    ],
)
def test_a_failed_sign_in_is_reported(live, pull, claude, monkeypatch, capsys, failure):  # noqa: F811
    claude.will_say([{"type": "result"} | failure])
    with pytest.raises(SystemExit):
        review(live, monkeypatch, pull)
    assert capsys.readouterr().out == "sign_in_failed=true\n" and not pull.outputs.exists()


@pytest.mark.parametrize(
    "answers",
    [
        [[{"type": "result"} | FAILED | {"api_error_status": 429, "result": "You've hit your weekly limit"}]],
        [answered(CLEAN, "claude-opus-4-8")],
        [answered({"findings": "none"})],
        [answered(BUGGY), answered({"verdicts": "none"})],
    ],
)
def test_any_other_failure_stops_without_results(live, pull, claude, monkeypatch, capsys, answers):  # noqa: F811
    claude.will_say(*answers)
    with pytest.raises(SystemExit) as stopped:
        review(live, monkeypatch, pull)
    assert stopped.value.code not in (0, None)
    assert "sign_in_failed" not in capsys.readouterr().out and not pull.outputs.exists()


def test_a_leaked_token_is_neither_kept_nor_shown(live, pull, claude, monkeypatch, capsys):  # noqa: F811
    token = live.os.environ["CLAUDE_CODE_OAUTH_TOKEN"]
    hidden = token.encode().hex()
    limit = [{"type": "result"} | FAILED | {"api_error_status": 429, "result": f"::error::{hidden}\n::error::x"}]
    for answer in (answered({"brief": BRIEF, "findings": [PROBLEM | {"problem": hidden}]}), limit):
        claude.will_say(answer)
        with pytest.raises(SystemExit) as stopped:
            review(live, monkeypatch, pull)
        shown = "".join(capsys.readouterr()) + str(stopped.value)
        assert token not in shown and hidden not in shown and "\n::" not in shown and not shown.startswith("::")
        assert not pull.outputs.exists()


def test_it_starts_only_from_a_commit_on_main(live, pull, claude, monkeypatch):  # noqa: F811
    for start in (pull.head, "main", "f" * 40):
        with pytest.raises(SystemExit):
            review(live, monkeypatch, pull, start=start)
    assert not claude.calls


def test_the_workspace_matches_the_tested_one(live, pull, tmp_path):
    def read(folder):
        return {str(path.relative_to(folder)): path.read_bytes() for path in folder.rglob("*") if path.is_file()}

    pull.git("reset", "-q", "--hard", pull.start)
    case = {"id": "x", "set": "tuning", "base": pull.start, "head": pull.head, "title": "t", "body": "b", "author": "someone"}
    with live.run.open_case(case, pull.path) as tested, live.open_workspace(pull.start, pull.data) as used:
        expected, found = read(tested), read(used)
    for files in (expected, found):
        facts = json.loads(files.pop("pull-request/facts.json"))
        assert facts["protected"] is False
    assert found == expected and len(found) == 6


def test_the_setup_is_the_tested_one(live, pull, claude, monkeypatch):  # noqa: F811
    claude.will_say(answered(CLEAN))
    review(live, monkeypatch, pull)
    settings = live.reviewer.read_settings()
    args = claude.calls[0]["args"]
    assert args[1 : 1 + len(args) - 1 - len(live.run.STREAM)] == live.reviewer.claude_args(
        settings["review"]["find"], settings["tools"], "find"
    )
    assert SONNET in args and shutil.which("claude")
