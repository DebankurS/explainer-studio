import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8"))
JOB = WORKFLOW["jobs"]["release"]
SCRIPT = JOB["steps"][-1]["run"]
MANIFESTS = ("plugin.json", ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json", "gemini-extension.json")
GH = f"""#!{sys.executable}
import json, subprocess, sys
from datetime import datetime
from pathlib import Path
home, args = Path(__file__).parent, sys.argv[1:]
state = json.loads((home / "github.json").read_text())
if state["broken"] and state["broken"] in " ".join(args):
    sys.exit("gh: not today")
if args[:2] == ["release", "create"]:
    tags = subprocess.run(["git", "ls-remote", "--tags", "origin", args[2]], capture_output=True, text=True, check=True).stdout
    if not tags:
        sys.exit("gh: no such tag")
    state["releases"].append(args[2:])
    (home / "github.json").write_text(json.dumps(state))
    sys.exit()
if args[:2] == ["auth", "setup-git"]:
    sys.exit()
if args[:2] == ["release", "view"]:
    answer = {{"tagName": state["releases"][-1][0]}}
elif args[1] == "graphql":
    fields = dict(field.split("=", 1) for flag, field in zip(args, args[1:]) if flag == "-f")
    if "itemTypes: RENAMED_TITLE_EVENT, since: $date, first: 1" not in fields["query"]:
        sys.exit("gh: this stand-in only knows the first new title since a date")
    pulls = []
    for pull in state["pulls"]:
        if fields["merge"] in pull["commits"]:
            since = datetime.fromisoformat(fields["date"])
            renames = [{{"previousTitle": old}} for date, old in pull["renames"] if datetime.fromisoformat(date) > since]
            pulls.append({{"title": pull["title"], "mergeCommit": pull["mergeCommit"], "timelineItems": {{"nodes": renames[:1]}}}})
    answer = {{"data": {{"repository": {{"object": {{"oid": fields["merge"], "associatedPullRequests": {{"nodes": pulls}}}}}}}}}}
elif args[1].endswith("/check-runs?check_name=check"):
    answer = {{"check_runs": [{{"conclusion": conclusion}} for conclusion in state["checks"]]}}
else:
    sys.exit(f"gh: unexpected {{args}}")
sys.exit(subprocess.run(["jq", "-r", args[args.index("--jq") + 1]], input=json.dumps(answer), text=True).returncode)
"""
BEFORE, AFTER, LATER = "2020-01-01T00:00:00Z", "2100-01-01T00:00:00Z", "2100-01-02T00:00:00Z"

pytestmark = pytest.mark.skipif(not (shutil.which("bash") and shutil.which("jq")), reason="needs bash and jq")


class Project:
    def __init__(self, path, version):
        self.path, self.origin, self.bin, self.last = path, path / "origin.git", path / "bin", f"v{version}"
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        self.env |= {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}"}
        self.env |= {"GITHUB_REPOSITORY": "someone/project", "GH_TOKEN": "not-a-token", "RUNNER_TEMP": str(path)}
        self.env |= {"GITHUB_STEP_SUMMARY": str(path / "summary.md")}
        self.work = path / "work"
        self.runs = 0
        self.bin.mkdir()
        (self.bin / "gh").write_text(GH)
        (self.bin / "gh").chmod(0o755)
        self.github = {"releases": [[self.last]], "pulls": [], "checks": ["success"], "broken": ""}
        self.work.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Someone")
        self.git("config", "user.email", "someone@example.invalid")
        for name in MANIFESTS:
            (self.work / name).parent.mkdir(exist_ok=True)
            shutil.copy(ROOT / name, self.work / name)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "Start")
        self.git("tag", self.last)
        self.git("init", "-q", "--bare", "-b", "main", str(self.origin))
        self.git("remote", "add", "origin", str(self.origin))
        self.git("push", "-q", "origin", "main", self.last)

    def git(self, *args, cwd=None):
        done = subprocess.run(["git", *args], cwd=cwd or self.work, env=self.env, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    @property
    def github(self):
        return json.loads((self.bin / "github.json").read_text())

    @github.setter
    def github(self, state):
        (self.bin / "github.json").write_text(json.dumps(state))

    def change(self, **state):
        self.github = self.github | state

    def merge(self, title, commit="Change something", squash=False, renames=()):
        self.git("switch", "-q", "-c", "topic")
        self.git("commit", "-q", "--allow-empty", "-m", commit)
        self.git("switch", "-q", "main")
        how = ["--ff-only"] if squash else ["--no-ff", "-m", "Merge pull request #1 from someone/topic"]
        self.git("merge", "-q", *how, "topic")
        self.git("branch", "-q", "-D", "topic")
        self.git("push", "-q", "origin", "main")
        merge = self.git("rev-parse", "HEAD")
        self.add_pull(title, merge, [merge], renames)

    def add_pull(self, title, merge, commits, renames=()):
        pull = {"title": title, "mergeCommit": {"oid": merge}, "commits": commits, "renames": renames}
        self.change(pulls=[*self.github["pulls"], pull])

    def release(self):
        self.runs += 1
        checkout = self.path / f"checkout{self.runs}"
        self.git("clone", "-q", str(self.origin), str(checkout))
        script = self.path / "script.sh"
        script.write_text(SCRIPT)
        return subprocess.run(["bash", "-e", str(script)], cwd=checkout, env=self.env, capture_output=True, text=True)

    @property
    def tags(self):
        return self.git("tag", cwd=self.origin).split()

    @property
    def released(self):
        return [release[0] for release in self.github["releases"][1:]]


@pytest.fixture
def project(tmp_path):
    return Project(tmp_path, "0.30.0")


@pytest.mark.parametrize(
    ("last", "titles", "version"),
    [
        ("0.30.0", ["Fix the subtitle timing"], "0.30.1"),
        ("0.30.9", ["fix: the subtitle timing", "docs(readme): shorter"], "0.30.10"),
        ("0.30.4", ["feat: add vertical videos"], "0.31.0"),
        ("1.4.2", ["feat(render): add vertical videos"], "1.5.0"),
        ("0.30.4", ["feat!: remove the old commands"], "1.0.0"),
        ("1.4.2", ["refactor(cli)!: rename the options"], "2.0.0"),
        ("1.4.2", ["Fix one", "feat: add two", "Fix three"], "1.5.0"),
        ("1.4.2", ["feat: add one", "fix!: change two", "Fix three"], "2.0.0"),
        ("1.4.2", ["Explain feat: and feat!: titles", "feature: one", "It works!"], "1.4.3"),
    ],
)
def test_the_biggest_change_decides_the_version(tmp_path, last, titles, version):
    project = Project(tmp_path, last)
    for title in titles:
        project.merge(title)
    done = project.release()
    assert done.returncode == 0, done.stderr
    assert project.released == [f"v{version}"]
    assert project.tags == sorted([f"v{last}", f"v{version}"])


@pytest.mark.parametrize("squash", [False, True])
def test_only_the_title_counts(project, squash):
    project.merge("Fix the subtitle timing", commit="feat!: a commit inside the pull request", squash=squash)
    assert project.release().returncode == 0
    assert project.released == ["v0.30.1"]


@pytest.mark.parametrize("squash", [False, True])
@pytest.mark.parametrize(
    ("title", "renames", "version"),
    [
        ("feat!: chosen later", [(AFTER, "Fix one")], "v0.30.1"),
        ("feat!: chosen later", [(BEFORE, "feat: first"), (AFTER, "Fix one"), (LATER, "feat: second")], "v0.30.1"),
        ("Fix one", [(AFTER, "feat: add one")], "v0.31.0"),
        ("feat: add one", [(BEFORE, "Fix one")], "v0.31.0"),
        ("Fix one", [(BEFORE, "feat!: add one")], "v0.30.1"),
    ],
)
def test_the_title_counts_as_it_was_when_merged(project, squash, title, renames, version):
    project.merge(title, squash=squash, renames=renames)
    done = project.release()
    assert done.returncode == 0, done.stderr
    assert project.released == [version]


def test_another_pull_request_with_the_same_commit_doesnt_count(project):
    project.merge("Fix one")
    project.add_pull("feat!: not merged here", None, [project.git("rev-parse", "HEAD")])
    assert project.release().returncode == 0
    assert project.released == ["v0.30.1"]


def test_only_the_tagged_copy_holds_the_version(project):
    project.merge("feat: add vertical videos")
    main = project.git("rev-parse", "main")
    assert project.release().returncode == 0
    assert project.git("rev-parse", "main", cwd=project.origin) == main
    assert project.git("rev-parse", "v0.31.0^", cwd=project.origin) == main
    assert project.git("diff", "--name-only", "main", "v0.31.0", cwd=project.origin) == "gemini-extension.json"
    placeholder = json.loads((ROOT / "gemini-extension.json").read_text(encoding="utf-8"))
    tagged = json.loads(project.git("show", "v0.31.0:gemini-extension.json", cwd=project.origin))
    assert placeholder["version"] == "0.0.0"
    assert tagged == placeholder | {"version": "0.31.0"}
    for name in MANIFESTS[:3]:
        assert '"version"' not in project.git("show", f"v0.31.0:{name}", cwd=project.origin)


def test_github_writes_the_notes_since_the_last_release(project):
    project.merge("Fix the subtitle timing")
    assert project.release().returncode == 0
    options = project.github["releases"][-1]
    assert options == ["v0.30.1", "--verify-tag", "--title", "v0.30.1", "--generate-notes", "--notes-start-tag", "v0.30.0"]


def test_nothing_is_released_until_something_is_merged(project):
    done = project.release()
    assert done.returncode == 0 and "Nothing was merged since v0.30.0" in done.stdout
    project.merge("Fix one")
    assert project.release().returncode == 0
    done = project.release()
    assert done.returncode == 0 and "Nothing was merged since v0.30.1" in done.stdout
    project.merge("Fix two")
    assert project.release().returncode == 0
    assert project.released == ["v0.30.1", "v0.30.2"]


@pytest.mark.parametrize("checks", [["failure"], ["cancelled"], [None], []])
def test_a_check_that_didnt_pass_stops_the_release_until_it_does(project, checks):
    project.merge("Fix the subtitle timing")
    project.change(checks=checks)
    done = project.release()
    assert done.returncode == 1 and "::error::The check job hasn't passed" in done.stdout
    assert project.tags == ["v0.30.0"] and project.released == []
    project.change(checks=["success"])
    assert project.release().returncode == 0
    assert project.released == ["v0.30.1"]


@pytest.mark.parametrize("broken", ["release view", "check-runs", "graphql", "auth setup-git"])
def test_when_github_doesnt_answer_nothing_is_released(project, broken):
    project.merge("feat: add vertical videos")
    project.change(broken=broken)
    assert project.release().returncode != 0
    assert project.tags == ["v0.30.0"] and project.released == []


def test_a_tag_without_a_release_gets_one_the_next_time(project):
    project.merge("Fix the subtitle timing")
    project.change(broken="release create")
    assert project.release().returncode != 0
    assert project.tags == ["v0.30.0", "v0.30.1"] and project.released == []
    project.change(broken="")
    assert project.release().returncode == 0
    assert project.tags == ["v0.30.0", "v0.30.1"] and project.released == ["v0.30.1"]


@pytest.mark.parametrize("wrong", ["parent", "files"])
def test_a_tag_made_by_something_else_isnt_released(project, wrong):
    if wrong == "parent":
        project.git("switch", "-q", "--orphan", "elsewhere")
        project.git("commit", "-q", "--allow-empty", "-m", "Elsewhere")
    else:
        project.merge("Fix one")
        project.git("switch", "-q", "-c", "elsewhere")
        (project.work / "extra.txt").write_text("extra\n")
    manifest = project.work / "gemini-extension.json"
    manifest.write_text('{"version": "0.30.1"}')
    project.git("add", "-A")
    project.git("commit", "-q", "-m", "Release 0.30.1")
    project.git("push", "-q", "origin", "HEAD:refs/tags/v0.30.1")
    project.git("switch", "-q", "main")
    if wrong == "parent":
        project.merge("Fix one")
    done = project.release()
    assert done.returncode == 1 and "::error::v0.30.1 already exists" in done.stdout
    assert project.released == []


def test_a_title_is_never_run_as_code(project):
    project.merge("feat: $(touch ran) `touch ran` \"; touch ran; ' * %s \\n")
    assert project.release().returncode == 0
    assert project.released == ["v0.31.0"]
    assert not list(project.path.rglob("ran"))
    assert "${{" not in SCRIPT


def test_the_job_runs_on_main_with_only_the_rights_it_needs():
    assert WORKFLOW["permissions"] == {} and WORKFLOW["concurrency"] == "release"
    assert JOB["permissions"] == {"contents": "write", "checks": "read", "pull-requests": "read"}
    assert JOB["if"] == "github.ref == 'refs/heads/main'"
    assert set(WORKFLOW[True]) == {"schedule", "workflow_dispatch"}
