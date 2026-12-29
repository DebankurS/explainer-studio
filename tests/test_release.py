import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
VERSION_FILES = ("plugin.json", ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json", "gemini-extension.json")
OLD = "\n## 0.22.3 (2026-12-01)\n\n### Older\n- Older text\n"
GH = f"""#!{sys.executable}
import json, os, sys
from pathlib import Path
home = Path(__file__).parent
with (home / "gh.jsonl").open("a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
if sys.argv[2] in os.environ.get("GH_FAILS", "").split():
    sys.exit("gh: not today")
if sys.argv[1:3] == ["pr", "create"]:
    print("https://example.invalid/pull/9")
"""


def note(title, text="Something changed"):
    return f"### {title}\n- {text}\n"


class Repo:
    def __init__(self, path, version="0.22.3"):
        self.path, self.bin, self.origin = path / "repo", path / "bin", path / "origin.git"
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        self.env |= {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}"}
        self.env |= {f"GIT_{role}_{key}": "test" for role in ("AUTHOR", "COMMITTER") for key in ("NAME", "EMAIL")}
        template = TEMPLATES / version
        if not template.exists():
            self.build(version)
            shutil.copytree(path, template, symlinks=True)
            return
        shutil.copytree(template, path, symlinks=True, dirs_exist_ok=True)
        self.git("remote", "set-url", "origin", str(self.origin))

    def build(self, version):
        self.path.mkdir()
        self.bin.mkdir()
        (self.bin / "gh").write_text(GH)
        (self.bin / "gh").chmod(0o755)
        self.git("init", "-q", "-b", "main")
        for name in VERSION_FILES:
            self.write(name, json.dumps({"name": "x", "version": version}, indent=2) + "\n")
        self.write("CHANGELOG.md", "# Changelog\n" + OLD.replace("0.22.3", version))
        self.write("changes/README.md", "How to write a note\n")
        self.write("explainer/app.py", "print(1)\n")
        for name in ("release.py", "dev.py"):
            self.write(f"scripts/{name}", (ROOT / "scripts" / name).read_text(encoding="utf-8"))
        self.commit("Start")
        self.git("tag", f"v{version}")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True, env=self.env)
        self.git("remote", "add", "origin", str(self.origin))
        self.publish()

    def git(self, *args, check=True):
        done = subprocess.run(["git", *args], cwd=self.path, env=self.env, capture_output=True, text=True)
        assert not check or done.returncode == 0, done.stderr
        return done.stdout.strip()

    def write(self, name, text):
        (self.path / name).parent.mkdir(parents=True, exist_ok=True)
        (self.path / name).write_text(text, encoding="utf-8")

    def read(self, name):
        return (self.path / name).read_text(encoding="utf-8")

    def commit(self, message="Change"):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def publish(self):
        self.git("push", "-q", "--tags", "origin", "main")

    def branch(self, name, files):
        self.git("checkout", "-q", "-b", name, "main")
        for path, text in files.items():
            self.write(path, text)
        self.commit(name)

    def merge(self, name):
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", f"Merge {name}", name)

    def run(self, *args, **env):
        command = [sys.executable, *args]
        return subprocess.run(command, cwd=self.path, env=self.env | env, capture_output=True, text=True, encoding="utf-8")

    def check(self, base="main"):
        return self.run("scripts/release.py", "check", *(["--base", base] if base else []))

    def release(self, *args, **env):
        return self.run("scripts/dev.py", "release", *args, **env)

    def bring_in_release(self, version):
        self.git("fetch", "-q", "origin")
        self.git("checkout", "-q", "-B", "release", f"origin/release/{version}")

    @property
    def versions(self):
        return {json.loads(self.read(name))["version"] for name in VERSION_FILES}

    @property
    def gh_calls(self):
        log = self.bin / "gh.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


@pytest.fixture(scope="module", autouse=True)
def templates(tmp_path_factory):
    global TEMPLATES
    TEMPLATES = tmp_path_factory.mktemp("templates")


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)


def snapshot(repo):
    files = {
        path: path.read_bytes()
        for folder in (repo.path, repo.origin)
        for path in sorted(folder.rglob("*"))
        if path.is_file() and ".git/" not in path.as_posix()
    }
    return files, repo.git("for-each-ref"), repo.git("status", "--short"), repo.git("worktree", "list")


