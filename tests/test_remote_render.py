import os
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


def start(project, out, **env):
    return subprocess.Popen(
        ["bash", "scripts/compute.sh", "render", "demo", "", "vertical", "1080"],
        cwd=project.repo,
        env={**project.env, "RENDER_OUT": str(out), "RENDER_DIR": "jobs", **env},
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )


def test_a_remote_result_goes_only_where_it_is_asked_for(project, tmp_path):
    assert start(project, tmp_path / "result").wait(timeout=60) == 0
    assert (tmp_path / "result/demo.vertical.mp4").read_bytes() == b"from the worker"
    assert not (project.repo / "output").exists()
    assert os.listdir(project.host / "jobs") == []


def test_a_stopped_remote_render_leaves_nothing_running(project, tmp_path):
    render = start(project, tmp_path / "result", SLOW="1")
    drawing = project.state / "drawing"
    assert until(lambda: drawing.exists() and drawing.read_text())
    os.killpg(render.pid, signal.SIGINT)
    assert render.wait(timeout=30) != 0
    assert until(lambda: not alive(drawing.read_text()))
    assert os.listdir(project.host / "jobs") == [] and not list((tmp_path / "result").iterdir())
