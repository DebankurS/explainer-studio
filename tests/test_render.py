import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from explainer import app
from explainer import finish as finishing
from explainer import render as module
from explainer import video as shared
from explainer.checks import FINAL_RENDER, record_check, record_path
from explainer.delivery import delivery_path, write_delivery
from explainer.finish import finish
from explainer.formats import SIZES
from explainer.ranges import DRAFT_LINES, LINES_REPORT
from explainer.render import delete_working_files, render
from explainer.result import Result
from explainer.voice import line_key

ROOT = Path(__file__).resolve().parents[1]
SR = 24000
MINE, PUBLISH = "kokoro:af_heart", "kokoro:bf_emma"
LINES = ["First line.", "Second line."]
SCRIPT = "## Intro\n\n" + "\n\n".join(LINES) + "\n"
STYLES = ["manim", "remotion", "voiceover"]
PICTURES = ["manim", "remotion"]
needs_ffmpeg = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="needs ffmpeg")
needs_make = pytest.mark.skipif(not (shutil.which("make") and shutil.which("uv")), reason="needs make and uv")


class Tools:
    def __init__(self):
        self.calls, self.code, self.video, self.scene_lines, self.size, self.worker = [], 0, b"new video", None, (1920, 1080), "ssh"
        self.off = False

    def stop(self):
        if isinstance(self.code, BaseException):
            raise self.code
        return self.code

    def write(self, path):
        if self.video is not None:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_bytes(self.video)

    def __call__(self, command, cwd, settings=None, keyboard=False):
        command = [str(part) for part in command]
        self.calls.append(command)
        if "manim" not in command:
            self.write(command[command.index("Video") + 1])
            return self.stop()
        assert (settings[FINAL_RENDER], settings[DRAFT_LINES]) == ("1", "")
        return self.run_scene(cwd, Path(settings[LINES_REPORT]), cwd.name, command[-1], command)

    def run_scene(self, made, report, video, scene, options):
        files = self.scene_lines or ["a.wav", "b.wav"]
        lines = [
            {"index": i, "text": text, "file": file, "start": i, "end": i + 1, "words": []}
            for i, (text, file) in enumerate(zip(LINES, files), 1)
        ]
        report.write_text(json.dumps(lines))
        if None in files:
            return 1
        (made / "timeline.json").write_text(json.dumps(lines))
        (made / "chapters.json").write_text(json.dumps([{"title": "Intro", "start": 0}]))
        height = options[options.index("-r") + 1].split(",")[1]
        self.write(made / f"media/videos/{video}/{height}p30/{scene}.mp4")
        return self.stop()

    def scene_on_worker(self, step, what, video, folder, scene, *options, env):
        self.calls.append(["compute.sh", step, what, video, scene, *options])
        assert (env[FINAL_RENDER], env[DRAFT_LINES]) == ("1", "")
        if self.off:
            return 255, "", "the reason"
        made = Path(folder) / "made"
        made.mkdir()
        code = self.run_scene(made, Path(folder) / "lines.json", video, scene, options)
        (Path(folder) / "exit_code").write_text(f"{code}\n")
        return code, "", "the reason"

    def compute(self, *words, env):
        self.calls.append(["compute.sh", *words])
        name = words[1] + (".vertical" if words[2] == "vertical" else "") + (".4k" if words[3] == "4k" else "")
        self.write(Path(env["RENDER_OUT"]) / f"{name}.mp4")
        return self.stop(), "", "the reason"

    def probe(self, mp4):
        return *self.size, 30, 12.5


@pytest.fixture
def tools(tmp_path, monkeypatch):
    stand_in = Tools()
    for name, folder in {"ROOT": "", "WORK": ".work", "OUTPUT": "output"}.items():
        monkeypatch.setattr(module.config, name, tmp_path / folder)
    monkeypatch.setattr(module, "KIT", tmp_path / "voice_kit")
    monkeypatch.setattr(module, "VOICE_MINE", MINE)
    monkeypatch.setattr(module, "run_tool", stand_in)
    monkeypatch.setattr(shared, "run_tool", stand_in)
    monkeypatch.setattr(module, "compute", stand_in.compute)
    monkeypatch.setattr(shared, "compute", stand_in.scene_on_worker)
    monkeypatch.setattr(module, "probe", stand_in.probe)
    monkeypatch.setattr(module, "find", lambda program: f"/bin/{program}")
    monkeypatch.setattr(module, "worker_kind", lambda: stand_in.worker)
    monkeypatch.setattr(shared.shutil, "which", lambda name, path=None: f"/bin/{name}")
    cli = tmp_path / shared.REMOTION_CLI
    cli.parent.mkdir(parents=True)
    cli.touch()
    return stand_in


def speak(work, *texts, voice=MINE):
    (work / "voice").mkdir(exist_ok=True)
    for text in texts:
        wav = work / "voice" / f"{line_key(text, voice)}.wav"
        sf.write(wav, np.full(SR, 0.25), SR, subtype="PCM_16")
        record_check(wav)


