import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
BASH = shutil.which("bash")
needs_make = pytest.mark.skipif(not shutil.which("make"), reason="needs make")
UV = f"""#!{sys.executable}
import json, os, sys
from pathlib import Path
home = Path(__file__).parent
with (home / "calls.jsonl").open("a") as log:
    log.write(json.dumps({{"args": sys.argv[2:], "cwd": os.getcwd()}}) + "\\n")
failing = (home / "failing").read_text().split()
sys.exit(3 if any(word in sys.argv for word in failing) else 0)
"""
CLAUDE = f"""#!{sys.executable}
import sys
from pathlib import Path
(Path(__file__).parent / "claude-was-called").touch()
sys.exit(1)
"""


def executable(path, text):
    path.write_text(text)
    path.chmod(0o755)


class Repo:
    def __init__(self, path):
        self.path, self.bin = path / "repo", path / "bin"
        self.bin.mkdir()
        for folder in ("scripts", "voice_kit"):
            (self.path / folder).mkdir(parents=True)
            (self.path / folder / "fine.sh").write_text("echo fine\n")
        shutil.copy(ROOT / "scripts/dev.py", self.path / "scripts")

    def stand_in_for_uv(self, failing=""):
        executable(self.bin / "uv", UV)
        (self.bin / "failing").write_text(failing)

    def with_bash(self):
        (self.bin / "bash").symlink_to(BASH)

    def dev(self, *args, path=None):
        command = [sys.executable, str(self.path / "scripts/dev.py"), *args]
        env = os.environ | {"PATH": path or str(self.bin)}
        return subprocess.run(command, cwd=self.path.parent, env=env, capture_output=True, text=True)

    @property
    def calls(self):
        log = self.bin / "calls.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)


def test_check_runs_every_check_from_the_top_of_the_repo(repo):
    repo.stand_in_for_uv()
    repo.with_bash()
    done = repo.dev("check")
    assert done.returncode == 0, done.stderr
    assert [call["args"] for call in repo.calls] == [
        ["ruff", "check", "."],
        ["ruff", "format", "--check", "."],
        ["python", "-c", "import explainer, explainer.app, explainer.cli, explainer.manim_style"],
        ["shellcheck", "-S", "warning", "scripts/fine.sh", "voice_kit/fine.sh"],
        ["pytest", "-q", "tests"],
        ["python", "scripts/check_manifests.py"],
        ["python", "scripts/check_agent_docs.py"],
    ]
    assert {call["cwd"] for call in repo.calls} == {str(repo.path.resolve())}


def test_check_reports_every_failure(repo):
    repo.stand_in_for_uv(failing="--check pytest scripts/check_manifests.py")
    repo.with_bash()
    done = repo.dev("check")
    assert done.returncode == 1
    assert len(repo.calls) == 7
    summary = done.stdout[done.stdout.index("3 of 8 checks failed") :]
    assert [line.split(":")[0] for line in summary.splitlines()[1:]] == ["- format", "- tests", "- plugin manifests"]
    assert "uv run pytest -q tests" in summary


def test_a_tool_that_cant_start_is_one_of_the_failures(repo):
    repo.with_bash()
    done = repo.dev("check")
    assert done.returncode == 1 and "7 of 8 checks failed" in done.stdout
    assert "Traceback" not in done.stderr


def test_a_mistake_in_any_shell_script_is_found(repo):
    repo.stand_in_for_uv()
    repo.with_bash()
    (repo.path / "scripts/last.sh").write_text("if true; then\n")
    done = repo.dev("check")
    assert done.returncode == 1
    assert "1 of 8 checks failed" in done.stdout and "- shell syntax: bash -n scripts/last.sh" in done.stdout


def test_without_bash_only_the_syntax_check_is_skipped(repo):
    repo.stand_in_for_uv()
    done = repo.dev("check")
    assert done.returncode == 0
    assert len(repo.calls) == 7
    assert "skipped shell syntax: bash isn't installed" in done.stdout


@pytest.fixture
def installed_python(repo):
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(repo.path.parent / "venv")], check=True)
    (packages,) = (repo.path.parent / "venv").glob("lib/python*/site-packages")
    (packages / "_editable.pth").write_text(f"{repo.path}\n")
    return repo.path.parent / "venv/bin/python"


@pytest.mark.parametrize("name", ["scripts/argparse.py", "sitecustomize.py", "usercustomize.py"])
def test_an_added_file_cant_replace_the_checks_in_ci(repo, installed_python, name):
    steps = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]["check"]["steps"]
    (command,) = [step["run"].split() for step in steps if "scripts/dev.py" in step.get("run", "")]
    assert command[:3] == ["uv", "run", "python"]
    repo.stand_in_for_uv(failing="pytest")
    repo.with_bash()
    (repo.path / name).write_text("raise SystemExit(0)\n")
    env = os.environ | {"PATH": str(repo.bin)}
    done = subprocess.run([str(installed_python), *command[3:]], cwd=repo.path, env=env, capture_output=True, text=True)
    assert done.returncode == 1 and "1 of 8 checks failed" in done.stdout


