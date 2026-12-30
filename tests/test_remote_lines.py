import json
import shutil
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from test_narrate import (  # noqa: F401
    UV,
    kokoro_there,
    lane_in_use,
    left_on_the_worker,
    program,
    pytestmark,
    result_of,
    saved,
    spoken,
    until,
    voices,
    write_scene,
)
from test_remote_render import SSH_WITHOUT_SETTINGS, WORKER_UV, left, needs_manim, stages, tickets

UV_WITH_MANIM = f"""
import sys
if sys.argv[1] == "sync" or sys.argv[1:3] == ["run", "manim"]:
    exec({WORKER_UV!r})
    sys.exit()
{UV}
"""

NO_MANIM_HERE = """
import os
from pathlib import Path
(Path(os.environ["STATE"]) / "started here").touch()
raise SystemExit("Manim was started on this computer")
"""

SLOW = """        import os, time
        from pathlib import Path
        state = Path(os.environ["STATE"])
        (state / "reading").touch()
        while not (state / "go").exists():
            time.sleep(0.1)
"""


@pytest.fixture
def scene(kokoro_there, tmp_path):  # noqa: F811
    pytest.importorskip("manim")
    project = kokoro_there
    for name, code in {"ssh": SSH_WITHOUT_SETTINGS, "uv": UV_WITH_MANIM, "latex": "", "pkg-config": ""}.items():
        program(tmp_path / "bin" / name, code)
    for name in ("pyproject.toml", "uv.lock", "README.md"):
        (project.repo / name).touch()
    (project.repo / "manim").mkdir()
    (project.repo / "manim/__init__.py").write_text(NO_MANIM_HERE)
    project.env["RENDER_DIR"] = "jobs"
    project.work = project.voice.parent
    write_scene(project)
    return project


def started_here(project):
    return (project.state / "started here").exists()


def test_with_remote_a_scene_is_read_only_on_the_worker(scene):
    run = scene.narrate("--remote", "--json")
    assert result_of(run)["ok"] and result_of(run)["details"]["new"] == 2, run.shown
    assert scene.finished() == ["The first line.", "The second line."]
    assert [line["text"] for line in json.loads((scene.work / "timeline.json").read_text())] == scene.finished()
    assert stages(scene)[:5] == ["upload", "prepare", "draw", "download", "compare"] and "collect" not in stages(scene)
    again = scene.narrate("--remote")
    assert again.returncode == 0 and "already done" in again.shown, again.shown
    assert json.loads((scene.work / "timings.jsonl").read_text().splitlines()[-1])["compute"] == "ssh"
    redo = scene.explainer("redo", "demo", "second", "--remote", "--json")
    assert result_of(redo)["ok"] and len(spoken(scene)) == 3, redo.stderr
    assert not started_here(scene) and left(scene) == [] and left_on_the_worker(scene) == [] and tickets(scene) == []
    assert scene.narrate().returncode == 1 and started_here(scene)


def test_publish_with_remote_uses_the_publish_voice_unless_the_scene_sets_another(scene):
    write_scene(scene, "VOICE = VOICE_MINE")
    refused = result_of(scene.narrate("--publish", "--remote", "--json"))
    assert refused["reason"] == "scene_sets_voice" and [line["line"] for line in refused["problems"]] == [1, 2]
    assert not saved(scene) and not spoken(scene)
    write_scene(scene)
    run = scene.narrate("--publish", "--remote", "--json")
    assert result_of(run)["ok"] and set(voices(scene)) == {"bf_emma"}, run.shown
    assert saved(scene) == {"voice": "kokoro:bf_emma"} and not started_here(scene)


def test_names_in_a_scene_on_the_worker_stop_the_run_before_any_audio(scene):
    path = scene.work / "demo.py"
    path.write_text(path.read_text().replace("The second line.", "Then zorbQL helps."))
    for options in ([], ["--names-only"]):
        run = scene.narrate("--remote", "--json", *options)
        assert (result_of(run)["reason"], result_of(run)["problems"]) == ("names_missing", [{"name": "zorbQL", "line": 2}])
    write_scene(scene)
    checked = result_of(scene.narrate("--remote", "--names-only", "--json"))
    assert checked["ok"] and checked["next"] == "explainer narrate demo --remote"
    timings = json.loads((scene.work / "timings.jsonl").read_text().splitlines()[-1])
    assert (timings["kind"], timings["status"], timings["compute"]) == ("names", 0, "ssh")
    assert not spoken(scene) and not started_here(scene) and left(scene) == []