def start(repo, style, name="topic", spoken=LINES):
    work = repo / ".work" / name
    work.mkdir(parents=True)
    if style == "manim":
        (work / f"{name}.py").write_text("class Topic(NarratedScene):\n    pass\n")
    else:
        (work / "script.md").write_text(SCRIPT)
        speak(work, *spoken)
    if style == "remotion":
        (work / "package.json").write_text("{}")
    return work


def result_file(repo, style, name="topic"):
    return repo / "output" / (f"{name}/voiceover.wav" if style == "voiceover" else f"{name}.mp4")


def earlier_result(repo, style):
    path = result_file(repo, style)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"an earlier result")
    return path


def everything(folder):
    return {path.relative_to(folder) for path in folder.rglob("*") if path.is_file()}


@pytest.mark.parametrize("style", STYLES)
def test_every_style_is_finished_and_then_cleaned_up(tmp_path, tools, style):
    work = start(tmp_path, style)
    (tmp_path / "voice_kit/generated/topic_raw").mkdir(parents=True)
    result = render("topic")
    assert result.ok, result.message
    assert result.files[0] == str(result_file(tmp_path, style))
    assert all(Path(path).stat().st_size for path in result.files)
    names = [Path(path).name for path in result.files]
    if style == "voiceover":
        assert names == ["voiceover.wav", "captions.json", "chapters.txt", "subtitles.srt", "timeline.json", "transcript.txt"]
    else:
        assert names == ["topic.mp4", "topic.chapters.txt", "topic.srt", "topic.transcript.txt"]
        assert result_file(tmp_path, style).read_bytes() == b"new video"
    assert not work.exists() and not (tmp_path / ".work").exists() and not (tmp_path / "voice_kit/generated/topic_raw").exists()
    assert result.details["kept"] is False and "were deleted" in result.message


@pytest.mark.parametrize("style", STYLES)
def test_keep_keeps_the_working_files(tmp_path, tools, style):
    work = start(tmp_path, style)
    before = everything(work)
    result = render("topic", keep=True)
    assert result.ok and result.details["kept"] and "were kept" in result.message
    assert before <= everything(work) and not list(work.glob("rendered-*"))
    record = json.loads((work / "timings.jsonl").read_text())
    assert (record["kind"], record["status"], record["compute"]) == ("render", 0, None)
    assert ("topic.vertical.mp4: explainer render topic --vertical --keep" in result.message) == (style != "voiceover")


@pytest.mark.parametrize("style", STYLES)
def test_a_missing_line_stops_the_render_and_deletes_nothing(tmp_path, tools, style):
    work = start(tmp_path, style, spoken=LINES[:1])
    tools.scene_lines = ["a.wav", None]
    earlier = earlier_result(tmp_path, style)
    before = everything(work)
    result = render("topic")
    assert (result.ok, result.reason) == (False, "lines_missing")
    assert result.problems == [{"line": 2, "text": LINES[1]}] and result.next == "explainer narrate topic"
    assert before <= everything(work) and earlier.read_bytes() == b"an earlier result"
    assert not [command for command in tools.calls if "manim" not in command]


def test_a_line_that_only_the_worker_finds_missing_stops_the_render(tmp_path, tools):
    work, earlier = start(tmp_path, "manim"), earlier_result(tmp_path, "manim")
    before, tools.scene_lines, tools.code = everything(work), ["a.wav", None], 1
    result = render("topic", remote=True)
    assert (result.reason, result.problems) == ("lines_missing", [{"line": 2, "text": LINES[1]}])
    assert before <= everything(work) and earlier.read_bytes() == b"an earlier result"


def narrated(work, read_at, voice=MINE):
    lines = [{"index": number, "text": text, "voice": voice, "file": None} for number, text in enumerate(LINES, 1)]
    shared.save_lines(work, lines, read_at)


@pytest.mark.parametrize("voice", [MINE, PUBLISH])
def test_a_missing_line_is_found_before_anything_is_uploaded(tmp_path, tools, voice):
    work, earlier = start(tmp_path, "manim"), earlier_result(tmp_path, "manim")
    speak(work, LINES[0], voice=voice)
    speak(work, LINES[1], voice="kokoro:am_adam")
    narrated(work, time.time() + 1, voice)
    before = everything(work)
    result = render("topic", remote=True)
    assert (result.reason, result.problems) == ("lines_missing", [{"line": 2, "text": LINES[1]}])
    assert tools.calls == [] and before <= everything(work) and earlier.read_bytes() == b"an earlier result"
    speak(work, LINES[1], voice=voice)
    assert render("topic", remote=True).ok


def test_lines_older_than_the_scene_are_not_trusted(tmp_path, tools):
    work = start(tmp_path, "manim")
    narrated(work, (work / "topic.py").stat().st_mtime - 1)
    assert render("topic", remote=True).ok and len(tools.calls) == 1