def test_format_changes_the_files(repo):
    repo.stand_in_for_uv()
    assert repo.dev("format").returncode == 0
    assert [call["args"] for call in repo.calls] == [["ruff", "format", "."]]


def test_a_failure_is_passed_on(repo):
    repo.stand_in_for_uv(failing="format")
    assert repo.dev("format").returncode == 3


@pytest.mark.parametrize("args", [[], ["nonsense"], ["bump"], ["check", "--quick"]])
def test_a_mistyped_task_starts_nothing(repo, args):
    repo.stand_in_for_uv()
    done = repo.dev(*args)
    assert done.returncode == 2 and "usage: " in done.stderr
    assert not repo.calls


@pytest.fixture
def released(repo):
    shutil.copy(ROOT / "scripts/bump.py", repo.path / "scripts")
    (repo.path / ".claude-plugin").mkdir()
    for name in ("plugin.json", ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json", "gemini-extension.json"):
        (repo.path / name).write_text('{"version": "1.2.3"}\n')
    (repo.path / "CHANGELOG.md").write_text("# Changelog\n\n## Unreleased\n\n- Something new\n", encoding="utf-8")
    return repo


@pytest.mark.parametrize("wanted, version", [("minor", "1.3.0"), ("2.0.1", "2.0.1")])
def test_bump_raises_the_version(released, wanted, version):
    done = released.dev("bump", wanted, path=os.environ["PATH"])
    assert done.returncode == 0, done.stderr
    assert json.loads((released.path / "plugin.json").read_text())["version"] == version
    assert f"## {version} (" in (released.path / "CHANGELOG.md").read_text()


def test_an_unknown_part_is_explained_for_both_ways_to_call_it(released):
    done = released.dev("bump", "tiny", path=os.environ["PATH"])
    assert done.returncode == 1
    assert "dev.py bump patch" in done.stderr and "make bump part=patch" in done.stderr


def test_a_wrong_version_changes_nothing(released):
    done = released.dev("bump", "1.0.0", path=os.environ["PATH"])
    assert done.returncode == 1 and "1.0.0 is not newer than 1.2.3" in done.stderr
    assert json.loads((released.path / "plugin.json").read_text())["version"] == "1.2.3"


@pytest.fixture
def reviewer(repo):
    def git(*args):
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env |= {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
        env |= {f"GIT_{role}_{key}": "test" for role in ("AUTHOR", "COMMITTER") for key in ("NAME", "EMAIL")}
        return subprocess.run(["git", *args], cwd=repo.path, env=env, capture_output=True, text=True, check=True).stdout.strip()

    git("init", "-q", "-b", "main")
    shutil.copytree(ROOT / "scripts/review", repo.path / "scripts/review", ignore=shutil.ignore_patterns("cases", "results", "__pycache__"))
    commits = []
    for text in ("print(1)\n", "print(2)\n"):
        (repo.path / "app.py").write_text(text)
        git("add", "app.py")
        git("commit", "-q", "-m", "Print")
        commits.append(git("rev-parse", "HEAD"))
    case = {"id": "app-01", "set": "tuning", "kind": "real", "base": commits[0], "head": commits[1], "author": "contributor"}
    case |= {"title": "Print more", "body": "", "source": "made up", "expect": {"blocks": False, "bugs": []}}
    folder = repo.path / "scripts/review/evals/cases/tuning/app-01"
    folder.mkdir(parents=True)
    (folder / "case.json").write_text(json.dumps(case))
    executable(repo.bin / "claude", CLAUDE)
    return repo


@pytest.mark.parametrize("confirmation, called", [([], False), (["--confirm"], True)])
def test_review_evals_calls_claude_only_when_confirmed(reviewer, confirmation, called):
    path = os.pathsep.join((str(reviewer.bin), os.environ["PATH"]))
    done = reviewer.dev("review-evals", "--set", "tuning heldout", "--runs", "2", *confirmation, path=path)
    assert "2 reviews: 0 already finished, 2 to run" in done.stdout, done.stderr
    assert (reviewer.bin / "claude-was-called").exists() == called
    assert ("nothing was started: add --confirm to start (confirm=1 with make)" in done.stdout) != called


@needs_make
@pytest.mark.parametrize(
    "call, starts",
    [
        (["check"], "check"),
        (["format"], "format"),
        (["bump", "part=minor"], "bump minor"),
        (["bump", "version=9.9.9"], "bump 9.9.9"),
        (["review-evals", "case=a b"], 'review-evals --case "a b"'),
    ],
)
def test_make_calls_the_script(call, starts):
    shown = subprocess.run(["make", "-n", *call], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    assert f"uv run python -S -P scripts/dev.py {starts}" in [" ".join(line.split()) for line in shown.splitlines()]
