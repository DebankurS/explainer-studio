import ast
import json
import re
from datetime import date
from functools import cache
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
TIMES = {1: "once", 2: "twice"}
AGENTS, README, CONTRIBUTING = "AGENTS.md", "README.md", "CONTRIBUTING.md"
STYLES, NOTES, REVIEW = "docs/STYLES.md", "docs/TECH_NOTES.md", "docs/PR_REVIEW.md"
UPKEEP, BOTS = "docs/UPKEEP.md", "scripts/bots/settings.json"
MANIM, REMOTION, SCRIPT, VOICE = "docs/agents/manim.md", "docs/agents/remotion.md", "docs/agents/script.md", "voice_kit/README.md"

FACTS = [
    ("explainer/voice.py", README, "| `{STARTER_VOICE}` (the default) |"),
    ("explainer/voice.py", NOTES, "gets an estimated length: {WORDS_PER_SECOND} words per second"),
    ("explainer/voice.py", MANIM, "shorter than the line (about {WORDS_PER_SECOND} words per second)"),
    ("explainer/narrate.py", NOTES, "up to `NARRATE_RETRIES` times (default {RETRIES})"),
    ("explainer/narrate.py", AGENTS, "`explainer narrate` tries it {RETRIES_times} more by itself"),
    ("explainer/narrate.py", README, "which is then tried again up to {RETRIES_times}"),
    ("explainer/delivery.py", NOTES, "| pause inside a sentence | over {PAUSE_IN_SENTENCE} s |"),
    ("explainer/delivery.py", NOTES, "| over {PAUSE_BETWEEN_SENTENCES} s | up to 2.00 s |"),
    ("explainer/delivery.py", NOTES, "| pace, from {PACE_WORDS} words | under {PACE[0]} or over {PACE[1]} words per second |"),
    ("explainer/delivery.py", NOTES, "| over {TAIL} s, or {TAIL_AFTER_NUMBER} s when that word has a digit |"),
    ("explainer/formats.py", STYLES, "| none | {SIZES[landscape 1080][0]}×{SIZES[landscape 1080][1]} |"),
    ("explainer/formats.py", STYLES, "| `--4k` | {SIZES[landscape 4k][0]}×{SIZES[landscape 4k][1]} |"),
    ("explainer/formats.py", STYLES, "| `--vertical` | {SIZES[vertical 1080][0]}×{SIZES[vertical 1080][1]} |"),
    ("explainer/formats.py", STYLES, "| `--vertical --4k` | {SIZES[vertical 4k][0]}×{SIZES[vertical 4k][1]} |"),
    ("explainer/formats.py", STYLES, "Every video is {FPS} fps."),
    ("explainer/formats.py", MANIM, "text at least {SAFE_AREAS[landscape][every]} units from every edge"),
    (
        "explainer/formats.py",
        MANIM,
        "{SAFE_AREAS[vertical][left]} units from the left, {SAFE_AREAS[vertical][right]} from the right, "
        "{SAFE_AREAS[vertical][top]} from the top and {SAFE_AREAS[vertical][bottom]} from the bottom",
    ),
    (
        "explainer/formats.py",
        STYLES,
        "{SAFE_AREAS[vertical][left]} units from the left, {SAFE_AREAS[vertical][right]} from the right, "
        "{SAFE_AREAS[vertical][top]} from the top and {SAFE_AREAS[vertical][bottom]} from the bottom",
    ),
    (
        "templates/remotion/src/timeline.ts",
        STYLES,
        "{landscape[every]} px on every side in landscape; {vertical[left]} left, {vertical[right]} right, "
        "{vertical[top]} top and {vertical[bottom]} bottom in vertical",
    ),
    ("explainer/manim_style.py", MANIM, "`font_size` {MIN_FONT_SIZE}+"),
    ("explainer/manim_style.py", STYLES, "with a `font_size` below {MIN_FONT_SIZE}"),
    ("explainer/publish.py", STYLES, "YouTube needs at least {MIN_CHAPTERS} chapters of {MIN_CHAPTER_SECONDS} s or more"),
    ("explainer/publish.py", MANIM, "YouTube needs at least {MIN_CHAPTERS} chapters of {MIN_CHAPTER_SECONDS} s or more"),
    ("explainer/publish.py", SCRIPT, "YouTube needs at least {MIN_CHAPTERS}, each {MIN_CHAPTER_SECONDS} s or longer"),
    (".github/workflows/pr-review.yml", REVIEW, "only {OUTSIDE_LIMIT} runs for other people's changes start by themselves in 24 hours"),
    (BOTS, UPKEEP, "| Claude runs that no command started | {claude_runs_per_day} |"),
    (BOTS, UPKEEP, "| Claude runs started by your commands | {claude_runs_by_command_per_day} |"),
    (BOTS, UPKEEP, "| of those: automatic triage | {triage_of_others_issues_per_day} |"),
    (BOTS, UPKEEP, "| New fixes | {new_fixes_per_day} |"),
    (BOTS, UPKEEP, "| Runs started by new issues that look for work | {runs_started_by_new_issues_per_day} |"),
    (BOTS, UPKEEP, "After {runs_started_by_new_issues_per_day} such runs in 24 hours"),
    (BOTS, UPKEEP, "After {failed_runs_before_pause} failed Claude runs of one bot in 24 hours"),
    (BOTS, UPKEEP, "all bots pause for {pause_hours} hours"),
    (BOTS, UPKEEP, "a later run tries again, at most {attempts_per_stop_command} times in 24 hours for the same command"),
    (
        BOTS,
        UPKEEP,
        "**One triage** may use at most ${tasks[triage][dollars]:.2f} at list prices, "
        "{tasks[triage][turns]} turns and {tasks[triage][minutes]} minutes",
    ),
    (
        BOTS,
        UPKEEP,
        "**One report on a failed check** may use at most ${tasks[checks][dollars]:.2f} at list prices, "
        "{tasks[checks][turns]} turns and {tasks[checks][minutes]} minutes",
    ),
    ("scripts/bots/checks.py", UPKEEP, "`ci.yml`, up to {LOOK_BACK_DAYS} days back"),
    ("scripts/bots/checks.py", UPKEEP, "the last {LOG_LINES} lines of each failed step"),
    ("scripts/bots/checks.py", "scripts/bots/checks.md", "the last {LOG_LINES} lines of each failed step"),
    ("scripts/bots/checks.py", UPKEEP, "Once the failure is {LOG_HOURS} hours old"),
    (BOTS, UPKEEP, "until it has run | {runs_kept_for_docs_check} |"),
    (
        BOTS,
        UPKEEP,
        "**One check of the documents** may use at most ${tasks[docs][dollars]:.2f} at list prices, "
        "{tasks[docs][turns]} turns and {tasks[docs][minutes]} minutes",
    ),
    ("scripts/bots/docs_check.py", UPKEEP, "in the first run after {START_HOUR}:00 UTC"),
    ("scripts/bots/docs_check.py", UPKEEP, "At most {MOST_BYTES} bytes of changes"),
    (BOTS, UPKEEP, "A dry run gets at most {docs_dry_run_bytes} bytes of changes"),
    ("scripts/bots/docs_issue.py", UPKEEP, "After {REMIND_DAYS} days with an open line"),
    ("scripts/bots/reminders.py", UPKEEP, "merged changes have waited more than {DOCS_DAYS} days"),
    ("scripts/bots/docs_issue.py", UPKEEP, "At most {MOST_OPEN} open lines, and {MOST_TEXT} bytes in all"),
    ("scripts/bots/docs_issue.py", UPKEEP, "A line with more than {MOST_LINE} characters is dropped"),
    ("scripts/bots/docs_issue.py", UPKEEP, "a bot may change (`{MAY_CHANGE[0]}`, `{MAY_CHANGE[1]}` and `{MAY_CHANGE[2]}`)"),
    (BOTS, REVIEW, "expect it to stop working around {claude_token_expires.day} {claude_token_expires:%B %Y}"),
    ("scripts/bots/reminders.py", REVIEW, "fail when it is less than {TOKEN_DAYS} days away"),
    ("scripts/bots/reminders.py", UPKEEP, "the Claude token expires in less than {TOKEN_DAYS} days"),
    ("scripts/bots/reminders.py", UPKEEP, "hasn't had a scheduled run for {SCHEDULE_DAYS} days"),
    ("scripts/bots/pick.py", UPKEEP, "For {STUCK_DAYS} days, the summary of each run names such open issues"),
    ("scripts/bots/issues.py", UPKEEP, "of those closed in the last {CLOSED_DAYS} days"),
    ("scripts/bots/issues.py", "scripts/bots/triage.md", "of those closed in the last {CLOSED_DAYS} days"),
]


