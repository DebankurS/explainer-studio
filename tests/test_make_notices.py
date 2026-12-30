import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from explainer import app

ROOT = Path(__file__).resolve().parents[1]
MAKEFILE = (ROOT / "Makefile").read_text()
TARGETS = re.search(r"^\.PHONY: (.*)$", MAKEFILE, re.MULTILINE)[1].split()
MIGRATE = "make migrate is going away without a replacement. It is only for videos made with version 0.7 or older."
SCRIPT = "uv run python scripts/dev.py"
CASES = [
    ("manim", "help", "explainer --help"),
    ("manim", "setup", "uv run explainer setup"),
    ("manim", "models", "uv run explainer setup"),
    ("manim", "models training=1", "uv run explainer setup"),
    ("manim", "deploy-gpu", "explainer setup --gpu"),
    ("manim", "new", "explainer new <name>"),
    ("manim", "new name=attention style=manim", "explainer new attention --style manim"),
    ("manim", "draft", "explainer draft <name>"),
    ("manim", "draft video=attention", "explainer draft attention"),
    ("manim", "draft video=attention from=12", "explainer draft attention --lines 12"),
    ("manim", "draft video=attention from=12 to=15 format=vertical", "explainer draft attention --lines 12-15 --vertical"),
    ("remotion", "studio video=attention", "explainer draft attention --live"),
    ("manim", "sheet video=attention every=1", "explainer sheet attention"),
    ("manim", "names video=attention", "explainer narrate attention --names-only"),
    ("manim", "narrate video=attention publish=1 fresh=1", "explainer narrate attention --publish --fresh"),
    ("manim", "render video=attention format=vertical quality=4k", "explainer render attention --vertical --4k"),
    ("manim", "render video=attention where=remote keep=1", "explainer render attention --remote --keep"),
    ("remotion", "voiceover video=attention publish=1", "explainer narrate attention --publish"),
    ("voiceover", "voiceover video=attention", "explainer finish attention"),
    ("voiceover", "voiceover video=attention publish=1 keep=1", "explainer finish attention --publish --keep"),
    (
        "voiceover",
        "voiceover video=attention fresh=1 keep=1",
        "explainer narrate attention --fresh, then explainer render attention --keep",
    ),
    ("manim", "finish video='one two' quality=4k publish=1", "explainer finish one two --publish --4k"),
    (
        "manim",
        "finish video='one two' fresh=1 keep=1",
        "explainer narrate one --fresh, explainer narrate two --fresh, then explainer finish one two --keep",
    ),
    ("manim", "finish video='one spoken' keep=1", "explainer finish one spoken --keep"),
    ("manim", "finish video='one spoken' quality=4k keep=1", "explainer finish one --4k --keep, then explainer finish spoken --keep"),
    ("manim", "finish video=spoken format=vertical", "explainer finish spoken"),
    ("manim", "finish video='one spoken' where=remote", "explainer finish one spoken --remote"),
    (
        "manim",
        "finish video='one spoken' quality=4k where=remote",
        "explainer finish one --4k --remote, then explainer finish spoken --remote",
    ),
    (
        "manim",
        "finish video=one where=remote fresh=1",
        "explainer narrate one --fresh --remote, then explainer finish one --remote",
    ),
    ("manim", "redo", 'explainer redo <name> "<phrase>"'),
    ("manim", 'redo video=attention match="it\'s a rate, see"', 'explainer redo attention "it\'s a rate, see"'),
    ("manim", "redo video=attention match=rate publish=1", 'explainer narrate attention --publish, then explainer redo attention "rate"'),
    ("voiceover", "redo video=attention match=rate", 'explainer redo attention "rate", then explainer render attention --keep'),
    ("manim", "session name=02_a", "explainer voice new 02_a"),
    (
        "manim",
        "session name=02_a packs='core numbers' talk=4 prompts='story explain'",
        "explainer voice new 02_a --packs core numbers --talk 4 --prompts story explain",
    ),
    ("manim", "record session=02_a take=part1", "explainer voice record 02_a part1"),
    ("manim", "record session=02_a take=part1 mic=change", "explainer voice record 02_a part1 --choose-mic"),
    ("manim", "record session=02_a take=part1 check=1", "explainer voice record 02_a part1 --check"),
    ("manim", "voice-process fresh=1", "explainer voice process --fresh"),
    ("manim", "train version=v2 epochs=400", "explainer voice train v2 --epochs 400"),
    ("manim", "train-status version=v2", "explainer voice status v2"),
    (
        "manim",
        "train-eval version=v2 ckpts='1800 2400' refs=s02+s05",
        "explainer voice eval v2 --checkpoints 1800 2400 --refs s02+s05",
    ),
    ("manim", "lint", f"{SCRIPT} check"),
    ("manim", "format", f"{SCRIPT} format"),
    ("manim", "check", f"{SCRIPT} check"),
    ("manim", "review-evals", f"{SCRIPT} review-evals"),
    ("manim", "migrate", None),
]
OLD_COMMAND = re.compile(rf"\bmake (?:{'|'.join(TARGETS)})\b(?!-)")
MAY_NAME_MAKE = ("Makefile", "tests/", "scripts/review/evals/cases/")
AUDIO_WOULD_BE_MADE_AGAIN = {
    ("voice_kit/engines/kokoro_gen.py", "make models"),
    ("voice_kit/sessions/02_general/script.md", "make record"),
}
REVIEWER_WOULD_NEED_NEW_TEST_RUNS = {("scripts/review/prompts/review.md", "make check")}

