import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FINAL = "EXPLAINER_FINAL_RENDER=1"
CHECK = "python -m explainer.render_check"

pytestmark = pytest.mark.skipif(shutil.which("make") is None or shutil.which("uv") is None, reason="needs make and uv")


def plan(tmp_path, target, style, *options):
    work = tmp_path / "work"
    work.mkdir()
    (work / "demo.py").write_text("class Demo(NarratedScene):\n    pass\n")
    if style == "remotion":
        (work / "package.json").write_text("{}")
    command = ["make", "-n", target, "video=demo", f"WORK={work}", *options]
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=True).stdout


def test_a_local_manim_render_refuses_unchecked_audio(tmp_path):
    [render] = [line for line in plan(tmp_path, "render", "manim").splitlines() if "uv run manim" in line]
    assert FINAL in render


def test_a_remote_manim_render_is_refused_before_anything_is_sent(tmp_path):
    lines = plan(tmp_path, "render", "manim", "where=remote").splitlines()
    [checked] = [i for i, line in enumerate(lines) if FINAL in line and "--dry_run" in line]
    [sent] = [i for i, line in enumerate(lines) if "scripts/compute.sh render" in line]
    assert checked < sent


@pytest.mark.parametrize("options, render", [([], "remotion render"), (["where=remote"], "scripts/compute.sh render")])
def test_a_remotion_render_is_refused_before_it_starts(tmp_path, options, render):
    out = plan(tmp_path, "render", "remotion", *options)
    assert 0 <= out.index(CHECK) < out.index(render)


@pytest.mark.parametrize("target, style", [("draft", "manim"), ("draft", "remotion"), ("names", "manim"), ("narrate", "manim")])
def test_other_targets_do_not_need_checked_audio(tmp_path, target, style):
    out = plan(tmp_path, target, style)
    assert FINAL not in out and CHECK not in out
