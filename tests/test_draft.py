import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from explainer import app
from explainer import draft as module
from explainer import new as starting
from explainer import render as rendering
from explainer import video as shared
from explainer.checks import record_check
from explainer.draft import draft
from explainer.voice import line_key, spoken_text

ROOT = Path(__file__).resolve().parents[1]
SR = 24000
MINE, PUBLISH = "kokoro:af_heart", "kokoro:bf_emma"
LINES = ["First line of the zorbQL video.", "A second line follows it.", "The third line ends it."]
SCRIPT = f"# Topic\n\n{LINES[0]}\n\n[pause 1]\n\n{LINES[1]}\n\n{LINES[2]}\n"
SCENE = """from manim import *
from explainer import NarratedScene, manim_style, voice

voice.WORK = manim_style.Path({root!r})


class TopicExplained(NarratedScene):
    VOICE = "kokoro:af_heart"

    def construct(self):
        for text in {lines}:
            with self.vo(text):
                self.play(Create(Circle()), run_time=0.3)
"""


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(shared.config, "ROOT", tmp_path)
    monkeypatch.setattr(shared.config, "WORK", tmp_path / ".work")
    monkeypatch.setattr(module, "VOICES", (MINE, PUBLISH))
    (tmp_path / ".work").mkdir()
    return tmp_path


class Tool:
    def __init__(self, code=0):
        self.code, self.calls = code, []

    def __call__(self, command, **options):
        self.calls.append(([str(part) for part in command], options))
        if isinstance(self.code, BaseException):
            raise self.code
        for part in command:
            if str(part).endswith("draft.mp4"):
                Path(part).write_bytes(b"video")
        return self.code

    @property
    def command(self):
        [(command, _)] = self.calls
        return command


@pytest.fixture
def tool(monkeypatch):
    stand_in = Tool()
    monkeypatch.setattr(module, "run_tool", stand_in)
    monkeypatch.setattr(shared, "run_tool", stand_in)
    return stand_in


@pytest.fixture
def remotion(repo, tool, monkeypatch):
    work = repo / ".work/topic"
    work.mkdir()
    (work / "package.json").write_text("{}")
    (work / "script.md").write_text(SCRIPT)
    cli = repo / shared.REMOTION_CLI
    cli.parent.mkdir(parents=True)
    cli.touch()
    monkeypatch.setattr(shared.shutil, "which", lambda name: f"/bin/{name}")
    return work


def narrate(work, text, seconds, voice=MINE, value=0.25):
    wav = work / "voice" / f"{line_key(spoken_text(text, voice), voice)}.wav"
    wav.parent.mkdir(exist_ok=True)
    sf.write(wav, np.full(int(seconds * SR), value, dtype="float32"), SR, subtype="PCM_16")
    record_check(wav)
    return wav


def timeline(work):
    return json.loads((work / "public/timeline.json").read_text())


def track(work):
    return sf.read(work / "public/voiceover.wav")[0]


def option(command, name):
    return next((part.partition("=")[2] for part in command if part.startswith(f"{name}=")), None)


def test_a_new_remotion_video_is_drafted_before_it_is_narrated(remotion, tool):
    result = draft("topic")
    assert result.ok, result.message
    assert result.files == [str(remotion / "draft.mp4")]
    assert result.next == "explainer sheet topic"
    lines = timeline(remotion)
    assert [line["text"] for line in lines] == LINES
    assert [line["file"] for line in lines] == [None] * 3
    assert [round(line["end"] - line["start"], 2) for line in lines] == [2.31, 1.92, 1.92]
    assert all(len(line["words"]) == len(line["text"].split()) for line in lines)
    sound = track(remotion)
    assert not sound.any()
    assert len(sound) / SR > lines[-1]["end"]
    assert "3 of 3 lines have no audio yet, so their lengths are estimated" in result.message


def test_names_without_a_pronunciation_are_listed(remotion):
    result = draft("topic")
    assert "1 name has no pronunciation yet" in result.message
    assert result.problems == [{"name": "zorbQL", "line": 1}]
    assert draft("topic", lines=(2, 3)).problems == []


