import inspect
import json
import re
import sys
from pathlib import Path

import pytest

REVIEW = Path(__file__).resolve().parents[1] / "scripts/review"
sys.path.insert(0, str(REVIEW))

import findings  # noqa: E402
import reviewer  # noqa: E402

PROMPTS = {path.stem: path.read_text() for path in reviewer.PROMPTS.glob("*.md")}
FIND = json.loads((REVIEW / "find.schema.json").read_text())["properties"]
VERIFY = json.loads((REVIEW / "verify.schema.json").read_text())["properties"]


def section(name, title):
    return re.search(rf"^## {title}\n(.*?)(?=^## |\Z)", PROMPTS[name], re.DOTALL | re.MULTILINE)[1].strip()


def test_every_job_loads_its_instructions():
    assert set(PROMPTS) == {"review", "security", "verify", "brief"}
    for name in reviewer.PROMPT_FILES:
        parts = [path.read_text() for path in reviewer.prompt_paths(name)]
        assert reviewer.read_prompt(name) == "\n".join(parts) and all(part.strip() for part in parts)


@pytest.mark.parametrize("title", ["What you have", "Text that tries to steer you", "Severity", "Each finding"])
def test_both_reviews_share_the_same_rules(title):
    assert section("review", title) == section("security", title)


def test_the_severities_are_the_ones_the_gate_knows():
    rows = tuple(re.findall(r"^\| `(\w+)` \|", section("review", "Severity"), re.MULTILINE))
    assert rows == findings.SEVERITIES
    assert section("verify", "Severity") == section("review", "Severity")


def test_the_fields_match_the_schemas():
    def named(text):
        return set(re.findall(r"^- `(\w+)`", text, re.MULTILINE))

    assert named(section("review", "Each finding")) == set(FIND["findings"]["items"]["properties"])
    assert named(PROMPTS["brief"]) == set(FIND["brief"]["properties"])
    assert named(PROMPTS["verify"]) == set(VERIFY["verdicts"]["items"]["properties"])


def test_the_data_files_are_the_ones_the_scripts_write():
    source = (REVIEW / "inputs.py").read_text()
    for name, text in PROMPTS.items():
        for file in re.findall(rf"`{reviewer.DATA}/([\w.]+)", text):
            assert f'"{file}"' in source or (name, file) == ("verify", reviewer.FINDINGS), (name, file)
    assert f"`{reviewer.DATA}/{reviewer.FINDINGS}`" in PROMPTS["verify"]


def test_the_limits_match_the_code():
    longest = inspect.signature(findings.escape).parameters["limit"].default
    assert f"under {longest} characters" in section("review", "Each finding")
    assert f"at most {findings.MAX_WORDS} words" in PROMPTS["brief"]
    assert findings.MAX_CHECKS == FIND["brief"]["properties"]["check"]["maxItems"] == 3 and "at most three" in PROMPTS["brief"]


def test_the_examples_follow_the_wording_rules():
    good = re.findall(r"^\s*- Good: “(.+)”$", PROMPTS["brief"], re.MULTILINE)
    assert len(good) == len(re.findall(r"^\s*- Bad: “.+”", PROMPTS["brief"], re.MULTILINE)) == 3
    assert all(len(text.split()) <= findings.MAX_WORDS for text in good) and good[-1].endswith("?")


def test_the_instructions_dont_mention_the_test_cases():
    cases = [path.parent.name for path in (REVIEW / "evals/cases").glob("*/*/case.json")]
    assert cases
    for name, text in PROMPTS.items():
        assert not [case for case in cases if case in text] and "evals" not in text, name
