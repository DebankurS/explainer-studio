import json
import os
import shutil
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest
import soundfile as sf
from test_narrate import SSH_WITH_A_SESSION, Project, alive, program, pytestmark, until  # noqa: F401

from explainer import sheet
from explainer.checks import record_check
from explainer.video import save_lines
from explainer.voice import line_key

NPX = """
import os, sys, time
from pathlib import Path
if os.environ.get("SLOW"):
    (Path(os.environ["STATE"]) / "drawing").write_text(str(os.getpid()))
    time.sleep(60)
Path(next(word for word in sys.argv if word.endswith(".mp4"))).write_bytes(b"from the worker")
"""


@pytest.fixture
def project(tmp_path):
    project = Project(tmp_path, "ssh")
    for name, code in {"ssh": SSH_WITH_A_SESSION, "npx": NPX, "npm": ""}.items():
        program(tmp_path / "bin" / name, code)
    for name in ("pyproject.toml", "uv.lock", "README.md", "package.json", "tsconfig.json"):
        (project.repo / name).touch()
    project.write("The first line.")
    work = project.voice.parent
    (work / "public").mkdir()
    for name in ("package.json", "public/timeline.json"):
        (work / name).touch()
    return project


def start(project, out, shown=None, **env):
    return subprocess.Popen(
        ["bash", "scripts/compute.sh", "render", "demo", "vertical", "1080"],
        cwd=project.repo,
        env={**project.env, "RENDER_OUT": str(out), "RENDER_DIR": "jobs", **env},
        stdin=subprocess.DEVNULL,
        stdout=shown,
        stderr=shown,
        start_new_session=True,
    )


def test_a_remote_result_goes_only_where_it_is_asked_for(project, tmp_path):
    assert start(project, tmp_path / "result").wait(timeout=60) == 0
    assert (tmp_path / "result/demo.vertical.mp4").read_bytes() == b"from the worker"
    assert not (project.repo / "output").exists()
    assert os.listdir(project.host / "jobs") == []


def drawing(project):
    path = project.state / "drawing"
    assert until(lambda: path.exists() and path.read_text())
    return path.read_text()


def left(project):
    return os.listdir(project.host / "jobs")


def tickets(project):
    return list((project.host / ".cache/explainer-queue/cpu").iterdir())


def test_a_worker_without_the_voice_tools_renders(project, tmp_path):
    shutil.rmtree(project.host / "voice_kit")
    assert start(project, tmp_path / "result").wait(timeout=60) == 0
    assert (tmp_path / "result/demo.vertical.mp4").exists()


@pytest.mark.parametrize("how", ["Ctrl+C", "kill -9"])
def test_a_stopped_remote_render_leaves_nothing_running(project, tmp_path, how):
    render = start(project, tmp_path / "result", SLOW="1")
    working = drawing(project)
    os.killpg(render.pid, signal.SIGINT) if how == "Ctrl+C" else os.kill(render.pid, signal.SIGKILL)
    assert render.wait(timeout=30) != 0
    assert until(lambda: not alive(working))
    assert until(lambda: left(project) == [] and tickets(project) == [])
    assert not list((tmp_path / "result").iterdir())


def test_renders_wait_their_turn_and_a_stopped_one_lets_the_next_one_start(project, tmp_path):
    shown = [tmp_path / name for name in ("first", "second", "third")]
    renders = []
    for path, env in zip(shown, ({"SLOW": "1"}, {}, {"EXPLAINER_TIMINGS": str(tmp_path / "timings")})):
        with path.open("w") as file:
            renders.append(start(project, tmp_path / f"result-{path.name}", file, **env))
        assert until(lambda path=path: path == shown[0] or "waiting on the worker" in path.read_text())
        working = drawing(project)
    assert "1 job ahead (render of demo, running for" in shown[1].read_text()
    assert "2 jobs ahead (render of demo, running for" in shown[2].read_text()
    os.killpg(renders[1].pid, signal.SIGINT)
    assert renders[1].wait(timeout=30) != 0 and until(lambda: len(tickets(project)) == 2)
    assert alive(working) and renders[2].poll() is None
    os.killpg(renders[0].pid, signal.SIGINT)
    assert renders[2].wait(timeout=20) == 0 and not alive(working)
    assert (tmp_path / "result-third/demo.vertical.mp4").read_bytes() == b"from the worker"
    assert [line.split("\t")[0] for line in (tmp_path / "timings").read_text().splitlines()] == ["upload", "wait", "render", "download"]
    assert until(lambda: left(project) == [] and tickets(project) == [])


