import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "scripts").mkdir()
    shutil.copy(ROOT / "scripts/new_video.sh", tmp_path / "scripts")
    shutil.copytree(ROOT / "templates/voiceover", tmp_path / "templates/voiceover")
    return tmp_path


def new(repo, style="voiceover"):
    return subprocess.run(["bash", repo / "scripts/new_video.sh", "topic", style], capture_output=True, text=True, stdin=subprocess.DEVNULL)


def plan(repo, **files):
    work = repo / ".work/topic"
    work.mkdir(parents=True)
    for name, text in files.items():
        (work / f"{name}.md").write_text(text)
    return work


def test_without_a_plan_the_template_is_used(repo):
    assert new(repo).returncode == 0
    assert "# topic" in (repo / ".work/topic/script.md").read_text()


def test_a_baseline_does_not_block_scaffolding(repo):
    work = plan(repo, baseline="held: vectors")
    assert new(repo).returncode == 0
    assert (work / "baseline.md").read_text() == "held: vectors"
    assert "# topic" in (work / "script.md").read_text()


def test_the_written_narration_becomes_the_script(repo):
    work = plan(repo, baseline="b", narration="# Topic\n\nA written line.\n")
    assert new(repo).returncode == 0
    assert (work / "script.md").read_text() == "# Topic\n\nA written line.\n"
    assert not (work / "narration.md").exists()


def test_a_folder_with_other_files_is_refused(repo):
    work = plan(repo, baseline="b", script="mine")
    result = new(repo)
    assert result.returncode == 1
    assert "already exists" in result.stderr
    assert (work / "script.md").read_text() == "mine"


def test_a_bad_style_keeps_the_plan(repo):
    work = plan(repo, baseline="b")
    result = new(repo, "slides")
    assert result.returncode == 1
    assert "style must be" in result.stderr
    assert (work / "baseline.md").exists()


def test_a_bad_style_leaves_no_folder(repo):
    assert new(repo, "slides").returncode == 1
    assert not (repo / ".work").exists()