needs_make = pytest.mark.skipif(not shutil.which("make"), reason="needs make")


@pytest.fixture
def make(tmp_path):
    programs, folder = tmp_path / "bin", tmp_path / "repo"
    programs.mkdir()
    for name in ("uv", "explainer"):
        (programs / name).write_text("#!/bin/sh\n")
        (programs / name).chmod(0o755)
    (folder / "scripts").mkdir(parents=True)
    (folder / "scripts/migrate.sh").symlink_to(programs / "uv")
    (folder / "config.env").touch()
    (folder / "Makefile").symlink_to(ROOT / "Makefile")

    def run(style, words):
        (folder / ".work/spoken").mkdir(parents=True)
        (folder / ".work/spoken/script.md").touch()
        for video in ("attention", "one", "two"):
            work = folder / ".work" / video
            work.mkdir(parents=True)
            for name in {"manim": [f"{video}.py"], "remotion": ["script.md", "package.json"], "voiceover": ["script.md"]}[style]:
                (work / name).touch()
        env = {"PATH": f"{programs}:/usr/bin:/bin"}
        return subprocess.run(["make", *shlex.split(words)], cwd=folder, env=env, capture_output=True, text=True)

    run.programs = programs
    return run


def commands_in(notice):
    return [part.removeprefix("then ") for part in re.split(r", (?=then |explainer )", notice)]


@needs_make
@pytest.mark.parametrize(("style", "words", "use"), CASES)
def test_a_target_says_what_to_use_instead(make, style, words, use):
    notice = f"make {words.split()[0]} is going away. Use: {use}" if use else MIGRATE
    done = make(style, words)
    assert done.stderr.splitlines()[0] == notice
    assert "is going away" not in done.stdout


def test_every_target_is_covered():
    assert {words.split()[0] for _, words, _ in CASES} == set(TARGETS)
    assert set(re.findall(r"^([a-z][\w-]*):(?! \w+ =)", MAKEFILE, re.MULTILINE)) == set(TARGETS)


@pytest.mark.parametrize("command", [command for _, _, use in CASES if use for command in commands_in(use)])
def test_the_new_command_exists(command):
    if command.startswith(SCRIPT):
        done = subprocess.run([sys.executable, "-S", "-P", ROOT / "scripts/dev.py", "--help"], capture_output=True, text=True, check=True)
        assert command.split()[-1] in done.stdout
        return
    words = shlex.split(command.removeprefix("uv run ").replace("<name>", "name"))[1:]
    if words == ["--help"]:
        return
    args = app.parse(words)
    shown = app.build_parser()[1][args.command].format_help()
    assert all(word in shown for word in words if word.startswith("--"))


@needs_make
def test_without_the_shortcut_the_notice_names_a_command_that_works(make):
    (make.programs / "explainer").unlink()
    assert (
        make("manim", "draft video=attention").stderr.splitlines()[0] == "make draft is going away. Use: uv run explainer draft attention"
    )


@needs_make
@pytest.mark.parametrize(
    ("words", "missing"),
    [("draft", "video="), ("new", "name="), ("redo video=attention", "match="), ("record session=a", "take="), ("train", "version=")],
)
def test_a_missing_option_is_named(make, words, missing):
    done = make("manim", words)
    assert done.returncode and f"{missing} is missing" in done.stderr


def test_no_doc_or_message_names_a_make_command():
    listed = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    found = set()
    for name in listed:
        if name.startswith(MAY_NAME_MAKE) or (ROOT / name).is_symlink():
            continue
        found |= {(name, old) for old in OLD_COMMAND.findall((ROOT / name).read_text(encoding="utf-8", errors="ignore"))}
    assert found == AUDIO_WOULD_BE_MADE_AGAIN | REVIEWER_WOULD_NEED_NEW_TEST_RUNS