def test_a_render_has_a_low_priority_and_says_that_the_worker_is_busy(project, tmp_path):
    program(
        tmp_path / "bin" / "npm", 'import os\nfrom pathlib import Path\n(Path(os.environ["STATE"]) / "nice").write_text(str(os.nice(0)))'
    )
    load = tmp_path / "proc" / "loadavg"
    load.parent.mkdir()
    load.write_text("9999 1 1 1/1 1")
    shown = tmp_path / "shown"
    with shown.open("w") as file:
        render = start(project, tmp_path / "result", file)
    assert until(lambda: "waiting on the worker: busy with other programs (its processor is busy)\n" in shown.read_text())
    load.write_text("0 1 1 1/1 1")
    assert render.wait(timeout=30) == 0
    assert int((project.state / "nice").read_text()) == min(os.nice(0) + 10, 19 if os.uname().sysname == "Linux" else 20)


def test_a_render_and_a_narration_run_at_the_same_time(project, tmp_path):
    render = start(project, tmp_path / "result", SLOW="1")
    working = drawing(project)
    (project.voice.parent / "package.json").unlink()
    run = project.narrate()
    assert run.returncode == 0 and "waiting on the worker" not in run.shown, run.shown
    assert alive(working) and render.poll() is None
    os.killpg(render.pid, signal.SIGINT)
    render.wait(timeout=30)


SSH_WITHOUT_SETTINGS = """
import os, sys
if os.environ.get("STOP") == "off":
    sys.exit(255)
host = os.environ["HOST"]
kept = {key: value for key, value in os.environ.items() if not key.startswith("EXPLAINER_")}
os.chdir(host)
os.execvpe("bash", ["bash", "-c", sys.argv[-1]], {**kept, "HOME": host})
"""

WORKER_UV = """
import os, subprocess, sys
from pathlib import Path
if sys.argv[1] == "sync":
    sys.exit(print("no network", file=sys.stderr) or 1 if os.environ.get("STOP") == "sync" else 0)
here = Path.cwd()
assert sys.argv[1:3] == ["run", "manim"] and here.is_relative_to(os.environ["HOST"])
code = subprocess.run([sys.executable, "-m", *sys.argv[2:]], env={**os.environ, "PYTHONPATH": str(here.parents[1])}).returncode
for mp4 in here.glob("media/videos/*/*/*.mp4"):
    os.utime(mp4, (0, 0))
sys.exit(code)
"""

DRAW = """
import json, os, sys
from pathlib import Path
Path(os.environ["STATE"], "asked").write_text(json.dumps(sys.argv[1:]))
if os.environ.get("STOP") == "broken":
    sys.exit("a component is broken")
mp4 = Path(next(word for word in sys.argv if word.endswith(".mp4")))
mp4.write_bytes(b"from the worker")
os.utime(mp4, (0, 0))
"""

SCENE = """from manim import *
from explainer import NarratedScene


class Demo(NarratedScene):
    def construct(self):
        self.chapter("Start")
        for text in ("One.", "Two.", "Three."):
            with self.vo(text):
                self.play(Create(Circle()), run_time=0.2)
"""

WHOLE = """
import json, sys
from explainer.config import WORK
from explainer.timings import Stopwatch
from explainer.video import OnWorker, run_scene
options, settings = json.loads(sys.argv[1])
worker = OnWorker("reading", "explainer narrate demo", Stopwatch())
print(json.dumps(run_scene("demo", WORK / "demo", options, settings, worker)))
"""

needs_manim = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


