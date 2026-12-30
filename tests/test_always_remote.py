import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from test_narrate import GENERATE, ONLY_THERE, kokoro_there, left_on_the_worker, program, result_of, spoken, write_scene
from test_narrate import pytestmark as needs_a_worker
from test_remote_lines import UV_WITH_MANIM
from test_remote_render import SSH_WITHOUT_SETTINGS, left, needs_manim, speak, tickets

from explainer import app, config
from explainer import render as rendering
from explainer.render import Options

__all__ = ["kokoro_there"]

ROOT = Path(__file__).resolve().parents[1]
ONCE = "EXPLAINER_REMOTE=no explainer"
needs_make = pytest.mark.skipif(not (shutil.which("make") and shutil.which("uv")), reason="needs make and uv")

HERE = """
import os, sys
from pathlib import Path
(Path(os.environ["STATE"]) / "{tool} started here").touch()
raise SystemExit("{tool} was started on this computer")
"""

NPX = """
import os, subprocess, sys
mp4 = next(word for word in sys.argv if word.endswith(".mp4"))
source = ["-f", "lavfi", "-i", "color=size=1920x1080:rate=30:duration=0.5"]
sys.exit(subprocess.run(["ffmpeg", "-v", "error", "-y", *source, "-pix_fmt", "yuv420p", mp4]).returncode)
"""


@pytest.fixture
def studio(kokoro_there, tmp_path):  # noqa: F811
    pytest.importorskip("manim")
    project = kokoro_there
    tools = {
        "ssh": SSH_WITHOUT_SETTINGS,
        "uv": UV_WITH_MANIM,
        "npx": NPX,
        "npm": "",
        "latex": "",
        "pkg-config": "",
        "whisper-cli": HERE.format(tool="Whisper"),
        "node": HERE.format(tool="Remotion"),
    }
    for name, code in tools.items():
        program(tmp_path / "bin" / name, code)
    for root in (project.repo, project.host):
        only_there = ONLY_THERE.replace("started here", "Kokoro started here")
        program(root / "voice_kit/engines/kokoro_gen.py", only_there + GENERATE)
    for name in ("pyproject.toml", "uv.lock", "README.md", "package.json", "tsconfig.json"):
        (project.repo / name).touch()
    for name in ("manim/__init__.py", "node_modules/@remotion/cli/remotion-cli.js"):
        (project.repo / name).parent.mkdir(parents=True)
        (project.repo / name).write_text(HERE.format(tool="Manim"))
    project.env["RENDER_DIR"] = "jobs"
    project.work = project.voice.parent
    (project.repo / "config.env").write_text("EXPLAINER_REMOTE=yes\n")
    return project


def write(project, style):
    if style == "manim":
        write_scene(project)
        return
    project.write("The first line.", "The second line.")
    if style == "remotion":
        (project.work / "package.json").touch()


def talk(project, *lines):
    (project.repo / ".work/talk").mkdir()
    (project.repo / ".work/talk/script.md").write_text("\n\n".join(lines) + "\n")


def started_here(project):
    return {path.name.removesuffix(" started here") for path in project.state.glob("* started here")}


def went_well(project, *words, **env):
    run = project.explainer(*words, "--json", **env)
    assert run.returncode == 0 and result_of(run)["ok"], run.stderr
    assert "--remote" not in run.stdout + run.stderr
    return result_of(run)


def next_of(project, *words, **env):
    run = project.explainer(*words, "--json", **env)
    result = result_of(run)
    assert run.returncode == 1 and not result["ok"], run.stderr
    assert "--remote" not in run.stdout + run.stderr
    return result["reason"], result["next"]


@needs_a_worker
@needs_manim
@pytest.mark.parametrize("style", ["manim", "remotion", "voiceover"])
def test_from_script_to_result_nothing_heavy_starts_on_this_computer(studio, style):
    write(studio, style)
    draft = [] if style == "voiceover" else [["draft", "demo"], ["draft", "demo", "--lines", "2"]]
    steps = [["narrate", "demo", "--names-only"], *draft, ["narrate", "demo"], ["redo", "demo", "second"], ["render", "demo", "--keep"]]
    for words in steps:
        went_well(studio, *words)
    result = studio.repo / ("output/demo/voiceover.wav" if style == "voiceover" else "output/demo.mp4")
    assert result.stat().st_size and len(spoken(studio)) == 3
    shutil.rmtree(studio.repo / "output")
    went_well(studio, "finish", "demo", "--fresh")
    assert result.stat().st_size and len(spoken(studio)) == 5 and not studio.work.exists()
    assert started_here(studio) == set()
    assert left_on_the_worker(studio) == [] and tickets(studio) == [] and (style == "voiceover" or left(studio) == [])


