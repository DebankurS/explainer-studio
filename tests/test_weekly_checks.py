import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from datetime import timedelta
from pathlib import Path

import pytest
import yaml
from packaging.specifiers import SpecifierSet
from test_bots_limits import NOW, OWNER, REPO, STRANGER, github, when  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts/bots"), str(ROOT / "scripts/review")]

import draft_video  # noqa: E402
import packages  # noqa: E402
import reminders  # noqa: E402
from github_api import SECONDS  # noqa: E402
from status import GITHUB_ACTIONS  # noqa: E402

TEXT = (ROOT / ".github/workflows/weekly-checks.yml").read_text()
FLOW = yaml.safe_load(TEXT)
JOBS = FLOW["jobs"]
SETTINGS = json.loads((ROOT / "scripts/bots/settings.json").read_text())
CI = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())["jobs"]["check"]["steps"]


def steps(job, action):
    return [step for step in JOBS[job]["steps"] if step.get("uses", "").startswith(f"{action}@")]


def place(job, name):
    (found,) = [number for number, step in enumerate(JOBS[job]["steps"]) if step.get("name") == name]
    return found


def bash(script, cwd=ROOT, **env):
    env = {"PATH": os.environ["PATH"]} | {name: str(value) for name, value in env.items()}
    return subprocess.run(["bash", "-eo", "pipefail", "-c", script], cwd=cwd, env=env, capture_output=True, text=True)


def test_it_runs_weekly_and_by_hand():
    triggers = FLOW[True]
    assert set(triggers) == {"schedule", "workflow_dispatch"}
    ((cron,),) = [[entry["cron"] for entry in triggers["schedule"]]]
    assert re.fullmatch(r"[1-9]\d? \d+ \* \* [0-6]", cron)
    fail = triggers["workflow_dispatch"]["inputs"]["fail"]
    assert fail["type"] == "choice" and fail["default"] == "none" and fail["options"] == ["none", *JOBS]


def test_it_has_no_secret_no_write_access_and_cant_write_a_cache():
    assert FLOW["permissions"] == {} and FLOW["cache-mode"] == "read"
    rights = {name: job["permissions"] for name, job in JOBS.items()}
    read = {"contents": "read"}
    assert rights == {"newest-packages": read, "make-a-video": read, "reminders": read | {"actions": "read", "issues": "read"}}
    assert not re.search(r"\bsecrets\b", TEXT)
    for name, job in JOBS.items():
        assert not {"environment", "cache-mode"} & set(job) and job["timeout-minutes"] <= 30
        assert all(step["with"]["enable-cache"] is False for step in steps(name, "astral-sh/setup-uv"))
        (checkout,) = steps(name, "actions/checkout")
        assert checkout["with"]["persist-credentials"] is False
        assert not steps(name, "actions/cache")
    assert TEXT.count("github.token") == 1 and "github.token" in json.dumps(JOBS["reminders"])


def test_a_failing_step_fails_its_job_and_no_check_is_left_out():
    assert FLOW["defaults"] == {"run": {"shell": "bash"}}
    assert "continue-on-error" not in TEXT
    conditions = set()
    for name, job in JOBS.items():
        assert not {"if", "needs", "defaults"} & set(job), name
        assert not any("shell" in step for step in job["steps"]), name
        conditions |= {(name, step.get("name", "upload")) for step in job["steps"] if "if" in step}
    on_purpose = {(name, "Fail on purpose") for name in JOBS}
    assert conditions == on_purpose | {("make-a-video", "Make and draft a Remotion video"), ("reminders", "upload")}


def test_every_action_is_pinned_and_nothing_is_filled_into_a_script():
    lines = [line.strip().removeprefix("- ") for line in TEXT.splitlines() if re.search(r"\buses:", line)]
    known = "".join((ROOT / f".github/workflows/{name}.yml").read_text() for name in ("ci", "pr-review"))
    assert lines and all(re.fullmatch(r"uses: [\w./-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+", line) and line in known for line in lines)
    assert not any("${{" in step.get("run", "") for job in JOBS.values() for step in job["steps"])


@pytest.mark.parametrize("job", JOBS)
def test_a_job_can_fail_on_purpose_in_a_step_of_its_own(job):
    step = JOBS[job]["steps"][place(job, "Fail on purpose")]
    assert step["if"] == f"inputs.fail == '{job}'"
    done = bash(step["run"])
    assert done.returncode == 1 and f"fail={job}" in done.stdout


