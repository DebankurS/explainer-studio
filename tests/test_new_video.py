import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from explainer import app
from explainer import new as module

ROOT = Path(__file__).resolve().parents[1]
STYLES = ("manim", "remotion", "voiceover")
SOURCES = {"manim": "topic.py", "remotion": "script.md", "voiceover": "script.md"}
FAKE_NPM = """#!/bin/sh
ls -d .work/*/package.json >> npm-calls
[ ! -f npm-fails ] || { echo "npm error code ENOTFOUND"; echo "npm error network request failed"; exit 1; }
"""


@pytest.fixture
def repo(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    shutil.copytree(ROOT / "templates", repo / "templates", ignore=shutil.ignore_patterns("node_modules"))
    shutil.copytree(ROOT / "explainer/fonts", repo / "explainer/fonts")
    monkeypatch.setattr(module, "ROOT", repo)
    monkeypatch.setattr(module, "WORK", repo / ".work")
    tools = tmp_path / "bin"
    tools.mkdir()
    for name, text in (("npm", FAKE_NPM), ("node", "#!/bin/sh\n")):
        (tools / name).write_text(text)
        (tools / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}:/usr/bin:/bin")
    return repo


@pytest.fixture
def new(repo, capsys):
    def run(style="voiceover", *options, name="topic"):
        code = app.main(["new", name, *(["--style", style] if style else []), *options, "--json"])
        return code, json.loads(capsys.readouterr().out)

    return run


def plan(repo, **files):
    work = repo / ".work/topic"
    work.mkdir(parents=True)
    for name, text in files.items():
        (work / f"{name}.md").write_text(text, encoding="utf-8")
    return work


def contents(folder):
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


@pytest.mark.parametrize("style", STYLES)
def test_without_a_plan_the_template_is_used(repo, new, style):
    code, result = new(style)
    source = repo / ".work/topic" / SOURCES[style]
    assert (code, result["files"]) == (0, [str(source)])
    text = source.read_text(encoding="utf-8")
    assert ('Text("topic"' if style == "manim" else "# topic") in text and "TITLE" not in text
    assert [path.name for path in (repo / ".work").iterdir()] == ["topic"]


def test_a_manim_scene_is_named_after_the_video(repo, new):
    assert new("manim", name="binary_search2")[0] == 0
    assert "class BinarySearch2Explained(NarratedScene):" in (repo / ".work/binary_search2/binary_search2.py").read_text()


def test_a_remotion_project_is_complete(repo, new):
    assert new("remotion")[0] == 0
    work = repo / ".work/topic"
    assert json.loads((work / "package.json").read_text())["name"] == "topic"
    template = {path for path in contents(repo / "templates/remotion")}
    fonts = {f"public/fonts/{path.name}" for path in (repo / "explainer/fonts").iterdir() if path.suffix in (".otf", ".ttf")}
    assert fonts and set(contents(work)) == template | fonts | {"script.md"}
    assert len((repo / "npm-calls").read_text().splitlines()) == 1


@pytest.mark.parametrize("style", STYLES)
def test_a_baseline_does_not_block_scaffolding(repo, new, style):
    work = plan(repo, baseline="held: vectors")
    (work / ".DS_Store").touch()
    assert new(style)[0] == 0
    assert (work / "baseline.md").read_text() == "held: vectors"
    assert (work / SOURCES[style]).exists()


@pytest.mark.parametrize("style", STYLES)
def test_the_written_narration_becomes_the_script(repo, new, style):
    text = "# Topic\n\nA written line, naïve.\n"
    work = plan(repo, baseline="b", narration=text)
    code, result = new(style)
    assert code == 0 and ("narration.md is now script.md" in result["message"]) == (style != "manim")
    kept = "narration.md" if style == "manim" else "script.md"
    assert (work / kept).read_text(encoding="utf-8") == text
    assert (work / "narration.md").exists() == (style == "manim")


@pytest.mark.parametrize("style", STYLES)
def test_a_folder_with_other_files_is_refused(repo, new, style):
    work = plan(repo, baseline="b", script="mine")
    before = contents(work)
    code, result = new(style)
    assert (code, result["reason"]) == (1, "already_exists")
    assert "already exists" in result["message"]
    assert contents(work) == before


def test_a_video_in_the_old_layout_is_refused(repo, new):
    (repo / "videos/topic").mkdir(parents=True)
    code, result = new()
    assert (code, result["reason"], result["next"]) == (1, "old_layout", "bash scripts/migrate.sh topic")
    assert not (repo / ".work").exists()


@pytest.mark.parametrize("name", ["Topic", "1topic", "my-topic", "../topic", "topic\n", "a b"])
def test_a_bad_name_is_refused(repo, new, name):
    code, result = new(name=name)
    assert (code, result["reason"]) == (1, "bad_name")
    assert not (repo / ".work").exists()


def test_a_bad_style_keeps_the_plan(repo, new):
    work = plan(repo, baseline="b")
    code, result = new("slides")
    assert (code, result["reason"]) == (2, "wrong_usage")
    assert "style must be" in result["message"]
    assert (work / "baseline.md").exists()


def test_a_bad_style_leaves_no_folder(repo, new):
    assert new("slides")[0] == 2
    assert not (repo / ".work").exists()


@pytest.mark.parametrize("style", ["manim", "remotion"])
def test_vertical_is_saved_with_the_video(repo, new, style):
    code, result = new(style, "--vertical")
    assert code == 0
    saved = repo / ".work/topic/video.json"
    assert json.loads(saved.read_text(encoding="utf-8")) == {"format": "vertical"}
    assert "format=" not in result["message"]
    assert "explainer draft" not in result["message"]


def test_a_landscape_video_saves_no_shape(repo, new):
    code, result = new("manim")
    assert code == 0 and "vertical" not in result["message"]
    assert not (repo / ".work/topic/video.json").exists()


def test_a_voiceover_has_no_shape(repo, new):
    code, result = new("voiceover", "--vertical")
    assert (code, result["reason"]) == (1, "no_pictures")
    assert not (repo / ".work").exists()


@pytest.mark.parametrize("style", STYLES)
@pytest.mark.parametrize("vertical", [[], ["--vertical"]])
def test_it_ends_with_one_command(new, style, vertical):
    if style == "voiceover" and vertical:
        pytest.skip("a voice-over has no shape")
    _, result = new(style, *vertical)
    command = "explainer finish topic" if style == "voiceover" else "explainer draft topic"
    assert re.findall(r"explainer \w+ topic.*", result["next"]) == [command]


@pytest.mark.parametrize("missing", ["npm", "node"])
def test_without_nodejs_nothing_is_created(repo, new, monkeypatch, missing):
    find = shutil.which
    monkeypatch.setattr(module.shutil, "which", lambda name: None if name == missing else find(name))
    code, result = new("remotion")
    assert (code, result["reason"]) == (1, "nodejs_missing")
    assert not (repo / ".work").exists()
    assert new("manim")[0] == 0


@pytest.mark.parametrize("planned", [False, True])
def test_a_failed_start_can_be_repeated(repo, new, planned):
    work = repo / ".work/topic"
    before = contents(plan(repo, baseline="b", narration="A line.")) if planned else {}
    (repo / "npm-fails").touch()
    code, result = new("remotion")
    assert (code, result["reason"]) == (1, "install_failed")
    assert "network request failed" in str(result["problems"])
    assert result["next"].endswith("explainer new topic --style remotion")
    assert contents(work) == before and work.exists() == planned
    (repo / "npm-fails").unlink()
    assert new("remotion")[0] == 0
    assert (work / "script.md").read_text().startswith("A line." if planned else "# topic")


def test_a_start_that_was_killed_can_be_repeated(repo, new, monkeypatch):
    leftovers = repo / ".work" / f"topic{module.STARTING}"
    leftovers.mkdir(parents=True)
    (leftovers / "old.txt").touch()
    assert new("remotion")[0] == 0
    assert not leftovers.exists() and not (repo / ".work/topic/old.txt").exists()


@pytest.mark.parametrize("error", [OSError("disk full"), KeyboardInterrupt()])
@pytest.mark.parametrize("planned", [False, True])
def test_stopping_while_files_are_put_in_place_undoes_it(repo, new, monkeypatch, planned, error):
    work = repo / ".work/topic"
    before = contents(plan(repo, baseline="b", narration="A line.")) if planned else {}
    rename, calls = Path.rename, []

    def fails_once(path, target):
        calls.append(path)
        if len(calls) == 3:
            raise error
        return rename(path, target)

    monkeypatch.setattr(Path, "rename", fails_once)
    assert new("remotion")[0] == 1
    assert contents(work) == before and work.exists() == planned
    assert new("remotion")[0] == 0


def test_a_file_written_during_the_install_is_not_overwritten(repo, new, monkeypatch):
    def install(folder):
        (repo / ".work/topic").mkdir()
        (repo / ".work/topic/script.md").write_text("mine")

    monkeypatch.setattr(module, "install_packages", install)
    code, result = new("remotion")
    assert (code, result["reason"]) == (1, "already_exists")
    assert contents(repo / ".work") == {"topic/script.md": b"mine"}


@pytest.mark.parametrize("extra", [[], ["--json"]])
def test_without_a_person_a_missing_style_stops_and_lists_the_styles(extra):
    code = "import sys; from explainer.app import main; sys.exit(main())"
    command = [sys.executable, "-c", code, "new", "never_created", *extra]
    result = subprocess.run(command, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30)
    assert result.returncode == 2
    said = result.stdout if extra else result.stderr
    assert "--style is missing" in said and all(style in said for style in STYLES)
    assert "explainer new never_created --style manim" in said
    assert not (ROOT / ".work/never_created").exists()


@pytest.mark.parametrize(("answer", "source"), [("1", "topic.py"), ("remotion", "package.json"), ("3", "script.md")])
def test_a_person_is_asked_for_the_style(repo, capsys, monkeypatch, answer, source):
    monkeypatch.setattr("explainer.command.person_present", lambda: True)
    monkeypatch.setattr("builtins.input", lambda: answer)
    assert app.main(["new", "topic"]) == 0
    out, err = capsys.readouterr()
    assert all(style in err for style in STYLES) and "Which style" not in out
    assert (repo / ".work/topic" / source).exists()


def test_a_wrong_answer_creates_nothing(repo, monkeypatch):
    monkeypatch.setattr("explainer.command.person_present", lambda: True)
    monkeypatch.setattr("builtins.input", lambda: "4")
    assert app.main(["new", "topic"]) == 2
    assert not (repo / ".work").exists()


def test_a_person_is_not_asked_about_a_name_that_is_taken(repo, monkeypatch):
    plan(repo, script="mine")
    monkeypatch.setattr("explainer.command.person_present", lambda: True)
    monkeypatch.setattr("builtins.input", lambda: pytest.fail("asked"))
    assert app.main(["new", "topic"]) == 1


@pytest.mark.skipif(not (shutil.which("make") and shutil.which("uv")), reason="needs make and uv")
@pytest.mark.parametrize(
    ("options", "command"),
    [(["style=manim"], 'explainer new "topic" --style "manim"'), ([], 'explainer new "topic"')],
)
def test_make_new_calls_the_command(options, command):
    result = subprocess.run(["make", "-n", "new", "name=topic", *options], cwd=ROOT, capture_output=True, text=True, check=True)
    assert result.stdout.splitlines()[-1].strip() == f"uv run {command}"