@needs_a_worker
@pytest.mark.parametrize(
    ("style", "command", "tool"),
    [
        ("manim", "draft", "Manim"),
        ("manim", "narrate", "Manim"),
        ("remotion", "draft", "Remotion"),
        ("remotion", "narrate", "Kokoro"),
        ("voiceover", "narrate", "Kokoro"),
        ("voiceover", "narrate", "Whisper"),
    ],
)
def test_without_the_setting_the_same_tools_start_here_and_are_noticed(studio, style, command, tool):
    write(studio, style)
    if tool == "Whisper":
        program(studio.repo / "voice_kit/engines/kokoro_gen.py", GENERATE)
    run = studio.explainer(command, "demo", EXPLAINER_REMOTE="no")
    assert run.returncode == 1 and started_here(studio) == {tool}, run.stderr


@needs_a_worker
@needs_manim
def test_finish_takes_a_manim_video_and_a_voice_over_together(studio):
    write(studio, "manim")
    talk(studio, "A line of the talk.")
    done = went_well(studio, "finish", "demo", "talk", "--keep")
    assert (studio.repo / "output/demo.mp4").stat().st_size and (studio.repo / "output/talk/voiceover.wav").stat().st_size
    assert [video["ok"] for video in done["details"]["videos"]] == [True, True]
    entries = [json.loads(line) for line in (studio.repo / ".work/talk/timings.jsonl").read_text().splitlines()]
    assert [(entry["kind"], entry["compute"]) for entry in entries] == [("narrate", "ssh"), ("render", None)]
    for name in ("demo/demo.py", "talk/script.md"):
        path = studio.repo / ".work" / name
        path.write_text(path.read_text().replace("line", "wrong line"))
    reason, following = next_of(studio, "finish", "demo", "talk", NARRATE_RETRIES="0")
    assert reason == "some_failed" and following == "correct what is listed, then run: explainer finish demo talk"
    assert started_here(studio) == set()


@needs_a_worker
@pytest.mark.parametrize(
    ("style", "words", "here"),
    [
        ("manim", ["draft", "demo", "--lines", "1", "--vertical"], "draft demo --lines 1-1 --vertical"),
        ("remotion", ["draft", "demo"], "draft demo"),
        ("manim", ["narrate", "demo", "--publish"], "narrate demo --publish"),
        ("manim", ["narrate", "demo", "--names-only"], "narrate demo --names-only"),
        ("manim", ["redo", "demo", "first line"], "redo demo 'first line'"),
        ("voiceover", ["narrate", "demo", "--fresh"], "narrate demo --fresh"),
        ("manim", ["finish", "demo"], "narrate demo"),
        ("manim", ["render", "demo", "--vertical", "--keep"], "render demo --vertical --keep"),
        ("remotion", ["render", "demo", "--4k", "--keep"], "render demo --4k --keep"),
    ],
)
def test_a_worker_that_is_off_says_how_to_do_it_here_once(studio, tmp_path, style, words, here):
    program(tmp_path / "bin" / "ffprobe", "")
    write(studio, style)
    if words[0] == "render":
        speak(studio, "The first line.", "The second line.")
    run = studio.explainer(*words, "--json", STOP="off")
    result = result_of(run)
    said = result["message"] if style == "voiceover" else result["next"]
    assert run.returncode == 1 and f"on this computer{' once' if style == 'voiceover' else ''}: {ONCE} {here}" in said, run.stderr
    assert "--remote" not in run.stdout + run.stderr and started_here(studio) == set()