@pytest.mark.parametrize("changed", ["video.json", "VOICE_MINE", "VOICE_PUBLISH"])
def test_lines_saved_with_other_voices_are_not_trusted(tmp_path, tools, monkeypatch, changed):
    work = start(tmp_path, "manim")
    (work / "video.json").write_text(json.dumps({"voice": PUBLISH}))
    narrated(work, time.time() + 1, PUBLISH)
    assert render("topic", remote=True).reason == "lines_missing" and tools.calls == []
    if changed == "video.json":
        (work / "video.json").write_text("{}")
    else:
        monkeypatch.setattr(shared, changed, "kokoro:am_adam")
    assert render("topic", remote=True).ok and len(tools.calls) == 1


def test_a_worker_that_is_off_deletes_nothing_and_says_how_to_render_here(tmp_path, tools):
    work, earlier = start(tmp_path, "manim"), earlier_result(tmp_path, "manim")
    before, tools.off = everything(work), True
    result = render("topic", remote=True)
    assert result.reason == "worker_failed" and "Nothing was deleted" in result.message
    assert result.next.endswith("on this computer: the same command without --remote")
    assert before <= everything(work) and earlier.read_bytes() == b"an earlier result"


@pytest.mark.parametrize("style", ["remotion", "voiceover"])
def test_a_line_whose_check_was_undone_counts_as_missing(tmp_path, tools, style):
    work = start(tmp_path, style)
    record_path(work / "voice" / f"{line_key(LINES[0], MINE)}.wav").unlink()
    assert render("topic").problems == [{"line": 1, "text": LINES[0]}]
    assert work.exists()


def test_a_remotion_render_never_uses_the_estimated_lines_of_a_draft(tmp_path, tools):
    work = start(tmp_path, "remotion")
    (work / "public").mkdir()
    (work / "public/timeline.json").write_text(json.dumps([{"index": 1, "text": LINES[0], "file": None}]))
    assert render("topic", keep=True).ok
    assert all(line["file"] for line in json.loads((work / "public/timeline.json").read_text()))


@pytest.mark.parametrize("video", [None, b""], ids=["nothing", "an empty file"])
@pytest.mark.parametrize("remote", [False, True], ids=["here", "remote"])
@pytest.mark.parametrize("style", PICTURES)
def test_an_empty_result_deletes_nothing_even_next_to_an_earlier_one(tmp_path, tools, style, remote, video):
    work, earlier = start(tmp_path, style), earlier_result(tmp_path, style)
    old = work / "media/videos/topic/1080p30/Topic.mp4"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"from a stopped render")
    before, tools.video = everything(work) - {old.relative_to(work)}, video
    result = render("topic", remote=remote)
    assert (result.ok, result.reason) == (False, "no_result")
    assert before <= everything(work) and earlier.read_bytes() == b"an earlier result"


@pytest.mark.parametrize("remote", [False, True], ids=["here", "remote"])
@pytest.mark.parametrize("style", PICTURES)
def test_a_failed_render_deletes_nothing(tmp_path, tools, style, remote):
    work, earlier = start(tmp_path, style), earlier_result(tmp_path, style)
    before, tools.code = everything(work), 1
    result = render("topic", remote=remote)
    assert (result.ok, result.reason) == (False, "render_failed")
    assert before <= everything(work) and earlier.read_bytes() == b"an earlier result"
    assert json.loads((work / "timings.jsonl").read_text())["status"] == 1


@pytest.mark.parametrize("style", PICTURES)
def test_an_interrupted_render_deletes_nothing(tmp_path, tools, style):
    work, earlier = start(tmp_path, style), earlier_result(tmp_path, style)
    before, tools.code = everything(work), KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        render("topic")
    assert before <= everything(work) and earlier.read_bytes() == b"an earlier result"


def test_a_voice_over_that_cannot_be_written_deletes_nothing(tmp_path, tools, monkeypatch):
    work, earlier = start(tmp_path, "voiceover"), earlier_result(tmp_path, "voiceover")

    def full(source, target):
        raise OSError("No space left on device")

    monkeypatch.setattr(module.shutil, "move", full)
    result = render("topic")
    assert (result.ok, result.reason) == (False, "not_finished") and "No space left" in result.message
    assert (work / "script.md").exists() and earlier.read_bytes() == b"an earlier result"


@pytest.mark.parametrize("style", STYLES)
def test_a_result_that_is_only_partly_copied_is_a_failure(tmp_path, tools, monkeypatch, style):
    work = start(tmp_path, style)
    monkeypatch.setattr(module.shutil, "move", lambda source, target: Path(target).write_bytes(b"new"))
    result = render("topic")
    assert (result.ok, result.reason) == (False, "not_finished") and work.exists()