def test_the_lists_are_saved_also_when_the_job_fails():
    for job, name in (("newest-packages", "packages.json"), ("reminders", "reminders.json")):
        (upload,) = steps(job, "actions/upload-artifact")
        path = f"${{{{ runner.temp }}}}/{name}"
        assert upload["with"] == {
            **{"name": name, "path": path, "if-no-files-found": "error"},
            **{"overwrite": True, "retention-days": 7},
        }
        assert JOBS[job]["steps"].index(upload) < place(job, "Fail on purpose")
    assert upload["if"] == "success() || (failure() && steps.reminders.conclusion == 'failure')"
    assert not steps("make-a-video", "actions/upload-artifact")


def test_the_list_of_packages_is_saved_before_their_code_runs():
    (upload,) = steps("newest-packages", "actions/upload-artifact")
    saved = JOBS["newest-packages"]["steps"].index(upload)
    assert place("newest-packages", "List what changed") < saved < place("newest-packages", "Install")
    before = "\n".join(step.get("run", "") for step in JOBS["newest-packages"]["steps"][:saved])
    assert "uv run" not in before and "uv sync" not in before


def test_the_newest_packages_get_the_same_check_as_a_pull_request():
    ours = {step["name"]: step for step in JOBS["newest-packages"]["steps"] if "name" in step}
    theirs = {step["name"]: step for step in CI if "name" in step}
    assert {name: ours[name] for name in theirs} == theirs
    names = list(ours)
    assert names.index("Choose the newest version of every package") < names.index("Install") < names.index("Check")
    assert "git commit" not in TEXT and "git push" not in TEXT


def test_kokoro_gets_its_newest_packages_on_the_worker_too():
    name = "Take the newest Kokoro for the GPU worker too"
    command = JOBS["newest-packages"]["steps"][place("newest-packages", name)]["run"]
    sys.path.insert(0, str(ROOT / "voice_kit"))
    from made_by import KOKORO_PACKAGES

    words = command.split()
    assert words[:4] == ["uv", "lock", "--project", "gpu"] and words[4] == "--python"
    needs = tomllib.loads((ROOT / "gpu/pyproject.toml").read_text())["project"]["requires-python"]
    assert SpecifierSet(needs).contains(words[5])
    assert words[6:] == [word for package in KOKORO_PACKAGES for word in ("--upgrade-package", package)]
    (upload,) = steps("newest-packages", "actions/upload-artifact")
    saved = JOBS["newest-packages"]["steps"].index(upload)
    assert saved < place("newest-packages", name) < place("newest-packages", "Install") < place("newest-packages", "Check")
    assert "gpu" not in "".join(step.get("run", "") for step in JOBS["newest-packages"]["steps"] if step.get("name") != name)


def lock(path, *found):
    path.write_text("version = 1\n" + "".join(f'[[package]]\nname = "{name}"\nversion = "{version}"\n' for name, version in found))
    return path


def test_the_steps_of_the_workflow_list_what_changed(tmp_path):
    work, temp, tools = tmp_path / "work", tmp_path / "temp", tmp_path / "bin"
    for folder in (work, temp, tools):
        folder.mkdir()
    lock(work / "uv.lock", ("manim", "0.22.1"), ("gone", "1.0"), ("same", "2.0"))
    lock(tmp_path / "newer.lock", ("manim", "0.23.0"), ("added", "3.0b1"), ("same", "2.0"))
    (work / "scripts").symlink_to(ROOT / "scripts")
    (tools / "uv").write_text(f'#!/bin/sh\n[ "$*" = "lock --upgrade" ] && cp "{tmp_path}/newer.lock" uv.lock\n')
    (tools / "python3").symlink_to(sys.executable)
    (tools / "uv").chmod(0o755)
    first = place("newest-packages", "Choose the newest version of every package")
    env = {"PATH": f"{tools}:{os.environ['PATH']}", "RUNNER_TEMP": temp, "GITHUB_STEP_SUMMARY": tmp_path / "summary"}
    for step in JOBS["newest-packages"]["steps"][first : first + 2]:
        done = bash(step["run"], cwd=work, **env)
        assert done.returncode == 0, done.stderr
    assert json.loads((temp / "packages.json").read_text()) == [
        {"name": "added", "old": None, "new": "3.0b1"},
        {"name": "gone", "old": "1.0", "new": None},
        {"name": "manim", "old": "0.22.1", "new": "0.23.0"},
    ]
    assert "`manim`: 0.22.1 to 0.23.0" in done.stdout and done.stdout == (tmp_path / "summary").read_text()