@needs_a_worker
@pytest.mark.parametrize(
    ("compute", "why"), [("", "no GPU worker is set up"), ("local", "is this computer"), ("kaggle", "only for training"), ("moon", "moon")]
)
@pytest.mark.parametrize(
    ("words", "here"),
    [
        (["narrate", "demo"], "narrate demo"),
        (["narrate", "demo", "--names-only"], "narrate demo --names-only"),
        (["redo", "demo", "first"], "redo demo first"),
        (["draft", "demo", "--vertical"], "draft demo --vertical"),
        (["render", "demo", "--keep"], "render demo --keep"),
        (["finish", "demo", "talk", "--publish"], "finish demo talk --publish"),
    ],
    ids=["narrate", "names", "redo", "draft", "render", "finish"],
)
def test_without_a_worker_over_ssh_a_command_stops_and_says_how_to_run_it_here(studio, tmp_path, compute, why, words, here):
    program(tmp_path / "bin" / "ffprobe", "")
    write(studio, "remotion")
    talk(studio, "A line of the talk.")
    run = studio.explainer(*words, "--json", COMPUTE=compute, GPU_HOST="")
    result = result_of(run)
    assert result["reason"] == ("worker_not_usable" if compute == "moon" else "no_remote_worker") and why in result["message"]
    assert result["next"].endswith(f"on this computer once: {ONCE} {here}") and "--remote" not in run.stdout + run.stderr
    assert not spoken(studio) and started_here(studio) == set()


@needs_a_worker
@pytest.mark.parametrize("compute", ["ssh", ""])
def test_what_has_no_work_for_the_worker_runs_here_without_a_refusal(studio, tmp_path, compute):
    env = {"COMPUTE": compute, "GPU_HOST": "gpu" if compute else "", "STOP": "off"}
    program(tmp_path / "bin" / "ffprobe", "")
    write(studio, "voiceover")
    speak(studio, "The first line.", "The second line.")
    went_well(studio, "render", "demo", "--keep", **env)
    assert json.loads((studio.work / "timings.jsonl").read_text().splitlines()[-1])["compute"] is None
    assert next_of(studio, "render", "demo", "--4k", **env)[0] == next_of(studio, "finish", "demo", "--4k", **env)[0] == "no_pictures"
    assert started_here(studio) == set()
    (studio.work / "package.json").touch()
    assert next_of(studio, "draft", "demo", "--live", **env)[0] == "draft_failed" and started_here(studio) == {"Remotion"}


@needs_a_worker
def test_a_typed_remote_wins_and_is_kept_in_the_next_command(studio):
    write(studio, "voiceover")
    run = studio.explainer("narrate", "demo", "--names-only", "--remote", "--json", EXPLAINER_REMOTE="no")
    assert result_of(run)["next"] == "explainer narrate demo --remote"
    assert result_of(studio.explainer("narrate", "demo", "--remote", "--json", EXPLAINER_REMOTE="no"))["ok"]
    assert started_here(studio) == set() and len(spoken(studio)) == 2
    refused = result_of(studio.explainer("render", "demo", "--remote", "--json"))
    assert refused["reason"] == "no_pictures" and "--remote can't be used" in refused["message"]


@needs_a_worker
def test_a_line_without_a_transcript_is_explained_by_the_setting(studio):
    write(studio, "voiceover")
    went_well(studio, "narrate", "demo")
    for path in [*studio.voice.glob("*.words.json"), *studio.voice.glob("*.whisper.json")]:
        path.unlink()
    run = studio.narrate()
    assert "Whisper doesn't run here with EXPLAINER_REMOTE=yes" in run.shown and "--remote" not in run.shown
    assert started_here(studio) == set()


@needs_a_worker
def test_a_finish_that_cannot_render_keeps_doubtful_lines_when_it_is_rendered_here(studio, tmp_path):
    program(tmp_path / "bin" / "npx", "raise SystemExit('no browser')")
    program(tmp_path / "bin" / "ffprobe", "")
    write(studio, "remotion")
    studio.write("The first line.", "This line is paused.")
    _, following = next_of(studio, "finish", "demo", NARRATE_RETRIES="0")
    assert following.endswith(f"{ONCE} render demo --keep")


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config.env")
    monkeypatch.delenv("EXPLAINER_REMOTE")
    return tmp_path / "config.env"