@pytest.mark.parametrize("style", PICTURES)
def test_the_wrong_size_is_a_failure_and_is_moved_out_of_the_way(tmp_path, tools, style):
    work, earlier = start(tmp_path, style), earlier_result(tmp_path, style)
    tools.size = (1080, 1920)
    result = render("topic")
    assert (result.ok, result.reason) == (False, "wrong_size")
    assert "1080x1920" in result.message and ("src/Root.tsx" in result.message) == (style == "remotion")
    assert (work / "wrong-size.mp4").read_bytes() == b"new video" and earlier.read_bytes() == b"an earlier result"


@needs_ffmpeg
def test_a_file_that_is_no_video_deletes_nothing(tmp_path, tools, monkeypatch):
    monkeypatch.undo()
    for name, folder in {"ROOT": "", "WORK": ".work", "OUTPUT": "output"}.items():
        monkeypatch.setattr(module.config, name, tmp_path / folder)
    monkeypatch.setattr(shared, "run_tool", tools)
    work = start(tmp_path, "manim")
    assert render("topic").reason == "not_finished"
    assert (work / "topic.py").exists() and not (tmp_path / "output").exists()


@pytest.mark.parametrize("style", STYLES)
def test_an_old_chapters_file_goes_when_the_new_result_has_none(tmp_path, tools, style, monkeypatch):
    monkeypatch.setattr(module, "publish_video", lambda *args: None)
    monkeypatch.setattr(module, "publish_voiceover", lambda *args: None)
    start(tmp_path, style)
    earlier = earlier_result(tmp_path, style)
    old = earlier.with_name("chapters.txt" if style == "voiceover" else "topic.chapters.txt")
    old.write_text("0:00 Old\n")
    mine = earlier.with_name("notes.txt")
    mine.write_text("not ours")
    assert render("topic").ok
    assert not old.exists() and mine.exists()


@pytest.mark.parametrize("remote", [False, True], ids=["here", "remote"])
@pytest.mark.parametrize("style", PICTURES)
@pytest.mark.parametrize(
    ("saved", "options", "shape", "name"),
    [
        (None, {}, ("landscape", "1080"), "topic"),
        ("vertical", {}, ("vertical", "1080"), "topic.vertical"),
        ("vertical", {"fmt": "landscape"}, ("landscape", "1080"), "topic"),
        (None, {"fmt": "vertical", "quality": "4k"}, ("vertical", "4k"), "topic.vertical.4k"),
    ],
)
def test_the_shape_comes_from_the_video_unless_asked(tmp_path, tools, style, remote, saved, options, shape, name):
    work = start(tmp_path, style)
    if saved:
        (work / "video.json").write_text(json.dumps({"format": saved}))
    tools.size = SIZES[shape]
    result = render("topic", **options, remote=remote)
    assert result.ok, result.message
    assert [Path(path).name for path in result.files][0] == f"{name}.mp4"
    command = tools.calls[-1]
    assert len(tools.calls) == 1
    if style == "manim":
        assert "{},{}".format(*SIZES[shape]) in command and "--dry_run" not in command
        assert (command[:5] == ["compute.sh", "scene", "render", "topic", "Topic"]) == remote
    elif remote:
        assert command == ["compute.sh", "render", "topic", *shape]
    elif style == "remotion":
        assert f'--props={{"format":"{shape[0]}"}}' in command and f"--scale={2 if shape[1] == '4k' else 1}" in command


@pytest.mark.parametrize("style", ["remotion", "voiceover"])
def test_the_saved_voice_is_used_and_no_other(tmp_path, tools, style):
    work = start(tmp_path, style)
    (work / "video.json").write_text(json.dumps({"voice": PUBLISH}))
    assert render("topic").reason == "lines_missing"
    speak(work, *LINES, voice=PUBLISH)
    assert render("topic", keep=True).ok
    timeline = work / "public/timeline.json" if style == "remotion" else tmp_path / "output/topic/timeline.json"
    assert [line["file"] for line in json.loads(timeline.read_text())] == [f"{line_key(text, PUBLISH)}.wav" for text in LINES]


@pytest.mark.parametrize("options", [{"quality": "4k"}, {"fmt": "vertical"}, {"fmt": "landscape"}])
def test_a_voice_over_takes_no_options_for_pictures(tmp_path, tools, options, monkeypatch):
    monkeypatch.setattr(finishing, "narrate", lambda *args, **options: pytest.fail("narrated"))
    work = start(tmp_path, "voiceover")
    start(tmp_path, "manim", "film")
    before = everything(tmp_path)
    [option] = module.Options(**options).typed()
    for result in (render("topic", **options), finish(["topic"], **options), finish(["film", "topic"], **options)):
        assert (result.ok, result.reason) == (False, "no_pictures")
        assert option in result.message and "topic is a voice-over" in result.message
    assert everything(tmp_path) == before and tools.calls == [] and work.exists()


def test_rendering_a_voice_over_refuses_the_worker(tmp_path, tools):
    work = start(tmp_path, "voiceover")
    result = render("topic", remote=True)
    assert result.reason == "no_pictures" and "--remote can't be used" in result.message
    assert tools.calls == [] and work.exists()