def test_a_package_can_have_several_versions(tmp_path):
    old = packages.read_versions(lock(tmp_path / "old", ("numpy", "1.0"), ("numpy", "2.0")))
    new = packages.read_versions(lock(tmp_path / "new", ("numpy", "2.0"), ("numpy", "3.0"), ("numpy", "4.0")))
    assert packages.compare(old, new) == [{"name": "numpy", "old": "1.0", "new": "3.0"}, {"name": "numpy", "old": None, "new": "4.0"}]
    assert packages.compare(old, old) == []


@pytest.mark.parametrize(
    "text",
    ["", "version = 1", "package = []", "not toml", '[[package]]\nname = "manim"']
    + [f'[[package]]\nname = "{name}"\nversion = "{version}"' for name, version in (("a b", "1"), ("a", "::error::"), ("a", "1\\n2"))],
)
def test_a_lock_file_that_cant_be_read_fails(tmp_path, monkeypatch, text):
    good, bad, out = lock(tmp_path / "good", ("manim", "1.0")), tmp_path / "bad", tmp_path / "out"
    bad.write_text(text)
    for old, new in ((good, bad), (bad, good)):
        monkeypatch.setattr(sys, "argv", ["packages.py", "--old", str(old), "--new", str(new), "--out", str(out)])
        with pytest.raises((KeyError, ValueError)):
            packages.main()
        assert not out.exists()


def test_the_repos_own_lock_file_can_be_read():
    assert {"manim", "numpy", "explainer-studio"} <= set(packages.read_versions(ROOT / "uv.lock"))


def test_both_styles_are_drafted_and_the_log_says_what_isnt_tested():
    runs = [step for step in JOBS["make-a-video"]["steps"] if "draft_video.py" in step.get("run", "")]
    assert [step["run"].split()[-1] for step in runs] == list(draft_video.SIZES) == ["manim", "remotion"]
    assert runs[0]["id"] == "manim" and "if" not in runs[0]
    assert runs[1]["if"] == "success() || (failure() && steps.manim.conclusion == 'failure')"
    libraries = place("make-a-video", "System libraries for Manim, and ffmpeg")
    install = JOBS["make-a-video"]["steps"][libraries]["run"].split("apt-get install ")[1].split()
    theirs = next(step["run"] for step in CI if step.get("name") == "System libraries for Manim").split("apt-get install ")[1].split()
    assert set(install) == {"ffmpeg", *theirs} and libraries < place("make-a-video", "Make and draft a Manim video")
    first = JOBS["make-a-video"]["steps"][0]["run"]
    assert "no audio" in first and '| tee -a "$GITHUB_STEP_SUMMARY"' in first


FAKE = """#!{python}
import json, sys
from pathlib import Path
here = Path(__file__).parent
with (here / "calls").open("a") as file:
    file.write(" ".join(sys.argv[1:]) + "\\n")
answer = json.loads((here / "answers").read_text())[sys.argv[1]]
if answer is not None:
    print(json.dumps({{"message": "SAID", "problems": []}} | answer))
sys.exit(0 if answer and answer["ok"] else 1)
"""


@pytest.fixture
def draft(tmp_path, monkeypatch, capfd):
    tools, video = tmp_path / "bin", tmp_path / "draft.mp4"
    tools.mkdir()
    (tools / "explainer").write_text(FAKE.format(python=sys.executable))
    (tools / "explainer").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}:{os.environ['PATH']}")

    def draft(style, size=None, new=None, answer=None):
        video.touch()
        given = {"new": new or {"ok": True}, "draft": answer or {"ok": True, "files": [str(video)]}}
        (tools / "answers").write_text(json.dumps(given))

        def probe(path):
            if size is None:
                raise subprocess.CalledProcessError(1, "ffprobe")
            return (*size, 30, 5.0)

        monkeypatch.setattr(draft_video, "probe", probe)
        monkeypatch.setattr(sys, "argv", ["draft_video.py", style])
        code = draft_video.main()
        return code, capfd.readouterr().out, (tools / "calls").read_text().splitlines()

    return draft