@pytest.mark.parametrize(
    "version, levels, expected",
    [
        ("0.22.3", ["patch"], "0.22.4"),
        ("0.22.3", ["minor"], "0.23.0"),
        ("0.22.3", ["major"], "0.23.0"),
        ("0.22.3", ["none", "patch", "minor", "patch"], "0.23.0"),
        ("1.4.2", ["patch"], "1.4.3"),
        ("1.4.2", ["minor", "patch"], "1.5.0"),
        ("1.4.2", ["patch", "major", "minor"], "2.0.0"),
    ],
)
def test_the_highest_level_decides_the_version(tmp_path, version, levels, expected):
    repo = Repo(tmp_path, version)
    for number, level in enumerate(levels):
        repo.write(f"changes/change-{number}.{level}.md", note(f"Change {number}"))
    repo.commit()
    repo.publish()
    done = repo.release()
    assert done.returncode == 0, done.stderr
    repo.bring_in_release(expected)
    assert repo.versions == {expected}
    assert repo.read("CHANGELOG.md").startswith(f"# Changelog\n\n## {expected} (")
    assert sorted(path.name for path in (repo.path / "changes").iterdir()) == ["README.md"]
    assert repo.check().returncode == 0


def test_the_changelog_has_the_authors_text_with_breaking_changes_first(repo):
    texts = {
        "changes/a.patch.md": "\n### Fix\n- Naïve “quotes” stay\n\n\n",
        "changes/b.none.md": "Only moves code.\n",
        "changes/z.major.md": note("Breaks"),
        "changes/c.minor.md": note("Feature").rstrip("\n"),
    }
    for name, text in texts.items():
        repo.write(name, text)
    repo.commit()
    repo.publish()
    assert repo.release().returncode == 0
    repo.bring_in_release("0.23.0")
    section = "### Breaks\n- Something changed\n\n### Feature\n- Something changed\n\n### Fix\n- Naïve “quotes” stay\n"
    text = re.sub(r"\(\d{4}-\d\d-\d\d\)", "(today)", repo.read("CHANGELOG.md"), count=1)
    assert text == f"# Changelog\n\n## 0.23.0 (today)\n\n{section}{OLD}"


@pytest.mark.parametrize("names", [[], ["a.none.md"], ["a.none.md", "b.none.md"]])
def test_without_a_visible_change_there_is_nothing_to_release(repo, names):
    for name in names:
        repo.write(f"changes/{name}", "Only moves code.\n")
    repo.commit()
    repo.publish()
    before = snapshot(repo)
    done = repo.release()
    assert done.returncode == 0 and "nothing to release" in done.stdout
    assert snapshot(repo) == before and not repo.gh_calls


def test_version_1_is_made_only_on_request(tmp_path):
    repo = Repo(tmp_path)
    repo.write("changes/a.patch.md", note("Fix"))
    repo.commit()
    repo.publish()
    for wrong in ("0.30.0", "2.0.0", "minor"):
        done = repo.release(wrong)
        assert done.returncode == 1 and "1.0.0" in done.stderr
    assert repo.release("1.0.0").returncode == 0
    repo.bring_in_release("1.0.0")
    assert repo.versions == {"1.0.0"} and repo.check().returncode == 0


def test_after_1_no_version_can_be_chosen(tmp_path):
    repo = Repo(tmp_path, "1.0.0")
    repo.write("changes/a.patch.md", note("Fix"))
    repo.commit()
    repo.publish()
    assert repo.release("1.0.0").returncode == 1


def test_a_release_is_a_pull_request_that_merges_itself(repo):
    repo.write("changes/a.patch.md", note("Fix"))
    repo.commit()
    repo.publish()
    repo.git("checkout", "-q", "-b", "my-work")
    repo.write("explainer/app.py", "unfinished\n")
    local = repo.git("status", "--short"), repo.git("branch"), repo.git("rev-parse", "HEAD")
    done = repo.release()
    assert done.returncode == 0, done.stderr
    assert "https://example.invalid/pull/9" in done.stdout
    assert (repo.git("status", "--short"), repo.git("branch"), repo.git("rev-parse", "HEAD")) == local
    assert len(repo.git("worktree", "list").splitlines()) == 1
    create, merge = repo.gh_calls
    assert create[:2] == ["pr", "create"] and "Release 0.22.4" in create
    assert create[create.index("--head") + 1] == "release/0.22.4" and create[create.index("--base") + 1] == "main"
    assert merge[:3] == ["pr", "merge", "https://example.invalid/pull/9"] and {"--auto", "--merge"} <= set(merge)


def test_a_release_uses_the_newest_main_on_github(repo):
    repo.branch("fix", {"changes/a.patch.md": note("Fix")})
    repo.merge("fix")
    repo.publish()
    repo.git("reset", "-q", "--hard", "HEAD^1")
    assert "0.22.3 -> 0.22.4" in repo.release("--dry-run").stdout