def test_finish_with_the_worker_narrates_a_voice_over_there_and_puts_it_together_here(tmp_path, tools, narrator):
    start(tmp_path, "voiceover", "talk")
    start(tmp_path, "remotion", "film")
    result = finish(["talk", "film"], remote=True)
    assert result.ok, result.message
    assert narrator.options.remote and [call[0] for call in narrator.calls] == ["talk", "film"]
    assert [command[:2] for command in tools.calls] == [["compute.sh", "render"]] and tools.calls[0][2] == "film"
    assert (tmp_path / "output/talk/voiceover.wav").exists() and (tmp_path / "output/film.mp4").exists()


@pytest.mark.parametrize("style", ["remotion", "voiceover"])
@pytest.mark.parametrize("kind", ["none", "local", "kaggle"])
def test_remote_needs_a_worker_over_ssh(tmp_path, tools, kind, style, monkeypatch):
    monkeypatch.setattr(finishing, "narrate", lambda *args, **options: pytest.fail("narrated"))
    tools.worker = kind
    start(tmp_path, style)
    for result in (finish(["topic", "other"], remote=True), *([render("topic", remote=True)] if style == "remotion" else [])):
        assert result.reason == "no_remote_worker" and "GPU_HOST" in result.next
    assert tools.calls == []


@pytest.mark.parametrize("style", PICTURES)
def test_the_tool_that_checks_the_result_is_looked_for_first(tmp_path, tools, monkeypatch, style):
    monkeypatch.setattr(module, "find", lambda program: None)
    start(tmp_path, style)
    assert render("topic").reason == "ffmpeg_missing" and tools.calls == []


@pytest.mark.parametrize("name", ["nothing", "../topic", "", ".", ".."])
def test_a_video_that_does_not_exist(tmp_path, tools, name):
    start(tmp_path, "manim")
    assert render(name).reason == "no_such_video"
    assert (tmp_path / ".work/topic/topic.py").exists()


def test_a_video_in_the_old_layout(tmp_path, tools):
    (tmp_path / "videos/topic").mkdir(parents=True)
    result = render("topic")
    assert result.reason == "old_layout" and "scripts/migrate.sh topic" in result.next


@pytest.fixture
def finished(tmp_path, tools):
    work = start(tmp_path, "manim")
    result = tmp_path / "output/topic.mp4"
    result.parent.mkdir()
    result.write_bytes(b"new video")
    return work, result


def test_a_complete_result_lets_the_working_files_go(finished):
    work, result = finished
    assert delete_working_files("topic", result, 9) is None
    assert not work.exists() and result.exists()


@pytest.mark.parametrize(("content", "size"), [(None, 9), (b"", 0), (b"", 9), (b"new vid", 9)])
def test_without_a_complete_result_nothing_is_deleted(finished, content, size):
    work, result = finished
    result.unlink()
    if content is not None:
        result.write_bytes(content)
    assert "isn't complete" in delete_working_files("topic", result, size)
    assert (work / "topic.py").exists()


@pytest.mark.parametrize("name", ["", ".", "..", "../other", "topic/voice", "a b", "topic\n", "*", "/", "töpic", "a.b"])
def test_only_a_plain_name_is_ever_deleted(finished, tmp_path, name):
    _, result = finished
    (tmp_path / "other").mkdir()
    before = everything(tmp_path)
    assert "plain name" in delete_working_files(name, result, 9)
    assert everything(tmp_path) == before and (tmp_path / "other").exists()


@pytest.mark.parametrize("linked", ["video", "work"])
def test_nothing_is_deleted_through_a_link(tmp_path, tools, linked):
    elsewhere = tmp_path / "elsewhere"
    work = start(elsewhere, "manim")
    if linked == "video":
        (tmp_path / ".work").mkdir()
        (tmp_path / ".work/topic").symlink_to(work)
    else:
        (tmp_path / ".work").symlink_to(elsewhere / ".work")
    result = render("topic")
    assert result.ok and result.details["kept"] and "link" in result.message
    assert (work / "topic.py").exists() and (tmp_path / "output/topic.mp4").exists()


def test_a_link_inside_the_working_files_is_removed_and_not_followed(tmp_path, tools):
    work = start(tmp_path, "manim")
    (tmp_path / "pictures").mkdir()
    (tmp_path / "pictures/a.png").touch()
    (work / "pictures").symlink_to(tmp_path / "pictures")
    (tmp_path / "voice_kit/generated").mkdir(parents=True)
    (tmp_path / "voice_kit/generated/topic_raw").symlink_to(tmp_path / "pictures")
    assert render("topic").ok
    assert not work.exists() and (tmp_path / "pictures/a.png").exists()


def test_other_videos_stay(tmp_path, tools):
    start(tmp_path, "manim")
    other = start(tmp_path, "manim", "topic2")
    assert render("topic").ok
    assert (other / "topic2.py").exists()