@pytest.mark.parametrize(("style", "size"), [("manim", (854, 480)), ("remotion", (480, 270))])
def test_a_draft_of_the_right_size_passes(draft, style, size):
    code, log, calls = draft(style, size)
    assert code == 0 and f"{size[0]}x{size[1]}" in log and "SAID" in log
    assert calls == [f"new weekly_{style} --style {style} --json", f"draft weekly_{style} --json"]


@pytest.mark.parametrize(
    ("changes", "said"),
    [
        ({"size": (853, 480)}, "is 853x480, not 854x480"),
        ({"size": None}, "isn't a readable video"),
        ({"answer": {"ok": True, "files": []}}, "doesn't exist"),
        ({"answer": {"ok": True, "files": ["/nowhere/draft.mp4"]}}, "doesn't exist"),
        ({"answer": {"ok": False, "files": []}}, "explainer draft failed"),
        ({"new": {"ok": False}}, "explainer new failed"),
    ],
)
def test_a_missing_or_wrong_draft_fails(draft, changes, said):
    code, log, _ = draft("manim", **{"size": (854, 480)} | changes)
    assert code == 1 and said in log


def test_a_command_without_a_result_fails(draft, tmp_path):
    draft("manim", (854, 480))
    (tmp_path / "bin/answers").write_text(json.dumps({"new": None}))
    with pytest.raises(draft_video.Wrong, match="gave no result"):
        draft_video.explainer("new", "x")