def with_every(sides):
    same = len(set(sides.values())) == 1
    return sides | {"every": sides["left"] if same else ", ".join(f"{value} {side}" for side, value in sides.items())}


def python_values(text):
    values = {}
    for node in ast.parse(text).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            try:
                value = ast.literal_eval(node.value)
            except ValueError:
                continue
            if isinstance(value, dict):
                value = {" ".join(key) if isinstance(key, tuple) else key: item for key, item in value.items()}
                value = {key: with_every(item) if isinstance(item, dict) and "left" in item else item for key, item in value.items()}
            values[node.targets[0].id] = value
            if isinstance(value, int):
                values[f"{node.targets[0].id}_times"] = TIMES.get(value, f"{value} times")
    return values


def remotion_values(text):
    table = re.search(r"SAFE_AREAS\b[^=]*= \{\n(.*?)\n\};", text, re.S)[1]
    return {shape: with_every(dict(re.findall(r"(\w+): (\d+)", sides))) for shape, sides in re.findall(r"(\w+): \{(.*?)\}", table)}


def read_values(path, text):
    if path.endswith(".yml"):
        return yaml.safe_load(text)["env"]
    if path.endswith(".json"):
        values = json.loads(text)
        return values["limits"] | {"tasks": values["tasks"], "claude_token_expires": date.fromisoformat(values["claude_token_expires"])}
    return remotion_values(text) if path.endswith(".ts") else python_values(text)