class Narrator:
    def __init__(self, repo):
        self.repo, self.calls, self.bad, self.doubtful, self.error = repo, [], set(), set(), None

    def __call__(self, video, publish=False, fresh=False, **options):
        self.options = options.pop("options")
        assert options == {"finishing": True, "keep_warnings": True}
        self.calls.append((video, publish, fresh))
        work = self.repo / ".work" / video
        if self.error:
            raise self.error
        if video in self.bad:
            return Result(False, "narrate", video, reason="lines_failed", message="1 line still fails.\nReword it.", next="reword it")
        if publish:
            (work / "video.json").write_text(json.dumps({"voice": PUBLISH}))
        if (work / "script.md").exists():
            speak(work, *LINES, voice=PUBLISH if publish else MINE)
        problems = [{"line": 2, "warning": "long pause", "text": LINES[1]}] if video in self.doubtful else []
        if problems:
            write_delivery(work / "voice", {LINES[1]: {"engine": "kokoro"}}) if (work / "voice").exists() else None
        return Result(True, "narrate", video, message=f"{video} is narrated.", problems=problems)


@pytest.fixture
def narrator(tmp_path, tools, monkeypatch):
    stand_in = Narrator(tmp_path)
    monkeypatch.setattr(finishing, "narrate", stand_in)
    return stand_in


@pytest.mark.parametrize("publish", [False, True])
@pytest.mark.parametrize("style", STYLES)
def test_finish_narrates_and_renders(tmp_path, narrator, style, publish):
    work = start(tmp_path, style, spoken=[])
    result = finish(["topic"], publish=publish)
    assert result.ok, result.message
    assert (result.command, result.video, narrator.calls) == ("finish", "topic", [("topic", publish, False)])
    assert "topic is narrated." in result.message and not work.exists()
    assert result.files[0] == str(result_file(tmp_path, style))


@pytest.mark.parametrize("bad", ["narration", "render"])
def test_finish_goes_on_after_a_failure_and_reports_it(tmp_path, tools, narrator, bad, monkeypatch, capsys):
    for style, name in zip(STYLES, ("one", "two", "three")):
        start(tmp_path, style, name, spoken=[])
    if bad == "narration":
        narrator.bad = {"two"}
    else:
        monkeypatch.setattr(module, "run_tool", lambda *args, **options: 1)
    monkeypatch.setattr("explainer.video_commands.use_settings", lambda: None)
    assert app.main(["finish", "one", "two", "missing", "three", "--json"]) == 1
    out, err = capsys.readouterr()
    result = json.loads(out)
    assert (result["ok"], result["reason"], result["video"]) == (False, "some_failed", None)
    assert "2 of 4 videos are finished" in result["message"] and "Failed: two, missing" in result["message"]
    assert [problem["video"] for problem in result["problems"]] == ["two", "missing"]
    assert ("1 line still fails." if bad == "narration" else "Remotion couldn't render two") in result["problems"][0]["failed"]
    assert [video["ok"] for video in result["details"]["videos"]] == [True, False, False, True]
    assert "explainer finish two missing" in result["next"]
    assert "[4/4] three: done" in err and "[2/4] two: FAILED" in err
    assert not (tmp_path / ".work/one").exists() and not (tmp_path / ".work/three").exists()
    assert (tmp_path / ".work/two/script.md").exists()
    log = (tmp_path / ".work/two/finish.log").read_text()
    assert ("1 line still fails." if bad == "narration" else "Remotion couldn't render two") in log


@pytest.mark.parametrize("name", ["keep", "publish", "fresh"])
def test_the_command_to_try_again_keeps_the_options(tmp_path, narrator, name):
    for video in ("one", "two"):
        start(tmp_path, "voiceover", video)
    narrator.bad = {"two"}
    assert finish(["one", "two"], **{name: True}).next.endswith(f"explainer finish two --{name}")


@pytest.mark.parametrize(
    ("options", "again"),
    [
        ({"quality": "4k"}, "explainer finish film --4k --keep, then explainer finish talk --keep"),
        ({"quality": "4k", "remote": True}, "explainer finish film --4k --remote --keep, then explainer finish talk --remote --keep"),
        ({"remote": True}, "explainer finish talk film --remote --keep"),
        ({}, "explainer finish talk film --keep"),
    ],
)
def test_the_command_to_try_again_is_not_refused_for_a_voice_over(tmp_path, narrator, options, again):
    start(tmp_path, "voiceover", "talk")
    start(tmp_path, "remotion", "film")
    narrator.bad = {"talk", "film"}
    assert finish(["talk", "film"], keep=True, mixed=True, **options).next.endswith(f"then run: {again}")