def test_audio_that_exists_is_used_and_only_the_other_lines_are_estimated(remotion):
    wav = narrate(remotion, LINES[1], 1.5)
    result = draft("topic")
    lines = timeline(remotion)
    assert [line["file"] for line in lines] == [None, wav.name, None]
    assert lines[1]["end"] - lines[1]["start"] == pytest.approx(1.5)
    sound = track(remotion)
    spoken = np.flatnonzero(sound) / SR
    assert spoken[0] == pytest.approx(lines[1]["start"], abs=0.01)
    assert spoken[-1] == pytest.approx(lines[1]["end"], abs=0.01)
    assert "2 of 3 lines have no audio yet" in result.message and "(1, 3)" in result.message


def test_audio_that_was_never_checked_is_not_used(remotion):
    narrate(remotion, LINES[1], 1.5).with_suffix(".check.json").unlink()
    draft("topic")
    assert [line["file"] for line in timeline(remotion)] == [None] * 3


def test_a_fully_narrated_draft_says_nothing_about_estimates(remotion):
    for text in LINES:
        narrate(remotion, text, 1)
    assert "estimated" not in draft("topic").message


def test_a_video_narrated_with_the_publish_voice_keeps_it(remotion):
    published = [narrate(remotion, text, 1, PUBLISH).name for text in LINES]
    draft("topic")
    assert [line["file"] for line in timeline(remotion)] == published
    for text in LINES:
        narrate(remotion, text, 2, MINE)
    draft("topic")
    assert [line["file"] for line in timeline(remotion)] == published


@pytest.mark.parametrize("narrated_again", [True, False])
def test_undoing_a_change_does_not_switch_the_voice(remotion, narrated_again):
    published = [narrate(remotion, text, 1, PUBLISH).name for text in LINES]
    (remotion / "script.md").write_text(SCRIPT.replace(LINES[1], "Something else."))
    draft("topic")
    for text in LINES:
        narrate(remotion, text, 2, MINE)
    if not narrated_again:
        (remotion / "voice" / published[1]).unlink()
        published[1] = None
    (remotion / "script.md").write_text(SCRIPT)
    draft("topic")
    assert [line["file"] for line in timeline(remotion)] == published


def test_the_voice_saved_with_the_video_wins(remotion):
    for text in LINES:
        narrate(remotion, text, 2, MINE)
    draft("topic")
    (remotion / "video.json").write_text(json.dumps({"voice": PUBLISH}))
    published = narrate(remotion, LINES[0], 1, PUBLISH).name
    draft("topic")
    assert [line["file"] for line in timeline(remotion)] == [published, None, None]


def test_a_saved_voice_that_makes_no_sense(remotion, tool):
    (remotion / "video.json").write_text('{"voice": "publish"}')
    result = draft("topic")
    assert (result.reason, tool.calls) == ("bad_settings", []) and "isn't a voice" in result.message


def test_narration_from_an_earlier_voice_setting_is_kept(remotion, monkeypatch):
    earlier = [narrate(remotion, text, 1).name for text in LINES]
    draft("topic")
    monkeypatch.setattr(module, "VOICES", ("kokoro:am_adam", "kokoro:am_adam"))
    draft("topic")
    assert [line["file"] for line in timeline(remotion)] == earlier


def test_one_draft_never_mixes_voices(remotion):
    narrate(remotion, LINES[0], 1, MINE)
    published = [narrate(remotion, text, 1, PUBLISH).name for text in LINES[1:]]
    draft("topic")
    assert [line["file"] for line in timeline(remotion)] == [None, *published]


def test_a_remotion_draft_is_small(remotion, tool):
    draft("topic")
    assert tool.command[:4] == ["/bin/node", str(remotion.parents[1] / shared.REMOTION_CLI), "render", str(remotion / "src/index.ts")]
    assert "--scale=0.25" in tool.command
    assert option(tool.command, "--public-dir") == str(remotion / "public")
    assert option(tool.command, "--frames") is None
    assert json.loads(option(tool.command, "--props")) == {"format": "landscape"}