@cache
def text_of(path):
    return (ROOT / path).read_text(encoding="utf-8")


def problem(source, document, sentence, code, text):
    try:
        expected = sentence.format(**read_values(source, code))
    except (KeyError, IndexError) as error:
        return f"{source} has no {error} any more, which this sentence in {document} needs: {sentence}"
    if expected in text:
        return None
    return (
        f"{document} doesn't say {expected!r}. The value comes from {source}. If the value changed, correct the document. "
        f"If only the wording changed, correct the sentence in tests/test_doc_facts.py: {sentence!r}"
    )


@pytest.mark.parametrize(
    ("source", "document", "sentence"), FACTS, ids=[f"{source}-{number}" for number, (source, _, _) in enumerate(FACTS)]
)
def test_the_document_states_the_value_in_the_code(source, document, sentence):
    found = problem(source, document, sentence, text_of(source), text_of(document))
    assert found is None, found


@pytest.mark.parametrize(
    ("source", "document", "old", "new", "stated"),
    [
        ("explainer/voice.py", NOTES, "WORDS_PER_SECOND = 2.6", "WORDS_PER_SECOND = 2.8", "2.8 words per second"),
        ("explainer/voice.py", README, '"kokoro:af_heart"', '"kokoro:bm_george"', "`kokoro:bm_george` (the default)"),
        ("explainer/narrate.py", AGENTS, "RETRIES = 2", "RETRIES = 3", "tries it 3 times more"),
        ("explainer/formats.py", STYLES, "(1080, 1920)", "(1080, 1350)", "1080×1350"),
        ("explainer/formats.py", MANIM, '"right": 1.1', '"right": 1.2', "1.2 from the right"),
        ("explainer/formats.py", MANIM, '"bottom": 0.5', '"bottom": 0.9', "0.9 bottom"),
        ("explainer/formats.py", MANIM, '"right": 0.5', '"right": 0.9', "0.9 right"),
        ("explainer/formats.py", MANIM, '"top": 0.5', '"top": 0.9', "0.9 top"),
        ("templates/remotion/src/timeline.ts", STYLES, "bottom: 400", "bottom: 420", "420 bottom"),
        ("templates/remotion/src/timeline.ts", STYLES, "right: 100", "right: 120", "120 right"),
        ("templates/remotion/src/timeline.ts", STYLES, "top: 100", "top: 120", "120 top"),
        ("templates/remotion/src/timeline.ts", STYLES, "bottom: 100", "bottom: 120", "120 bottom"),
        (".github/workflows/pr-review.yml", REVIEW, "OUTSIDE_LIMIT: 10", "OUTSIDE_LIMIT: 20", "only 20 runs"),
        (BOTS, UPKEEP, '"claude_runs_per_day": 10', '"claude_runs_per_day": 20', "no command started | 20 |"),
        (BOTS, UPKEEP, '"claude_runs_by_command_per_day": 30', '"claude_runs_by_command_per_day": 40', "your commands | 40 |"),
        (BOTS, REVIEW, '"claude_token_expires": "2027-12-28"', '"claude_token_expires": "2028-01-05"', "around 5 January 2028"),
    ],
)
def test_a_changed_value_names_the_document_and_the_sentence(source, document, old, new, stated):
    code = text_of(source)
    assert old in code
    facts = [
        (sentence, problem(source, document, sentence, code.replace(old, new), text_of(document)))
        for s, d, sentence in FACTS
        if (s, d) == (source, document)
    ]
    assert any(found and document in found and stated in found for _, found in facts)


@pytest.mark.parametrize(("source", "document", "sentence"), FACTS)
def test_a_changed_sentence_names_the_code(source, document, sentence):
    expected = sentence.format(**read_values(source, text_of(source)))
    found = problem(source, document, sentence, text_of(source), text_of(document).replace(expected, "something else"))
    assert found and source in found and expected in found


def test_a_value_that_is_gone_names_the_document():
    source, document, sentence = FACTS[1]
    found = problem(source, document, sentence, text_of(source).replace("WORDS_PER_SECOND = ", "PACE = "), text_of(document))
    assert document in found and "WORDS_PER_SECOND" in found


def test_no_date_needs_a_code_that_only_some_systems_know():
    files = [*(ROOT / "scripts").rglob("*.py"), *(ROOT / "tests").glob("*.py")]
    assert [path.name for path in files if re.search(r"%[-#][a-zA-Z]", path.read_text(encoding="utf-8"))] == []