class Versions:
    def __init__(self, path, github):  # noqa: F811
        self.path, self.github, self.releases = path, github, []
        path.mkdir()
        self.git("init", "-q", "-b", "main")
        self.commit("README.md")
        self.git("tag", "v0.9.0")
        self.make("v1.0.0", hours=240)

    def git(self, *words):
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env |= {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
        who = ["-c", "user.name=Someone", "-c", "user.email=someone@example.invalid"]
        return subprocess.run(["git", *who, *words], cwd=self.path, env=env, capture_output=True, text=True, check=True).stdout.strip()

    def commit(self, *files):
        for name in files:
            with (self.path / name).open("a") as file:
                file.write("x\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "Change")

    def make(self, tag, files=("gemini-extension.json",), author=GITHUB_ACTIONS, hours=1, release=True, on_main=True, tagged=True):
        self.git("checkout", "-q", "main")
        self.commit("README.md")
        self.git("update-ref", "refs/remotes/origin/main", "main")
        self.git("checkout", "-q", "--detach")
        if not on_main:
            self.commit("README.md")
        self.commit(*files)
        if tagged:
            self.git("tag", tag)
        if release:
            made = {"id": len(self.releases) + 1, "tag_name": tag, "published_at": when(hours)}
            self.releases.append(made | {"author": author and {"id": author}})
        self.github.answer("releases", [self.releases])


@pytest.fixture
def versions(github, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(reminders, "ROOT", tmp_path / "repo")
    monkeypatch.setattr(reminders, "read_settings", lambda: SETTINGS | {"releases_from": "v1.0.0", "claude_token_expires": "2099-01-01"})
    return Versions(tmp_path / "repo", github)


def scheduled(github, workflow, *runs):  # noqa: F811
    known = {"id": 1, "event": "schedule", "head_branch": "main", "head_repository": {"id": REPO}, "actor": {"id": OWNER}}
    known |= {"status": "completed", "conclusion": "failure", "created_at": when(1)}
    listed = [known | {"id": number} | run for number, run in enumerate(runs, 1)]
    github.answer(f"actions_workflows_{workflow}_runs_schedule", [{"total_count": len(listed), "workflow_runs": listed}])


@pytest.fixture
def check(versions, github, tmp_path, monkeypatch, capfd):  # noqa: F811
    for workflow in reminders.WORKFLOWS:
        scheduled(github, workflow, {})
    out = tmp_path / "reminders.json"

    def check():
        monkeypatch.setattr(sys, "argv", ["reminders.py", "--out", str(out)])
        code = reminders.main()
        said = capfd.readouterr()
        found = json.loads(out.read_text())
        assert code == (1 if found else 0) and "SECRET" not in said.out + said.err
        assert ("Nothing is due" in said.out) == (not found) and said.out.count("\n- ") == len(found)
        return found

    return check


def test_nothing_is_due(check, versions):
    versions.make("v1.0.1")
    versions.make("v1.1.0")
    assert check() == []


@pytest.mark.parametrize(("days", "due"), [(400, False), (30, False), (29, True), (0, True), (-5, True)])
def test_the_token_expires(check, monkeypatch, days, due):
    expires = (NOW + timedelta(days=days)).date().isoformat()
    settings = reminders.read_settings() | {"claude_token_expires": expires}
    monkeypatch.setattr(reminders, "read_settings", lambda: settings)
    assert check() == ([{"name": "token_expires", "date": expires}] if due else [])


@pytest.mark.parametrize("wrong", [None, "", "soon", "2027-13-01"])
def test_a_date_that_cant_be_read_fails(check, monkeypatch, wrong):
    settings = reminders.read_settings() | {"claude_token_expires": wrong}
    monkeypatch.setattr(reminders, "read_settings", lambda: settings)
    assert check() == [{"name": "unreadable", "about": "token_expires"}]


LATE = {"name": "schedule_late", "workflow": "release.yml"}


@pytest.mark.parametrize(
    ("runs", "found"),
    [
        ([{"created_at": when(71)}], []),
        ([], [LATE]),
        ([{"created_at": when(73)}], [LATE]),
        ([{"head_repository": {"id": 5}}], [LATE]),
        ([{"head_repository": None}], [LATE]),
        ([{"event": "workflow_dispatch"}], [LATE]),
        ([{"head_branch": "other"}], [LATE]),
        ([{"created_at": when(73)}, {"created_at": when(2)}], []),
    ],
)
def test_a_schedule_is_late(check, github, runs, found):  # noqa: F811
    scheduled(github, "release.yml", *runs)
    assert check() == found
    asked = {path: query for path, query in github.calls() if path.endswith("/runs")}
    assert len(asked) == 2 and all(query["event"] == "schedule" and query["created"].startswith(">=") for query in asked.values())


def test_a_scheduled_run_that_still_waits_shows_that_the_schedule_works(check, github, monkeypatch):  # noqa: F811
    monkeypatch.setenv("GITHUB_RUN_NUMBER", "3")
    for workflow in reminders.WORKFLOWS:
        scheduled(github, workflow, {"status": "pending", "conclusion": None, "run_attempt": 1, "run_number": 900})
    assert check() == []


def test_a_schedule_that_cant_be_read_fails_and_the_other_is_still_checked(check, github):  # noqa: F811
    unreadable = {"name": "unreadable", "about": "schedule_late"}
    for broken in (b"SECRET", {"total_count": 1}, [{"total_count": 1, "workflow_runs": [{"id": 1}]}]):
        github.answer("actions_workflows_release.yml_runs_schedule", broken)
        scheduled(github, "upkeep.yml")
        assert check() == [{"name": "schedule_late", "workflow": "upkeep.yml"}, unreadable]
    (github.folder / "actions_workflows_release.yml_runs_schedule").unlink()
    scheduled(github, "upkeep.yml", {})
    assert check() == [unreadable]


@pytest.mark.parametrize(
    "made",
    [
        {"author": STRANGER},
        {"author": None},
        {"release": False},
        {"tagged": False},
        {"on_main": False},
        {"files": ["gemini-extension.json", "explainer.py"]},
        {"files": ["explainer.py"]},
    ],
)
def test_a_version_that_the_release_workflow_didnt_make(check, versions, made):
    versions.make("v1.0.1")
    versions.make("v1.1.0", **made)
    assert check() == [{"name": "unknown_version", "tag": "v1.1.0"}]


def test_a_merge_isnt_a_release_commit(check, versions):
    versions.make("v1.1.0")
    versions.git("checkout", "-q", "main")
    versions.git("merge", "-q", "--no-ff", "-m", "Merge", "v1.1.0^{commit}")
    versions.git("tag", "--force", "v1.1.0")
    assert check() == [{"name": "unknown_version", "tag": "v1.1.0"}]


@pytest.mark.parametrize(
    ("tag", "made", "found"),
    [
        ("v0.8.0", {"release": False}, False),
        ("v0.8.0", {"hours": 300, "author": STRANGER}, False),
        ("v0.8.0", {"author": STRANGER}, True),
        ("latest", {"author": STRANGER}, True),
        ("notes", {"release": False}, False),
        ("v2", {"release": False}, True),
        ("1.2.0", {"release": False}, True),
        ("v1.1.0-rc1", {"release": False}, True),
        ("v1.10.0", {"release": False}, True),
    ],
)
def test_which_versions_are_checked(check, versions, tag, made, found):
    versions.make(tag, **made)
    assert check() == ([{"name": "unknown_version", "tag": tag}] if found else [])


def test_the_version_in_the_settings_is_accepted(check, versions, monkeypatch):
    versions.make("v1.1.0", author=STRANGER)
    settings = reminders.read_settings() | {"releases_from": "v1.1.0"}
    monkeypatch.setattr(reminders, "read_settings", lambda: settings)
    assert check() == []


def test_missing_tags_fail(check, versions):
    versions.git("tag", "--delete", "v1.0.0")
    assert check() == [{"name": "unreadable", "about": "unknown_version"}]


def test_an_unusual_tag_is_never_copied(check, versions):
    versions.make("v9'$(SECRET)", release=False)
    versions.make("v9.0.0", release=False)
    assert check() == [{"name": "unknown_version", "tag": "v9.0.0"}, {"name": "unreadable", "about": "unknown_version"}]


def test_versions_that_cant_be_read_fail(check, versions, github, monkeypatch):  # noqa: F811
    unreadable = [{"name": "unreadable", "about": "unknown_version"}]
    for answer in ([[]], b"SECRET", [[{"id": 1, "tag_name": "v1.0.0"}]]):
        github.answer("releases", answer)
        assert check() == unreadable
    versions.make("v1.0.1")
    assert check() == []
    settings = reminders.read_settings()
    for oldest in ("v1.0.9", "1.0", None):
        monkeypatch.setattr(reminders, "read_settings", lambda oldest=oldest: settings | {"releases_from": oldest})
        assert check() == unreadable
    monkeypatch.setattr(reminders, "read_settings", lambda: settings)
    versions.git("update-ref", "-d", "refs/remotes/origin/main")
    assert check() == unreadable
    shutil.rmtree(versions.path / ".git")
    assert check() == unreadable


def test_the_settings_are_usable():
    assert reminders.number_of(SETTINGS["releases_from"]) and reminders.TAG.fullmatch(SETTINGS["releases_from"])
    assert reminders.date.fromisoformat(SETTINGS["claude_token_expires"])


def test_the_reminders_run_as_the_workflow_starts_them(github, tmp_path):  # noqa: F811
    (step,) = [step for step in JOBS["reminders"]["steps"] if step.get("id") == "reminders"]
    switches = {name: f"${{{{ vars.{name} }}}}" for name in ("UPKEEP", "UPKEEP_DOCS")}
    assert step["env"] == {"GH_TOKEN": "${{ github.token }}"} | switches and tuple(switches) == reminders.DOCS_SWITCHES
    (checkout,) = steps("reminders", "actions/checkout")
    assert checkout["with"]["fetch-depth"] == 0
    env = os.environ | {"RUNNER_TEMP": tmp_path, "GITHUB_STEP_SUMMARY": tmp_path / "summary"}
    done = bash(step["run"], **env)
    assert done.returncode == 1 and "couldn't be checked" in (tmp_path / "summary").read_text(), done.stderr
    names = {entry["about"] for entry in json.loads((tmp_path / "reminders.json").read_text()) if entry["name"] == "unreadable"}
    assert names == {"schedule_late", "unknown_version"}
    assert (4 * SECONDS + 120) / 60 <= JOBS["reminders"]["timeout-minutes"]


def test_the_document_names_what_isnt_covered():
    text = (ROOT / "docs/UPKEEP.md").read_text()
    section = text.split("## Weekly checks\n")[1].split("\n## ")[0]
    assert "**They don't cover** voices, audio or the GPU worker" in section
    assert all(f"`{job}`" in section for job in JOBS)
    assert "If GitHub stops every schedule in the repo, the weekly checks stop too" in section
    (public,) = [line for line in text.splitlines() if line.startswith("- Logs, summaries and artifacts are public")]
    assert "logs of the weekly checks" in public and "any text from other people's packages" in public