def test_a_dry_run_shows_the_release_and_changes_nothing(repo):
    repo.write("changes/a.minor.md", note("A new thing"))
    repo.commit()
    repo.publish()
    before = snapshot(repo)
    done = repo.release("--dry-run")
    assert done.returncode == 0
    assert "0.22.3 -> 0.23.0" in done.stdout and "### A new thing\n- Something changed" in done.stdout
    assert snapshot(repo) == before and not repo.gh_calls


@pytest.mark.parametrize("name", ["tempfile.py", "datetime.py", "argparse.py", "subprocess.py"])
def test_an_added_file_cant_run_during_a_release(repo, name):
    documented = "uv run python -S -P scripts/dev.py release"
    assert documented in (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    repo.write("changes/a.patch.md", note("Fix"))
    repo.commit()
    repo.publish()
    repo.write(f"scripts/{name}", "raise SystemExit('the added file ran')\n")
    done = repo.run(*documented.split()[3:], "--dry-run")
    assert done.returncode == 0 and "0.22.3 -> 0.22.4" in done.stdout, done.stderr


def test_only_one_release_at_a_time(repo):
    repo.write("changes/a.patch.md", note("Fix"))
    repo.commit()
    repo.publish()
    assert repo.release().returncode == 0
    done = repo.release()
    assert done.returncode == 1 and "release/0.22.4" in done.stderr
    assert len(repo.gh_calls) == 2


def test_a_merged_release_whose_branch_was_kept_doesnt_block_the_next(repo):
    repo.write("changes/a.patch.md", note("Fix"))
    repo.commit()
    repo.publish()
    assert repo.release().returncode == 0
    repo.bring_in_release("0.22.4")
    repo.merge("release")
    repo.git("tag", "v0.22.4")
    repo.write("changes/b.patch.md", note("Another fix"))
    repo.commit()
    repo.publish()
    done = repo.release()
    assert done.returncode == 0, done.stderr
    assert "0.22.4 -> 0.22.5" in done.stdout


def test_a_release_waits_for_the_tag_of_the_last_one(repo):
    repo.write("changes/a.patch.md", note("Fix"))
    repo.commit()
    repo.publish()
    repo.git("push", "-q", "origin", ":refs/tags/v0.22.3")
    done = repo.release()
    assert done.returncode == 1 and "v0.22.3" in done.stderr
    assert not repo.gh_calls


@pytest.mark.parametrize("step, expected", [("create", "release/0.22.4"), ("merge", "https://example.invalid/pull/9")])
def test_a_step_github_refuses_says_what_is_left(repo, step, expected):
    repo.write("changes/a.patch.md", note("Fix"))
    repo.commit()
    repo.publish()
    done = repo.release(GH_FAILS=step)
    assert done.returncode == 1 and expected in done.stderr and "Traceback" not in done.stderr
    assert len(repo.git("worktree", "list").splitlines()) == 1


def test_several_branches_with_notes_merge_without_a_conflict(repo):
    for name, level in (("one", "patch"), ("two", "minor"), ("three", "patch"), ("four", "none")):
        repo.branch(name, {f"changes/{name}.{level}.md": note(name), f"explainer/{name}.py": "x = 1\n"})
        assert repo.check().returncode == 0
    for name in ("one", "two", "three", "four"):
        repo.merge(name)
        done = repo.check("HEAD^1")
        assert done.returncode == 0, done.stderr
    repo.publish()
    assert "0.22.3 -> 0.23.0" in repo.release("--dry-run").stdout


def test_a_note_merged_during_a_release_waits_for_the_next_one(repo):
    repo.branch("late", {"changes/late.minor.md": note("Late"), "explainer/late.py": "x = 1\n"})
    repo.git("checkout", "-q", "main")
    repo.write("changes/early.patch.md", note("Early"))
    repo.commit()
    repo.publish()
    assert repo.release().returncode == 0
    repo.merge("late")
    repo.publish()
    repo.bring_in_release("0.22.4")
    repo.git("merge", "-q", "-m", "Update branch", "main")
    assert repo.check().returncode == 0
    repo.merge("release")
    assert repo.check("HEAD^1").returncode == 0
    assert repo.versions == {"0.22.4"} and "Late" not in repo.read("CHANGELOG.md")
    repo.git("tag", "v0.22.4")
    repo.git("push", "-q", "origin", ":refs/heads/release/0.22.4")
    repo.publish()
    done = repo.release("--dry-run")
    assert "0.22.4 -> 0.23.0" in done.stdout and "### Late" in done.stdout and "Early" not in done.stdout


@pytest.mark.parametrize("names", [VERSION_FILES, VERSION_FILES[:1], VERSION_FILES[3:]])
@pytest.mark.parametrize("extra", [{}, {"changes/a.patch.md": note("Fix")}])
def test_a_hand_edited_version_is_refused(repo, names, extra):
    repo.branch("hand", extra)
    for name in names:
        repo.write(name, repo.read(name).replace("0.22.3", "0.22.4"))
    repo.write("CHANGELOG.md", f"# Changelog\n\n## 0.22.4 (2026-12-02)\n\n{note('Fix')}{OLD}")
    repo.commit()
    done = repo.check()
    assert done.returncode == 1 and "by hand" in done.stderr and "changes/README.md" in done.stderr


def edit(name, old, new):
    return lambda repo: repo.write(name, repo.read(name).replace(old, new))


@pytest.mark.parametrize(
    "change",
    [
        edit("CHANGELOG.md", "### Fix", "### Better words"),
        edit("CHANGELOG.md", "Older text", "Rewritten history"),
        edit("CHANGELOG.md", "0.22.4 (", "0.22.4 - "),
        edit("plugin.json", '"name": "x"', '"name": "y"'),
        edit("gemini-extension.json", "0.22.4", "0.22.5"),
        lambda repo: [edit(name, "0.22.4", "0.23.0")(repo) for name in (*VERSION_FILES, "CHANGELOG.md")],
        lambda repo: [edit(name, "0.22.4", "0.22.3")(repo) for name in VERSION_FILES],
        lambda repo: repo.write("explainer/app.py", "print(2)\n"),
        lambda repo: repo.write("tests/test_extra.py", "\n"),
        lambda repo: repo.write("changes/new.patch.md", note("Not from main")),
        lambda repo: repo.write("changes/a.patch.md", note("Fix")),
    ],
)
def test_a_changed_release_is_refused(repo, change):
    repo.write("changes/a.patch.md", note("Fix"))
    repo.commit()
    repo.publish()
    assert repo.release().returncode == 0
    repo.bring_in_release("0.22.4")
    assert repo.check().returncode == 0
    change(repo)
    repo.commit()
    done = repo.check()
    assert done.returncode == 1 and "Traceback" not in done.stderr


SHIPPED = ["explainer/app.py", "Makefile", "skills/a/SKILL.md", "docs/agents/manim.md", "AGENTS.md", "scripts/narrate.sh", "new/a.txt"]
SHIPPED += ["CHANGELOG.md", "tests.py", "README.md.txt"]
NOT_SHIPPED = ["tests/test_a.py", ".github/workflows/a.yml", ".claude/skills/a/SKILL.md", "scripts/review/gate.py", "README.md"]
NOT_SHIPPED += ["CONTRIBUTING.md", "docs/STYLES.md", "scripts/dev.py", "scripts/check_manifests.py", "changes/README.md"]


@pytest.mark.parametrize("path, needed", [(path, True) for path in SHIPPED] + [(path, False) for path in NOT_SHIPPED])
def test_only_shipped_files_need_a_note(repo, path, needed):
    text = repo.read(path) if (repo.path / path).exists() else ""
    repo.branch("work", {path: text + "\n"})
    done = repo.check()
    assert done.returncode == (1 if needed else 0), done.stderr
    if not needed:
        return
    assert path in done.stderr and "changes/README.md" in done.stderr
    repo.write("changes/reason.none.md", "Only moves code.\n")
    assert repo.check().returncode == 0


def test_a_deleted_or_renamed_shipped_file_needs_a_note(repo):
    repo.git("checkout", "-q", "-b", "work")
    (repo.path / "tests").mkdir()
    repo.git("mv", "explainer/app.py", "tests/app.py")
    repo.commit()
    assert "explainer/app.py" in repo.check().stderr


def test_undoing_an_unreleased_change_removes_its_note(repo):
    repo.branch("fix", {"changes/fix.patch.md": note("Fix"), "explainer/app.py": "print(2)\n"})
    repo.merge("fix")
    repo.git("checkout", "-q", "-b", "undo")
    repo.git("revert", "--no-edit", "-m", "1", "HEAD")
    assert not (repo.path / "changes/fix.patch.md").exists()
    done = repo.check()
    assert done.returncode == 0, done.stderr


def test_main_moving_on_doesnt_count_as_the_authors_change(repo):
    repo.branch("docs", {"docs/STYLES.md": "New\n"})
    repo.branch("other", {"explainer/other.py": "x = 1\n", "changes/other.patch.md": note("Other")})
    repo.merge("other")
    repo.git("checkout", "-q", "docs")
    assert repo.check().returncode == 0


@pytest.mark.parametrize(
    "name, text, expected",
    [
        ("a.md", note("Fix"), "level"),
        ("a.tiny.md", note("Fix"), "level"),
        ("a.patch.txt", note("Fix"), "level"),
        ("A Fix.patch.md", note("Fix"), "level"),
        ("sub/a.patch.md", note("Fix"), "level"),
        ("a.patch.md", "", "text"),
        ("a.none.md", " \n", "text"),
        ("a.patch.md", "- No heading\n", "###"),
        ("a.patch.md", "### Only a heading\n", "###"),
        ("a.patch.md", "### Fix\n- One\n\n## 9.9.9 (2026-01-01)\n", "##"),
        ("a.patch.md", "### Fix\n- One\n# Big\n", "##"),
    ],
)
def test_a_bad_note_is_explained(repo, name, text, expected):
    repo.branch("work", {f"changes/{name}": text})
    for base in ("main", None):
        done = repo.check(base)
        assert done.returncode == 1 and f"changes/{name}" in done.stderr and expected in done.stderr
    repo.merge("work")
    repo.publish()
    assert repo.release().returncode == 1 and not repo.gh_calls


def test_a_note_cant_be_a_link_to_another_file(repo, tmp_path):
    (tmp_path / "private.md").write_text(note("Private"))
    repo.git("checkout", "-q", "-b", "work")
    (repo.path / "changes/a.patch.md").symlink_to(tmp_path / "private.md")
    repo.commit()
    done = repo.check()
    assert done.returncode == 1 and "plain text" in done.stderr
    repo.merge("work")
    repo.publish()
    done = repo.release("--dry-run")
    assert done.returncode == 1 and "Private" not in done.stdout + done.stderr


CI = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]


