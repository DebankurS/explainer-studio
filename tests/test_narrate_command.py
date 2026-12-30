import shutil
import subprocess
from pathlib import Path

import pytest

from explainer import app, narrate, worker
from explainer.render import Options

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("argv", "wanted"),
    [
        (["narrate", "topic"], ("narrate", "topic", False, False, False, Options())),
        (["narrate", "topic", "--publish", "--fresh"], ("narrate", "topic", True, True, False, Options())),
        (["narrate", "topic", "--remote"], ("narrate", "topic", False, False, False, Options(remote=True))),
        (["narrate", "topic", "--names-only"], ("names_only", "topic", Options())),
        (["narrate", "topic", "--names-only", "--remote"], ("names_only", "topic", Options(remote=True))),
        (["redo", "topic", "learning rate"], ("redo", "topic", "learning rate", False, False, Options())),
        (["redo", "topic", "learning rate", "--remote"], ("redo", "topic", "learning rate", False, False, Options(remote=True))),
    ],
)
def test_the_options(monkeypatch, capsys, argv, wanted):
    seen = []
    for name in ("narrate", "names_only", "redo"):
        monkeypatch.setattr(
            narrate,
            name,
            lambda *args, name=name, **more: seen.append((name, *args, *more.values())) or app.Result(True, name, message="Done."),
        )
    monkeypatch.setattr("explainer.video_commands.use_settings", lambda: None)
    assert app.main(argv) == 0
    assert seen == [wanted]


@pytest.mark.parametrize("option", ["--publish", "--fresh"])
def test_checking_names_goes_only_with_remote(capsys, option):
    assert app.main(["narrate", "topic", "--names-only", option]) == 2


def test_redo_needs_a_phrase(capsys):
    assert app.main(["redo", "topic", "--json"]) == 2
    assert "explainer redo topic" in capsys.readouterr().out


def test_a_video_that_does_not_exist():
    assert narrate.narrate("nothing_here").reason == "no_such_video"
    assert narrate.names_only("nothing_here").reason == "no_such_video"


def test_progress_is_drawn_as_a_bar(capsys):
    bars = worker.ProgressBars()
    for text in ("PROGRESS generate 1 2\nPROG", "RESS generate 2 2\nDone.\n"):
        bars(text)
    half, full = "█" * 15 + "░" * 15, "█" * 30
    assert capsys.readouterr().err == f"\r  generate  {half} 1/2\r  generate  {full} 2/2\nDone.\n"


@pytest.mark.skipif(shutil.which("make") is None or shutil.which("uv") is None, reason="needs make and uv")
@pytest.mark.parametrize(
    ("style", "words", "commands"),
    [
        ("manim", ["narrate"], ["narrate demo"]),
        ("manim", ["narrate", "publish=1", "fresh=1"], ["narrate demo --publish --fresh"]),
        ("manim", ["names"], ["narrate demo --names-only"]),
        ("manim", ["redo", "match=learning rate"], ['redo demo "learning rate"']),
        ("remotion", ["narrate"], ["narrate demo"]),
        ("voiceover", ["narrate"], ["narrate demo"]),
        ("remotion", ["voiceover", "publish=1"], ["narrate demo --publish"]),
        ("remotion", ["redo", "match=rate", "publish=1"], ['redo demo "rate" --publish']),
        ("voiceover", ["voiceover", "fresh=1", "keep=1"], ["narrate demo --fresh --finishing", "render demo --keep"]),
        ("voiceover", ["redo", "match=rate"], ['redo demo "rate" --finishing', "render demo --keep"]),
    ],
)
def test_the_make_targets_call_the_commands(tmp_path, style, words, commands):
    for name in {"manim": ["demo.py"], "remotion": ["script.md", "package.json"], "voiceover": ["script.md"]}[style]:
        (tmp_path / name).touch()
    done = subprocess.run(["make", "-n", *words, "video=demo", f"WORK={tmp_path}"], cwd=ROOT, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    ran = [line.removeprefix("uv run explainer ").strip() for line in done.stdout.splitlines() if line.startswith("uv run explainer ")]
    assert ran == commands


@pytest.mark.parametrize("windows", [False, True])
def test_only_narration_with_a_gpu_voice_refuses_windows(monkeypatch, windows):
    monkeypatch.setattr(narrate, "ON_WINDOWS", windows)
    monkeypatch.setattr(narrate, "find", lambda program: "/bin/bash")
    monkeypatch.setattr(narrate, "worker_kind", lambda: "ssh")
    assert narrate.Narration.reachable_worker(None) == ("no-bash" if windows else "ssh")