def test_a_crash_does_not_stop_the_other_videos(tmp_path, narrator, monkeypatch):
    for name in ("one", "two"):
        start(tmp_path, "voiceover", name)
    working = narrator.__call__
    monkeypatch.setattr(finishing, "narrate", lambda video, *a, **k: 1 / 0 if video == "one" else working(video, *a, **k))
    result = finish(["one", "two"])
    assert [video["reason"] for video in result.details["videos"]] == ["unexpected_error", None]
    assert (tmp_path / ".work/one/script.md").exists() and not (tmp_path / ".work/two").exists()
    assert "ZeroDivisionError" in (tmp_path / ".work/one/finish.log").read_text()


@pytest.mark.parametrize("style", PICTURES)
def test_two_renders_of_one_video_do_not_mix(tmp_path, tools, monkeypatch, style):
    work = start(tmp_path, style)
    probe, second = tools.probe, []

    def meanwhile(mp4):
        if not second:
            second.append(None)
            tools.size = SIZES["landscape", "4k"]
            second[0] = render("topic", quality="4k", keep=True)
            tools.size = SIZES["landscape", "1080"]
        return probe(mp4)

    monkeypatch.setattr(module, "probe", meanwhile)
    first = render("topic", keep=True)
    assert first.ok and second[0].ok and work.exists()
    assert [Path(result.files[0]).name for result in (first, *second)] == ["topic.mp4", "topic.4k.mp4"]
    assert all(Path(path).exists() for result in (first, *second) for path in result.files)


def test_a_stop_ends_the_whole_batch(tmp_path, narrator):
    for name in ("one", "two"):
        start(tmp_path, "voiceover", name)
    narrator.error = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        finish(["one", "two"])
    assert len(narrator.calls) == 1
    assert all((tmp_path / f".work/{name}/script.md").exists() for name in ("one", "two"))


def test_a_name_given_twice_is_finished_once(tmp_path, narrator):
    start(tmp_path, "voiceover")
    assert finish(["topic", "topic"]).ok and len(narrator.calls) == 1


@pytest.mark.parametrize("style", STYLES)
def test_doubtful_lines_keep_the_working_files_until_a_render_of_its_own(tmp_path, narrator, style):
    work = start(tmp_path, style, spoken=[])
    narrator.doubtful = {"topic"}
    for _ in range(2):
        result = finish(["topic"])
        assert result.ok and result.details["kept"] and work.exists()
        assert result.problems == [{"line": 2, "warning": "long pause", "text": LINES[1]}]
        assert "may not sound right" in result.message and "explainer render topic" in result.next
    assert delivery_path(work / "voice").exists() == (style != "manim")
    assert render("topic", keep=True).ok and work.exists()
    assert render("topic").ok and not work.exists()


def test_the_warnings_of_a_batch_name_their_video(tmp_path, narrator):
    for name in ("one", "two"):
        start(tmp_path, "voiceover", name)
    narrator.doubtful = {"two"}
    result = finish(["one", "two"])
    assert result.ok and result.problems == [{"video": "two", "line": 2, "warning": "long pause", "text": LINES[1]}]


def test_make_can_mix_voice_overs_with_options_for_the_others(tmp_path, tools, narrator):
    start(tmp_path, "voiceover", "talk")
    start(tmp_path, "manim", "film")
    tools.size = SIZES["landscape", "4k"]
    result = finish(["talk", "film"], quality="4k", mixed=True)
    assert result.ok, result.message
    assert (tmp_path / "output/talk/voiceover.wav").exists() and (tmp_path / "output/film.4k.mp4").exists()


def test_the_log_gets_what_programs_print_too(tmp_path):
    code = (
        "import subprocess, sys; from pathlib import Path; from explainer.finish import logged\n"
        "with logged(Path(sys.argv[1])):\n"
        "    print('from here', file=sys.stderr)\n"
        "    print('█ by print')\n"
        "    subprocess.run([sys.executable, '-c', 'print(\"from a program\")'], stdout=2)\n"
        "print('after it', file=sys.stderr)\n"
    )
    done = subprocess.run([sys.executable, "-c", code, tmp_path / "log"], capture_output=True, text=True, check=True, cwd=ROOT)
    assert (tmp_path / "log").read_text().splitlines() == ["from here", "█ by print", "from a program"]
    assert done.stderr.splitlines() == ["from here", "█ by print", "from a program", "after it"] and done.stdout == ""


@pytest.mark.parametrize(
    ("argv", "wanted"),
    [
        (["render", "topic"], ("topic", None, "1080", False, False)),
        (["render", "topic", "--vertical", "--4k", "--remote", "--keep"], ("topic", "vertical", "4k", True, True)),
        (["render", "topic", "--landscape"], ("topic", "landscape", "1080", False, False)),
        (["finish", "a", "b"], (["a", "b"], False, None, "1080", False, False, False, False)),
        (["finish", "a", "--publish", "--4k"], (["a"], True, None, "4k", False, False, False, False)),
    ],
)
def test_the_options(monkeypatch, capsys, argv, wanted):
    seen = []
    monkeypatch.setattr(f"explainer.{argv[0]}.{argv[0]}", lambda *args: seen.append(args) or Result(True, argv[0], message="Done."))
    monkeypatch.setattr("explainer.video_commands.use_settings", lambda: None)
    assert app.main(argv) == 0
    assert seen == [wanted]