def test_an_error_in_a_scene_on_the_worker_is_the_same_as_here(scene):
    with (scene.work / "demo.py").open("a") as file:
        file.write("        raise ValueError('a broken scene')\n")
    there = scene.narrate("--remote", "--json")
    shutil.rmtree(scene.repo / "manim")
    here = scene.narrate("--json")
    assert result_of(there) == result_of(here) and result_of(there)["reason"] == "scene_failed"
    assert "a broken scene" in there.stderr and "a broken scene" in here.stderr


@needs_manim
def test_finish_with_remote_never_starts_manim_here(scene):
    run = scene.explainer("finish", "demo", "--publish", "--remote", "--keep", "--json")
    assert result_of(run)["ok"], run.stderr
    assert (scene.repo / "output/demo.mp4").stat().st_size and set(voices(scene)) == {"bf_emma"}
    timings = [json.loads(line) for line in (scene.work / "timings.jsonl").read_text().splitlines()]
    assert [(entry["kind"], entry["status"], entry["compute"]) for entry in timings] == [("narrate", 0, "ssh"), ("render", 0, "ssh")]
    assert not started_here(scene) and left(scene) == [] and left_on_the_worker(scene) == [] and tickets(scene) == []


def test_lines_read_on_the_worker_are_saved_for_a_remote_render(scene, tmp_path):
    program(tmp_path / "bin" / "ffprobe", "")
    assert scene.narrate("--remote").returncode == 0
    kept = json.loads((scene.work / "lines.json").read_text())["lines"]
    assert [(line["index"], line["text"]) for line in kept] == [(1, "The first line."), (2, "The second line.")]
    next(scene.voice.glob("*.check.json")).unlink()
    run = scene.explainer("render", "demo", "--remote", "--json", STOP="off")
    assert result_of(run)["reason"] == "lines_missing" and len(result_of(run)["problems"]) == 1, run.stderr
    assert not started_here(scene)


@pytest.mark.parametrize(
    ("words", "here"),
    [
        (["narrate", "demo", "--publish", "--fresh"], "explainer narrate demo --publish --fresh"),
        (["narrate", "demo", "--names-only"], "explainer narrate demo --names-only"),
        (["redo", "demo", "first line"], "explainer redo demo 'first line'"),
        (["finish", "demo", "--publish"], "explainer narrate demo --publish"),
    ],
    ids=["narrate", "names", "redo", "finish"],
)
def test_a_scene_needs_the_worker_and_a_worker_that_is_off_says_how_to_go_on_here(scene, tmp_path, words, here):
    program(tmp_path / "bin" / "ffprobe", "")
    run = scene.explainer(*words, "--remote", "--json", STOP="off")
    result = result_of(run)
    assert result["reason"] == "worker_failed" and result["next"].endswith(f"on this computer: {here}"), run.stderr
    assert result["message"].startswith("The GPU worker is off or can't be reached, so it couldn't finish the dry run of demo.")
    assert not started_here(scene) and not saved(scene) and scene.takes() == {}


def test_the_narration_queues_again_after_the_scene(scene):
    path = scene.work / "demo.py"
    path.write_text(path.read_text().replace("        for text in", f"{SLOW}        for text in"))
    with ThreadPoolExecutor() as pool:
        narrating = pool.submit(scene.narrate, "--remote")
        assert until((scene.state / "reading").exists), narrating.result().shown
        render = lane_in_use(scene, "cpu")
        assert until(lambda: len(tickets(scene)) == 2)
        (scene.state / "go").touch()
        assert "QUEUE started" in render.stdout.readline()
        time.sleep(3)
        assert not narrating.done() and not spoken(scene)
        render.communicate()
    run = narrating.result()
    assert run.returncode == 0 and "waiting on the worker: 1 job ahead (render of attention" in run.shown, run.shown
    assert stages(scene).count("wait") == 1 and len(spoken(scene)) == 2
