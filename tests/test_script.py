import subprocess
import sys
from pathlib import Path

import pytest

import explainer
from explainer import script

ROOT = Path(__file__).resolve().parents[1]


def test_the_package_offers_the_script_functions():
    assert (explainer.assemble, explainer.collect, explainer.parse_script) == (script.assemble, script.collect, script.parse_script)


@pytest.mark.parametrize(
    ("module", "unwanted"),
    [("voice", ("manim", "voice_kit")), ("script", ("manim", "voice_kit")), ("manim_style", ("voice_kit",))],
)
def test_what_a_style_imports_stays_light(module, unwanted):
    if module == "manim_style":
        pytest.importorskip("manim")
    code = f"import sys, explainer.{module}; print([name for name in {unwanted} if name in sys.modules])"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, cwd=ROOT)
    assert done.stdout.strip().splitlines()[-1] == "[]"