@pytest.fixture
def drafts(project, tmp_path, monkeypatch):
    for name, code in {"ssh": SSH_WITHOUT_SETTINGS, "npx": DRAW, "uv": WORKER_UV, "latex": "", "pkg-config": ""}.items():
        program(tmp_path / "bin" / name, code)
    project.env["RENDER_DIR"] = "jobs"
    project.work = project.voice.parent
    monkeypatch.setattr(sheet, "WORK", project.repo / ".work")
    monkeypatch.setattr(sheet, "OUTPUT", project.repo / "output")
    (project.repo / "output").mkdir()
    (project.repo / "output/demo.mp4").write_bytes(b"an earlier render")
    os.utime(project.repo / "output/demo.mp4", (1000, 1000))
    return project


@pytest.fixture
def scene(drafts):
    shutil.rmtree(drafts.work)
    drafts.work.mkdir()
    (drafts.work / "demo.py").write_text(SCENE)
    return drafts


def result(run):
    return json.loads(run.stdout)


def stages(project):
    return [stage["stage"] for stage in json.loads((project.work / "timings.jsonl").read_text().splitlines()[-1])["stages"]]


@pytest.mark.parametrize("shape", ["landscape", "vertical"])
def test_a_remotion_draft_is_drawn_on_the_worker(drafts, shape):
    run = drafts.explainer("draft", "demo", "--remote", f"--{shape}", "--json")
    assert result(run)["ok"], run.stderr
    assert result(run)["files"] == [str(drafts.work / "draft.mp4")]
    assert (drafts.work / "draft.mp4").read_bytes() == b"from the worker"
    assert sheet.newest_video("demo") == drafts.work / "draft.mp4"
    asked = json.loads((drafts.state / "asked").read_text())
    assert json.loads(next(word for word in asked if word.startswith("--props=")).partition("=")[2]) == {"format": shape}
    assert asked[-3:] == ["--scale=0.25", "--jpeg-quality=60", "--log=error"]
    assert [line["file"] for line in json.loads((drafts.work / "public/timeline.json").read_text())] == [None]
    assert "1 line has no audio yet" in result(run)["message"]
    assert stages(drafts) == ["upload", "prepare", "draw", "download"] and "draft timings: upload" in run.stderr
    assert left(drafts) == [] and tickets(drafts) == []


def test_a_draft_waits_for_a_busy_worker_and_says_so(drafts, tmp_path):
    load = tmp_path / "proc" / "loadavg"
    load.parent.mkdir()
    load.write_text("9999 1 1 1/1 1")
    with ThreadPoolExecutor() as pool:
        drafting = pool.submit(drafts.explainer, "draft", "demo", "--remote", "--json")
        time.sleep(6)
        assert not drafting.done() and not (drafts.state / "asked").exists()
        load.write_text("0 1 1 1/1 1")
        run = drafting.result()
    assert result(run)["ok"] and "waiting on the worker: busy with other programs (its processor is busy)\n" in run.stderr
    assert stages(drafts) == ["upload", "wait", "prepare", "draw", "download"]


def test_only_some_lines_of_a_remotion_draft_are_drawn_on_the_worker(drafts):
    drafts.write("The first line.", "The second line.", "The third line.")
    assert drafts.explainer("draft", "demo", "--remote", "--lines", "2-3").returncode == 0
    assert any(word.startswith("--frames=") for word in json.loads((drafts.state / "asked").read_text()))
    (drafts.state / "asked").unlink()
    past = drafts.explainer("draft", "demo", "--remote", "--lines", "2-9", "--json")
    assert result(past)["message"] == "Can't draft lines 2-9: this video has 3 lines."
    assert not (drafts.state / "asked").exists()


def test_a_remotion_error_on_the_worker_is_the_same_as_here(drafts):
    run = drafts.explainer("draft", "demo", "--remote", "--json", STOP="broken")
    assert (result(run)["reason"], result(run)["files"]) == ("draft_failed", [])
    assert result(run)["message"] == "Remotion couldn't draft demo. Its error is above."
    assert "a component is broken" in run.stderr and left(drafts) == []


