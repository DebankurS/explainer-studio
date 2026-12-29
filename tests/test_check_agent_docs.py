import sys
from importlib import import_module
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

docs = import_module("check_agent_docs")


def problems(text, in_fence=False):
    return docs.check_line(ROOT / "AGENTS.md", text, in_fence)


@pytest.mark.parametrize(
    "text",
    [
        "Run `explainer sheet <topic>`.",
        "Run `uv run explainer sheet <topic> --json`.",
        "`explainer --help`, the explainer studio, `make install`, `from explainer import tts`",
        "`explainer/voice.py`",
        "Run `explainer voice train <version> --epochs 5`, then `explainer voice status`.",
        "`explainer voice --help`",
        "`explainer setup --gpu`",
        "`explainer finish <topic> --4k`",
    ],
)
def test_real_commands_pass(text):
    assert problems(text) == []


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("`explainer bogus x`", "'bogus'"),
        ("`explainer collect x`", "'collect'"),
        ("`explainer render x --8k`", "'--8k'"),
        ("`explainer sheet x --bogus`", "'--bogus'"),
        ("`explainer voice bogus`", "'voice bogus'"),
        ("`explainer voice status --epochs 5`", "'--epochs'"),
        ("`explainer sheet x --every 5`", "'--every'"),
        ("`explainer sheet x --json && explainer bogus`", "'bogus'"),
        ("`make draft video=x`", "make draft is going away"),
    ],
)
def test_wrong_commands_are_reported(text, problem):
    found = problems(text)
    assert len(found) == 1 and problem in found[0]


def test_fenced_commands_are_checked():
    assert problems("explainer bogus", in_fence=True)


@pytest.mark.parametrize("fields", [import_module("explainer.command").Command, docs.app.Result])
def test_type_hints_are_not_evaluated_so_an_older_python3_can_run_the_check(fields):
    assert all(isinstance(hint, str) for hint in fields.__annotations__.values())