def test_ci_checks_the_note_in_the_required_job():
    steps = CI["check"]["steps"]
    (step,) = [step for step in steps if "release.py" in step.get("run", "")]
    assert step["run"] == "uv run python -S -P scripts/release.py check --base HEAD^1"
    assert "github.event_name == 'pull_request'" in step["if"]
    (checkout,) = [step for step in steps if step.get("uses", "").startswith("actions/checkout@")]
    assert checkout["with"] == {"persist-credentials": False, "fetch-depth": 2}


@pytest.mark.skipif(not (shutil.which("bash") and shutil.which("jq")), reason="needs bash and jq")
@pytest.mark.parametrize("state", ["new", "released", "empty"])
def test_the_github_release_shows_the_changelog_text(repo, state):
    (step,) = [step for step in CI["release"]["steps"] if "run" in step]
    assert "scripts/" not in step["run"] and "python" not in step["run"]
    repo.write("changes/a.patch.md", note("Fix", "Handles `$HOME` and \\n"))
    repo.commit()
    repo.publish()
    assert repo.release().returncode == 0
    repo.bring_in_release("0.22.4")
    if state == "released":
        repo.git("tag", "v0.22.4")
        repo.git("push", "-q", "--tags")
    if state == "empty":
        repo.write("CHANGELOG.md", repo.read("CHANGELOG.md").replace(note("Fix", "Handles `$HOME` and \\n"), ""))
    (repo.bin / "gh.jsonl").unlink()
    env = repo.env | {"GITHUB_SHA": "abc", "GITHUB_STEP_SUMMARY": str(repo.bin / "summary")}
    done = subprocess.run(["bash", "-e", "-c", step["run"]], cwd=repo.path, env=env, capture_output=True, text=True)
    assert done.returncode == (1 if state == "empty" else 0), done.stderr
    if state != "new":
        assert not repo.gh_calls
        return
    (call,) = repo.gh_calls
    assert call[:3] == ["release", "create", "v0.22.4"] and call[call.index("--target") + 1] == "abc"
    assert call[call.index("--notes") + 1].strip() == note("Fix", "Handles `$HOME` and \\n").strip()


@pytest.mark.parametrize("heading, fine", [("## 0.22.3 (2026-12-01)", True), ("## 0.22.2 (2026-12-01)", False), ("## Unreleased", False)])
def test_the_manifest_check_compares_the_changelog(repo, heading, fine):
    for name in (*VERSION_FILES, "assets/icon.png", "scripts/check_manifests.py"):
        (repo.path / name).parent.mkdir(exist_ok=True)
        shutil.copy(ROOT / name, repo.path / name)
    current = json.loads(repo.read("plugin.json"))["version"]
    repo.write("CHANGELOG.md", f"# Changelog\n\n{heading.replace('0.22.3', current)}\n\n- Text\n")
    done = repo.run("scripts/check_manifests.py")
    assert (done.returncode == 0) == fine, done.stderr
    assert fine or "CHANGELOG.md" in done.stderr
