import os
import shutil
import signal
import subprocess

import pytest
from test_narrate import SSH_WITH_A_SESSION, Project, alive, program, pytestmark, until  # noqa: F401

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
        ["bash", "scripts/compute.sh", "render", "demo", "", "vertical", "1080"],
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
