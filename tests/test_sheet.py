import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from explainer import app
from explainer import sheet as module
from explainer.sheet import seconds_between, sheet

ROOT = Path(__file__).resolve().parents[1]
needs_ffmpeg = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="needs ffmpeg")


def make_mp4(path, seconds=3, age=0, audio=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    sound = ["-f", "lavfi", "-i", "sine", "-shortest"] if audio else []
    source = ["-f", "lavfi", "-i", f"testsrc=duration={seconds}:size=160x90:rate=10"]
    subprocess.run(["ffmpeg", "-v", "error", "-y", *source, *sound, "-pix_fmt", "yuv420p", str(path)], check=True)
    os.utime(path, (path.stat().st_atime, path.stat().st_mtime - age))
    return path


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "WORK", tmp_path / ".work")
    monkeypatch.setattr(module, "OUTPUT", tmp_path / "output")
    monkeypatch.setattr(module.tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))
    return tmp_path


@needs_ffmpeg
def test_a_draft(repo):
    make_mp4(repo / ".work/topic/media/videos/topic/480p15/Scene.mp4", audio=True)
    make_mp4(repo / ".work/topic/media/videos/topic/480p15/partial_movie_files/Scene/1.mp4", age=-60)
    result = sheet("topic")
    assert result.ok
    assert result.files == [str(repo / ".work/topic/sheets/sheet_01.png")]
    assert Path(result.files[0]).stat().st_size
    assert "480p15/Scene.mp4" in result.message
    assert "3.0s, 160x90, audio: aac" in result.message


@needs_ffmpeg
def test_the_newest_of_a_render_and_a_draft(repo):
    draft = make_mp4(repo / ".work/topic/draft.mp4", age=60)
    make_mp4(repo / "output/topic.mp4", age=30)
    make_mp4(repo / "output/topic.vertical.mp4")
    make_mp4(repo / "output/topic2.mp4", age=-60)
    result = sheet("topic")
    assert "output/topic.vertical.mp4" in result.message
    assert "audio: none" in result.message
    os.utime(draft, (draft.stat().st_atime, draft.stat().st_mtime + 120))
    assert ".work/topic/draft.mp4" in sheet("topic").message


@needs_ffmpeg
def test_a_video_that_was_moved_to_a_folder(repo):
    make_mp4(repo / "output/ml/topic.mp4", age=30)
    make_mp4(repo / "output/ml/topic.vertical.mp4")
    assert "output/ml/topic.vertical.mp4" in sheet("topic").message
    draft = make_mp4(repo / ".work/topic/draft.mp4", age=-60)
    assert draft.name in sheet("topic").message


@needs_ffmpeg
def test_a_finished_video_without_working_files(repo):
    make_mp4(repo / "output/topic.mp4")
    result = sheet("topic")
    assert result.files == [str(repo / "tmp/explainer-sheets/topic/sheet_01.png")]
    assert not (repo / ".work").exists()


@needs_ffmpeg
def test_old_sheets_are_replaced_and_ranges_named(repo):
    make_mp4(repo / ".work/topic/draft.mp4", seconds=12)
    assert len(sheet("topic", every=1).files) == 2
    assert "sheet_02.png shows 9s to 12s" in sheet("topic", every=1).message
    assert len(sheet("topic", every=5).files) == 1
    assert len(list((repo / ".work/topic/sheets").iterdir())) == 1


def test_ranges_stay_readable_in_a_long_video():
    sheets = [Path(f"sheet_{i:02d}.png") for i in range(1, 5)]
    assert module.ranges(sheets, 40, 1234.56).endswith("sheet_04.png shows 1080s to 1234.6s")


@needs_ffmpeg
def test_a_video_shorter_than_the_interval_still_gets_a_picture(repo):
    make_mp4(repo / ".work/topic/draft.mp4", seconds=0.3)
    assert len(sheet("topic").files) == len(sheet("topic", every=5).files) == 1


@needs_ffmpeg
def test_a_chosen_file(repo):
    make_mp4(repo / "output/topic.mp4")
    other = make_mp4(repo / "other.mp4", seconds=2)
    assert "2.0s" in sheet("topic", file=other).message


@needs_ffmpeg
def test_a_broken_file_keeps_the_old_sheets(repo):
    make_mp4(repo / ".work/topic/draft.mp4")
    old = sheet("topic").files[0]
    (repo / ".work/topic/draft.mp4").write_text("not a video")
    result = sheet("topic")
    assert (result.ok, result.reason) == (False, "unreadable_video")
    assert result.next and Path(old).exists()


@pytest.mark.parametrize("name", ["../topic", "a/b", "..", ".", "a\\b"])
def test_a_name_cannot_leave_the_folders(repo, name):
    (repo / ".work").mkdir()
    (repo / "topic").mkdir()
    assert sheet(name).reason == "no_such_video"


def test_failures_say_what_to_do(repo):
    missing = sheet("topic")
    assert (missing.reason, missing.next) == ("no_such_video", "check the spelling, or start it: explainer new topic")
    (repo / ".work/topic").mkdir(parents=True)
    empty = sheet("topic")
    assert (empty.reason, empty.next) == ("no_video_file", "explainer draft topic")
    assert sheet("topic", file=repo / "gone.mp4").reason == "no_video_file"
    (repo / ".work/topic/script.md").write_text("A line.")
    assert sheet("topic").reason == "no_pictures"


def test_ffmpeg_is_missing(repo, monkeypatch):
    (repo / "output").mkdir()
    (repo / "output/topic.mp4").write_bytes(b"")
    monkeypatch.setenv("PATH", str(repo))
    result = sheet("topic")
    assert result.reason == "ffmpeg_missing"
    assert "ffmpeg" in result.next


@pytest.mark.parametrize(("duration", "every"), [(0.4, 1), (54, 1), (60, 2), (180, 5), (600, 15), (3600, 67)])
def test_the_interval_follows_the_length(duration, every):
    assert seconds_between(duration) == every


@needs_ffmpeg
def test_the_command_line(repo, capsys):
    make_mp4(repo / "output/topic.mp4")
    assert app.main(["sheet", "topic", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == sheet("topic").as_dict()


@pytest.mark.skipif(not (shutil.which("make") and shutil.which("uv")), reason="needs make and uv")
@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ([], "--every 5"),
        (["every=2"], "--every 2"),
        (["file=my clip.mp4"], '--every 5 --file "my clip.mp4"'),
    ],
)
def test_make_sheet_passes_its_options_on(options, expected):
    result = subprocess.run(["make", "-n", "sheet", "video=topic", *options], cwd=ROOT, capture_output=True, text=True, check=True)
    assert result.stdout.splitlines()[-1] == f"uv run explainer sheet topic {expected}"