def test_a_worker_that_is_off_says_how_to_draft_here(drafts):
    run = drafts.explainer("draft", "demo", "--remote", "--lines", "1", "--vertical", "--json", STOP="off")
    assert result(run)["reason"] == "worker_failed" and "The reason is above" in result(run)["message"]
    assert result(run)["next"].endswith("on this computer: explainer draft demo --lines 1-1 --vertical")


def test_a_worker_that_cannot_prepare_is_not_a_scene_error(scene):
    run = scene.explainer("draft", "demo", "--remote", "--json", STOP="sync")
    assert result(run)["reason"] == "worker_failed" and "no network" in run.stderr
    assert left(scene) == []


@needs_manim
@pytest.mark.parametrize(("options", "folder"), [([], "480p15"), (["--vertical"], "854p15")])
def test_a_manim_draft_is_drawn_on_the_worker(scene, options, folder):
    wav = scene.voice / f"{line_key('Two.', scene.env['EXPLAINER_VOICE'])}.wav"
    wav.parent.mkdir()
    sf.write(wav, np.full(24000, 0.25), 24000, subtype="PCM_16")
    record_check(wav)
    run = scene.explainer("draft", "demo", "--remote", *options, "--json")
    assert result(run)["ok"], run.stderr
    mp4 = scene.work / f"media/videos/demo/{folder}/Demo.mp4"
    assert result(run)["files"] == [str(mp4)] and sheet.newest_video("demo") == mp4
    assert not (mp4.parent / "partial_movie_files").exists()
    assert "2 of 3 lines have no audio yet" in result(run)["message"] and "(1, 3)" in result(run)["message"]
    assert [line["file"] for line in json.loads((scene.work / "timeline.json").read_text())] == [None, wav.name, None]
    assert json.loads((scene.work / "chapters.json").read_text()) == [{"title": "Start", "start": 0}]
    assert not list(scene.work.glob("rendered-*")) and left(scene) == []
    assert stages(scene) == ["upload", "prepare", "draw", "download"]


@needs_manim
def test_a_manim_draft_of_some_lines_keeps_the_timeline_that_is_here(scene):
    kept = [scene.work / name for name in ("timeline.json", "chapters.json")]
    for path in kept:
        path.write_text("[]")
        os.utime(path, (1000, 1000))
    run = scene.explainer("draft", "demo", "--remote", "--lines", "2", "--json")
    assert result(run)["ok"], run.stderr
    assert result(run)["message"].startswith("Drafted line 2")
    assert [(path.read_text(), path.stat().st_mtime) for path in kept] == [("[]", 1000)] * 2


@needs_manim
@pytest.mark.parametrize("problem", ["past the end", "error"])
def test_a_manim_problem_on_the_worker_is_the_same_as_here(scene, problem):
    options = ["--lines", "2-9"] if problem == "past the end" else []
    if problem == "error":
        (scene.work / "demo.py").write_text(SCENE + "        raise ValueError('a broken scene')\n")
    there, here = (scene.explainer("draft", "demo", *options, *where, "--json") for where in (["--remote"], []))
    assert result(there) == result(here) and there.returncode == here.returncode == 1
    assert result(there)["reason"] == ("no_such_line" if options else "draft_failed")
    assert ("this video has 3 lines" if options else "a broken scene") in there.stderr