@pytest.mark.parametrize(
    ("saved", "outside", "on"),
    [
        ("", None, False),
        ("no", None, False),
        ("yes", None, True),
        ("yes  # always", None, True),
        ("yes", "no", False),
        ("yes", "", True),
        ("no", "yes", True),
        ("sometimes", "no", False),
    ],
)
def test_the_values_of_the_setting(settings, monkeypatch, saved, outside, on):
    assert not config.always_remote()
    settings.write_text(f"EXPLAINER_REMOTE={saved}\n")
    if outside is not None:
        monkeypatch.setenv("EXPLAINER_REMOTE", outside)
    assert config.always_remote() == on


@pytest.mark.parametrize("value", ["true", "1", "Yes", "off"])
@pytest.mark.parametrize(
    "words",
    [
        ["narrate", "topic"],
        ["narrate", "topic", "--names-only"],
        ["redo", "topic", "rate"],
        ["draft", "topic"],
        ["draft", "topic", "--live"],
        ["render", "topic"],
        ["finish", "topic"],
        ["narrate", "topic", "--remote"],
    ],
)
def test_another_value_stops_every_command(settings, monkeypatch, capsys, value, words):
    settings.write_text(f"EXPLAINER_REMOTE={value}\n")
    monkeypatch.setattr("explainer.video_commands.use_settings", lambda: None)
    assert app.main([*words, "--json"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert (result["reason"], result["command"]) == ("bad_setting", words[0])
    assert f"EXPLAINER_REMOTE={value} isn't a choice; it must be yes or no" in result["message"]


def test_what_was_typed_is_kept_apart_from_where_the_work_runs(monkeypatch):
    chosen, typed = Options(quality="4k", setting=True), Options(remote=True, setting=True)
    assert (chosen.there, chosen.typed(), chosen.asked) == (True, ["--4k"], "EXPLAINER_REMOTE=yes")
    assert (typed.there, typed.typed(), typed.asked) == (True, ["--remote"], "--remote")
    assert chosen.here("explainer finish a", "explainer finish b") == f"{ONCE} finish a, then {ONCE} finish b"
    assert Options(remote=True).here("explainer draft a") == "explainer draft a"
    monkeypatch.setattr(rendering, "os", type("Windows", (), {"name": "nt"}))
    assert chosen.here("explainer draft a") == "explainer draft a, with EXPLAINER_REMOTE=no in config.env"


@needs_make
@pytest.mark.parametrize(("where", "seen", "said"), [("where=local", "no", f"{ONCE} render x"), ("", "yes", "explainer render x")])
def test_make_with_where_local_stays_here(tmp_path, where, seen, said):
    (tmp_path / "Makefile").symlink_to(ROOT / "Makefile")
    (tmp_path / "bin").mkdir()
    for name in ("uv", "explainer"):
        (tmp_path / "bin" / name).write_text('#!/bin/sh\necho "$EXPLAINER_REMOTE: $*"\n')
        (tmp_path / "bin" / name).chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", "EXPLAINER_REMOTE": "yes"}
    done = subprocess.run(
        ["make", "-s", "render", "video=x", *([where] if where else [])], cwd=tmp_path, env=env, capture_output=True, text=True
    )
    assert done.stdout.strip() == f"{seen}: run explainer render x"
    assert done.stderr.strip() == f"make render is going away. Use: {said}"


@needs_a_worker
@pytest.mark.parametrize(
    ("words", "compute", "said"),
    [
        (["render", "demo"], "local", f"run: {ONCE} render demo"),
        (["scene", "draft", "demo", "out", "Demo"], "local", "with EXPLAINER_REMOTE=no in front of it"),
        (["render", "demo"], "kaggle", f"run {ONCE} render demo"),
        (["render", "demo"], "ssh", "isn't a Remotion video; run: explainer render demo\n"),
    ],
)
def test_compute_sh_never_advises_against_an_option_that_nobody_typed(studio, words, compute, said):
    write(studio, "voiceover")
    run = subprocess.run(
        ["bash", "scripts/compute.sh", *words],
        cwd=studio.repo,
        env={**studio.env, "COMPUTE": compute},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )
    assert run.returncode == 1 and said in run.stderr and "--remote" not in run.stderr