@pytest.mark.parametrize(("lines", "frames"), [((2, 3), "132-265"), ((2, 2), "132-190")])
def test_only_some_lines_of_a_remotion_video(remotion, tool, lines, frames):
    assert draft("topic", lines=lines).ok
    assert option(tool.command, "--frames") == frames


@pytest.mark.parametrize(
    ("saved", "asked", "shape"),
    [
        (None, None, "landscape"),
        ({"format": "vertical"}, None, "vertical"),
        ({"format": "vertical", "voice": PUBLISH}, "landscape", "landscape"),
        ({"voice": PUBLISH}, None, "landscape"),
        (None, "vertical", "vertical"),
    ],
)
def test_the_shape_comes_from_the_video_unless_asked(remotion, tool, saved, asked, shape):
    if saved:
        (remotion / "video.json").write_text(json.dumps(saved))
    result = draft("topic", fmt=asked)
    assert json.loads(option(tool.command, "--props")) == {"format": shape}
    assert shape in result.message
    own = (saved or {}).get("format", "landscape")
    assert (f"The video itself is {own}." in result.message) == (shape != own)
    assert (f"add --{shape} to explainer render" in result.message) == (shape != own)
    if saved:
        assert json.loads((remotion / "video.json").read_text()) == saved


@pytest.mark.parametrize("style", ["manim", "remotion"])
def test_a_video_started_as_vertical_is_drafted_vertical(repo, monkeypatch, style):
    for folder in ("templates", "explainer/fonts"):
        shutil.copytree(ROOT / folder, repo / folder, ignore=shutil.ignore_patterns("node_modules"))
    (repo / shared.REMOTION_CLI).parent.mkdir(parents=True)
    (repo / shared.REMOTION_CLI).touch()
    monkeypatch.setattr(shared.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(starting, "ROOT", repo)
    monkeypatch.setattr(starting, "WORK", repo / ".work")
    monkeypatch.setattr(starting, "install_packages", lambda folder: None)
    assert starting.new("topic", style, vertical=True).ok
    tool = Manim() if style == "manim" else Tool()
    tool.folder = "854p15"
    monkeypatch.setattr(module, "run_tool", tool)
    monkeypatch.setattr(shared, "run_tool", tool)
    result = draft("topic")
    assert result.ok, result.message
    assert "vertical" in result.message
    [(command, _)] = tool.calls
    assert "480,854" in command if style == "manim" else json.loads(option(command, "--props")) == {"format": "vertical"}


def test_a_saved_shape_that_makes_no_sense(remotion, tool):
    (remotion / "video.json").write_text('{"format": "round"}')
    result = draft("topic")
    assert (result.ok, result.reason, tool.calls) == (False, "bad_settings", [])


def test_the_live_preview_works_before_narration(remotion, tool, capsys):
    result = draft("topic", live=True)
    assert result.ok
    assert tool.command[2:4] == ["studio", str(remotion / "src/index.ts")]
    assert option(tool.command, "--props") is None
    assert [line["file"] for line in timeline(remotion)] == [None] * 3
    shown = capsys.readouterr().out
    assert "estimated" in shown and "zorbQL" in shown


def test_the_live_preview_takes_the_shape(remotion, tool):
    draft("topic", fmt="vertical", live=True)
    assert json.loads(option(tool.command, "--props")) == {"format": "vertical"}


def test_closing_the_live_preview_is_not_a_failure(remotion, tool):
    tool.code = KeyboardInterrupt()
    assert draft("topic", live=True).ok


def test_a_remotion_failure(remotion, tool):
    tool.code = 1
    result = draft("topic")
    assert (result.ok, result.reason, result.files) == (False, "draft_failed", [])


def test_without_node(remotion, tool, monkeypatch):
    monkeypatch.setattr(shared.shutil, "which", lambda name: None)
    assert draft("topic").reason == "node_missing"


def test_without_the_remotion_packages(remotion, tool, repo):
    (repo / shared.REMOTION_CLI).unlink()
    result = draft("topic")
    assert result.reason == "packages_missing" and "npm install" in result.next


def test_a_script_without_lines(remotion, tool):
    (remotion / "script.md").write_text("# Topic\n")
    assert draft("topic").reason == "no_lines"
    (remotion / "script.md").unlink()
    assert draft("topic").reason == "no_lines"
    assert tool.calls == []


@pytest.fixture
def manim(repo):
    work = repo / ".work/topic"
    work.mkdir()
    (work / "topic.py").write_text(SCENE.format(lines=LINES, root=str(repo / ".work")))
    return work


class Manim(Tool):
    def __call__(self, command, **options):
        report = [{"index": i, "text": text, "file": None} for i, text in enumerate(LINES, 1)]
        Path(options["settings"][shared.LINES_REPORT]).write_text(json.dumps(report))
        mp4 = options["cwd"] / f"media/videos/topic/{self.folder}/TopicExplained.mp4"
        mp4.parent.mkdir(parents=True, exist_ok=True)
        mp4.touch()
        return super().__call__(command, **options)


@pytest.mark.parametrize(("fmt", "size", "folder"), [(None, "854,480", "480p15"), ("vertical", "480,854", "854p15")])
def test_a_manim_draft(manim, monkeypatch, fmt, size, folder):
    tool = Manim()
    tool.folder = folder
    monkeypatch.setattr(module, "run_tool", tool)
    monkeypatch.setattr(shared, "run_tool", tool)
    result = draft("topic", lines=(1, 2), fmt=fmt)
    assert result.ok, result.message
    assert result.files == [str(manim / f"media/videos/topic/{folder}/TopicExplained.mp4")]
    assert result.problems == [{"name": "zorbQL", "line": 1}]
    assert "2 of 2 lines have no audio yet" in result.message
    [(command, options)] = tool.calls
    assert command[command.index("-r") + 1] == size
    assert command[-2:] == ["topic.py", "TopicExplained"]
    assert options["settings"][module.DRAFT_LINES] == "1-2"


def test_a_range_left_in_the_environment_does_not_shorten_a_whole_draft(manim, monkeypatch):
    monkeypatch.setenv(module.DRAFT_LINES, "1-1")
    tool = Manim()
    tool.folder = "480p15"
    monkeypatch.setattr(module, "run_tool", tool)
    monkeypatch.setattr(shared, "run_tool", tool)
    draft("topic")
    assert tool.calls[0][1]["settings"][module.DRAFT_LINES] == ""


def test_manim_has_no_live_preview(manim, tool):
    result = draft("topic", live=True)
    assert (result.reason, result.next, tool.calls) == ("no_live_preview", "explainer draft topic", [])


def test_a_scene_file_without_a_scene(manim, tool):
    (manim / "topic.py").write_text("x = 1\n")
    assert draft("topic").reason == "no_scene"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_a_real_manim_draft_of_some_lines(manim, monkeypatch):
    pytest.importorskip("manim")
    result = draft("topic", lines=(2, 2))
    assert result.ok, result.message
    assert "no sound" not in result.message
    assert Path(result.files[0]).stat().st_size
    assert "1 of 1 lines" not in result.message and "1 line has no audio yet" in result.message
    narrate(manim, LINES[2], 1)
    assert "no sound" in draft("topic", lines=(2, 3)).message
    past = draft("topic", lines=(3, 9))
    assert (past.ok, past.reason) == (False, "no_such_line")
    assert "this video has 3 lines" in past.message


@pytest.mark.parametrize(
    ("kind", "why"), [("none", "no GPU worker is set up"), ("local", "is this computer"), ("kaggle", "only for training")]
)
def test_a_remote_draft_needs_a_worker_over_ssh(remotion, tool, monkeypatch, kind, why):
    monkeypatch.setattr(rendering, "worker_kind", lambda: kind)
    result = draft("topic", remote=True)
    assert (result.reason, tool.calls) == ("no_remote_worker", []) and why in result.message
    assert "draft on this computer, without --remote" in result.next


def test_a_local_draft_shows_and_saves_no_timings(remotion, capsys):
    assert draft("topic").ok
    assert "timings" not in capsys.readouterr().out and not (remotion / "timings.jsonl").exists()


def test_a_voice_over_has_nothing_to_draft(repo, tool):
    work = repo / ".work/topic"
    work.mkdir()
    (work / "script.md").write_text(SCRIPT)
    result = draft("topic")
    assert (result.ok, result.reason, tool.calls) == (False, "nothing_to_draft", [])
    assert "explainer finish topic" in result.message
    assert result.next == "explainer finish topic"


def test_a_video_that_is_only_planned(repo, tool):
    (repo / ".work/topic").mkdir()
    (repo / ".work/topic/baseline.md").write_text("b")
    result = draft("topic")
    assert (result.reason, result.next) == ("not_started", "explainer new topic")


@pytest.mark.parametrize("name", ["nothing", "../topic", "", ".."])
def test_a_video_that_does_not_exist(repo, tool, name):
    assert draft(name).reason == "no_such_video"


def test_lines_past_the_end(remotion, tool):
    result = draft("topic", lines=(2, 9))
    assert (result.ok, result.reason, tool.calls) == (False, "no_such_line", [])
    assert "Can't draft lines 2-9: this video has 3 lines" in result.message


def test_a_tool_never_writes_to_standard_output(capfd):
    assert module.run_tool([sys.executable, "-c", "import os; print(os.environ['PROBE'])"], cwd=ROOT, settings={"PROBE": "seen"}) == 0
    out, err = capfd.readouterr()
    assert (out, err.strip()) == ("", "seen")


@pytest.mark.parametrize(
    ("argv", "wanted"),
    [
        ([], {}),
        (["--lines", "12-15"], {"lines": (12, 15)}),
        (["--lines", "12", "--vertical"], {"lines": (12, 12), "fmt": "vertical"}),
        (["--landscape", "--live"], {"fmt": "landscape", "live": True}),
        (["--remote", "--lines", "3"], {"lines": (3, 3), "remote": True}),
    ],
)
def test_the_options(monkeypatch, capsys, argv, wanted):
    seen = {}

    def fake(video, **options):
        seen.update(options, video=video)
        return app.Result(True, "draft", video, message="Done.")

    monkeypatch.setattr(module, "draft", fake)
    assert app.main(["draft", "topic", *argv]) == 0
    assert seen == {"video": "topic", "lines": None, "fmt": None, "live": False, "remote": False, **wanted}


@pytest.mark.parametrize(
    "argv",
    [
        ["--lines", "x"],
        ["--lines", "5-2"],
        ["--lines=-3"],
        ["--vertical", "--landscape"],
        ["--live", "--lines", "3"],
        ["--live", "--remote"],
    ],
)
def test_options_that_make_no_sense(capsys, argv):
    assert app.main(["draft", "topic", *argv]) == 2
    assert "Next: explainer draft --help" in capsys.readouterr().err


@pytest.mark.skipif(shutil.which("make") is None or shutil.which("uv") is None, reason="needs make and uv")
@pytest.mark.parametrize(
    ("target", "options", "command"),
    [
        ("draft", [], "explainer draft demo"),
        ("draft", ["from=3"], 'explainer draft demo --lines="3"'),
        ("draft", ["from=3", "to=5", "format=vertical"], 'explainer draft demo --lines="3-5" --vertical'),
        ("draft", ["format=landscape", "quality=4k"], "explainer draft demo --landscape"),
        ("studio", [], "explainer draft demo --live"),
    ],
)
def test_the_make_targets_call_the_command(tmp_path, target, options, command):
    done = subprocess.run(["make", "-n", target, "video=demo", f"WORK={tmp_path}", *options], cwd=ROOT, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert " ".join(done.stdout.splitlines()[-1].split()) == f"uv run {command}"


@pytest.mark.skipif(shutil.which("make") is None or shutil.which("uv") is None, reason="needs make and uv")
@pytest.mark.parametrize(
    ("option", "said"), [("to=5", "to= needs from="), ("format=tall", "format=tall"), ("fps=60", "every video is 30 fps")]
)
def test_make_still_refuses_what_it_refused(tmp_path, option, said):
    done = subprocess.run(["make", "-n", "draft", "video=demo", f"WORK={tmp_path}", option], cwd=ROOT, capture_output=True, text=True)
    assert done.returncode and said in done.stderr
    assert os.listdir(tmp_path) == []