@pytest.mark.parametrize("argv", [["render"], ["finish"], ["render", "a", "b"], ["render", "a", "--vertical", "--landscape"]])
def test_wrong_usage(capsys, argv):
    assert app.main([*argv, "--json"]) == 2


def ran(done):
    return [" ".join(line.split()).removeprefix("uv run explainer ") for line in done.stdout.splitlines() if "uv run explainer" in line]


@needs_make
@pytest.mark.parametrize(
    ("style", "words", "commands"),
    [
        ("manim", ["render"], ["render demo"]),
        ("manim", ["render", "format=vertical", "quality=4k", "where=remote", "keep=1"], ["render demo --vertical --4k --remote --keep"]),
        ("remotion", ["render", "format=landscape", "quality=1080", "where=local"], ["render demo --landscape"]),
        ("voiceover", ["render"], ["render demo"]),
        ("manim", ["finish"], ["finish demo --mixed"]),
        ("manim", ["finish", "quality=4k", "where=remote", "fresh=1", "keep=1"], ["finish demo --4k --remote --keep --fresh --mixed"]),
        ("manim", ["finish", "publish=1"], ["finish demo --publish --mixed"]),
        ("remotion", ["voiceover"], ["narrate demo"]),
        ("voiceover", ["voiceover", "keep=1"], ["narrate demo --finishing", "render demo --keep"]),
        ("voiceover", ["redo", "match=rate"], ['redo demo "rate" --finishing', "render demo --keep"]),
    ],
)
def test_the_make_targets_call_the_commands(tmp_path, style, words, commands):
    for name in {"manim": ["demo.py"], "remotion": ["script.md", "package.json"], "voiceover": ["script.md"]}[style]:
        (tmp_path / name).touch()
    done = subprocess.run(["make", "-n", *words, "video=demo", f"WORK={tmp_path}"], cwd=ROOT, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert ran(done) == commands


@needs_make
@pytest.mark.parametrize("warned", [False, True])
def test_make_voiceover_keeps_the_files_while_a_line_may_not_sound_right(tmp_path, warned):
    (tmp_path / "Makefile").symlink_to(ROOT / "Makefile")
    (tmp_path / ".work/x/voice").mkdir(parents=True)
    (tmp_path / ".work/x/script.md").touch()
    if warned:
        (tmp_path / ".work/x/voice/delivery.json").write_text("{}")
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/uv").write_text('#!/bin/sh\necho "uv $*"\n')
    (tmp_path / "bin/uv").chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}"}
    done = subprocess.run(["make", "-s", "voiceover", "video=x"], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[1] == f"uv run explainer render x{' --keep' if warned else ''}"
    assert ("render x to finish and delete it" in done.stdout) == warned


@needs_make
@pytest.mark.parametrize("option", ["format=square", "quality=8k", "where=moon", "fps=60"])
@pytest.mark.parametrize("target", ["render", "finish"])
def test_make_stops_on_other_values(tmp_path, target, option):
    done = subprocess.run(["make", "-n", target, "video=demo", f"WORK={tmp_path}", option], cwd=ROOT, capture_output=True, text=True)
    assert done.returncode and option in done.stderr


SCENE = """from manim import Circle, Create
from explainer import NarratedScene, manim_style, voice

voice.WORK = manim_style.Path({root!r})


class Topic(NarratedScene):
    VOICE = "kokoro:af_heart"

    def construct(self):
        self.chapter("Intro")
        for text in {lines}:
            with self.vo(text):
                self.play(Create(Circle()), run_time=0.3)
"""


@needs_ffmpeg
@pytest.mark.parametrize("bash", [True, False], ids=["with bash", "without bash"])
def test_a_real_manim_render(tmp_path, monkeypatch, bash):
    pytest.importorskip("manim")
    for name, folder in {"WORK": ".work", "OUTPUT": "output"}.items():
        monkeypatch.setattr(module.config, name, tmp_path / folder)
    work = start(tmp_path, "manim")
    (work / "topic.py").write_text(SCENE.format(root=str(tmp_path / ".work"), lines=LINES))
    speak(work, LINES[0])
    if not bash:
        (tmp_path / "bin").mkdir()
        (tmp_path / "bin/ffprobe").symlink_to(shutil.which("ffprobe"))
        monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    missing = render("topic")
    assert missing.problems == [{"line": 2, "text": LINES[1]}] and (work / "topic.py").exists()
    speak(work, LINES[1])
    result = render("topic")
    assert result.ok, result.message
    assert [Path(path).name for path in result.files] == ["topic.mp4", "topic.chapters.txt", "topic.srt", "topic.transcript.txt"]
    assert not work.exists()