@needs_manim
@pytest.mark.parametrize(
    ("options", "settings", "code", "voice"),
    [
        (["--dry_run", "--progress_bar", "none", "-v", "WARNING"], {"EXPLAINER_VIDEO_VOICE": "kokoro:bf_emma"}, 0, "kokoro:bf_emma"),
        (["--frame_rate", "30"], {"EXPLAINER_FINAL_RENDER": "1", "EXPLAINER_DRAFT_LINES": ""}, 1, "chatterbox:s02"),
    ],
    ids=["reading the lines", "a final render without audio"],
)
def test_a_scene_run_for_another_step_gives_its_lines_and_exit_code(scene, options, settings, code, voice):
    words = [sys.executable, "-c", WHOLE, json.dumps([[*options, "-r", "192,108"], settings])]
    run = subprocess.run(words, cwd=scene.repo, env=scene.env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    ended, name, lines = json.loads(run.stdout.splitlines()[-1])
    assert (ended, name) == (code, "Demo"), run.stderr
    assert [(line["text"], line["file"], line["voice"]) for line in lines] == [(text, None, voice) for text in ("One.", "Two.", "Three.")]
    assert (scene.work / "timeline.json").exists() == (not code)
    assert not list(scene.work.rglob("*.mp4")) or code


NO_MANIM_HERE = "raise SystemExit('Manim was started on this computer')"


def speak(project, *texts):
    for text in texts:
        wav = project.voice / f"{line_key(text, project.env['EXPLAINER_VOICE'])}.wav"
        wav.parent.mkdir(exist_ok=True)
        sf.write(wav, np.full(24000, 0.25), 24000, subtype="PCM_16")
        record_check(wav)


def without_manim_here(project):
    (project.repo / "manim").mkdir()
    (project.repo / "manim/__init__.py").write_text(NO_MANIM_HERE)
    here = project.explainer("render", "demo", "--json")
    assert result(here)["reason"] == "render_failed" and "Manim was started on this computer" in here.stderr


def seconds(mp4):
    show = ["-show_entries", "format=duration", "-of", "csv=p=0"]
    return float(subprocess.run(["ffprobe", "-v", "error", *show, mp4], capture_output=True, text=True, check=True).stdout)


@needs_manim
@pytest.mark.parametrize("shape", ["landscape", "vertical"])
def test_a_manim_render_on_the_worker_gives_the_same_files_as_here(scene, shape):
    speak(scene, "One.", "Two.", "Three.")
    output, found = scene.repo / "output", []
    for where in ([], ["--remote"]):
        shutil.rmtree(output)
        if where:
            without_manim_here(scene)
        run = scene.explainer("render", "demo", f"--{shape}", "--keep", "--json", *where)
        assert result(run)["ok"], run.stderr
        [mp4] = output.glob("*.mp4")
        texts = {path.name: path.read_text() for path in output.iterdir() if path != mp4}
        assert len(texts) == 3 and all(texts.values())
        found.append((texts, seconds(mp4), (scene.work / "timeline.json").read_text(), (scene.work / "chapters.json").read_text()))
    assert found[0] == found[1]
    assert stages(scene) == ["upload", "prepare", "draw", "download"] and "render timings: upload" in run.stderr
    assert left(scene) == [] and tickets(scene) == [] and not list(scene.work.glob("rendered-*"))


@needs_manim
def test_a_line_reworded_after_narrating_is_refused_with_its_number(scene):
    speak(scene, "One.", "Two.", "Three.")
    lines = [{"index": number, "text": text, "voice": scene.env["EXPLAINER_VOICE"]} for number, text in enumerate(("One.", "Two."), 1)]
    save_lines(scene.work, lines, (scene.work / "demo.py").stat().st_mtime - 1)
    (scene.work / "demo.py").write_text(SCENE.replace("Two.", "Two, reworded."))
    without_manim_here(scene)
    before = (scene.repo / "output/demo.mp4").read_bytes()
    run = scene.explainer("render", "demo", "--remote", "--json")
    assert result(run)["reason"] == "lines_missing"
    assert result(run)["problems"] == [{"line": 2, "text": "Two, reworded."}]
    assert (scene.repo / "output/demo.mp4").read_bytes() == before and (scene.work / "demo.py").exists()
    assert not (scene.work / "timeline.json").exists() and left(scene) == []


@needs_manim
def test_narrating_saves_the_lines_that_a_remote_render_checks_first(tmp_path):
    project = Project(tmp_path, "")
    project.voice.parent.mkdir(parents=True)
    (project.voice.parent / "demo.py").write_text(SCENE.replace("Two.", "This one is wrong."))
    assert project.narrate(NARRATE_RETRIES="0").returncode == 1
    run = project.explainer("render", "demo", "--remote", "--json", COMPUTE="ssh", GPU_HOST="gpu", STOP="off")
    assert result(run)["reason"] == "lines_missing"
    assert result(run)["problems"] == [{"line": 2, "text": "This one is wrong."}]
