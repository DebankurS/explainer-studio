import sys
from importlib import import_module
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

tables = import_module("doc_tables")


@pytest.fixture
def readme(tmp_path):
    path = tmp_path / "README.md"
    path.write_text(tables.with_tables((ROOT / "README.md").read_text(encoding="utf-8")), encoding="utf-8")
    return path


def rows(readme):
    return [line for line in readme.read_text(encoding="utf-8").splitlines() if line.startswith("| `explainer ")]


def add_to_sheet(monkeypatch, *flags, **settings):
    build = tables.app.build_parser

    def with_more():
        parser, parsers = build()
        parsers["sheet"].add_argument(*flags, **settings)
        return parser, parsers

    monkeypatch.setattr(tables.app, "build_parser", with_more)


def test_the_tables_hold_every_command_once(readme):
    named = [row.split("`")[1] for row in rows(readme)]
    assert len(named) == len(tables.app.COMMANDS)
    for command in tables.app.COMMANDS:
        assert sum(name == f"explainer {command}" or name.startswith(f"explainer {command} [") for name in named) == 1, command


def test_a_row_has_the_arguments_the_visible_options_and_the_summary(readme):
    assert r"| `explainer new [<name>] [--style manim\|remotion\|voiceover] [--vertical]` | start a video |" in rows(readme)
    render = r"| `explainer render [<name>] [--vertical\|--landscape] [--4k] [--remote] [--keep]` | make the final result |"
    assert render in rows(readme)
    assert any(row.startswith("| `explainer voice train [<version>] [--epochs 300]` |") for row in rows(readme))
    assert any("[--checkpoints 1800 …]" in row for row in rows(readme))


def test_options_that_help_hides_or_every_command_has_are_left_out(readme):
    text = "\n".join(rows(readme))
    assert not any(option in text for option in ("--every", "--finishing", "--mixed", "--json", "--help"))


def test_a_new_option_fails_the_check_until_the_tables_are_written(readme, monkeypatch, capsys):
    assert tables.main(["--check"], readme) == 0
    add_to_sheet(monkeypatch, "--wide", action="store_true", help="make it wide")
    before = readme.read_text(encoding="utf-8")
    capsys.readouterr()
    assert tables.main(["--check"], readme) == 1
    shown = capsys.readouterr().out
    assert "+| `explainer sheet [<name>] [--wide]` |" in shown and "uv run python scripts/dev.py docs" in shown
    assert readme.read_text(encoding="utf-8") == before
    assert tables.main([], readme) == 0
    assert tables.main(["--check"], readme) == 0


def test_a_hidden_option_changes_nothing(readme, monkeypatch):
    add_to_sheet(monkeypatch, "--secret", help=tables.argparse.SUPPRESS)
    assert tables.main(["--check"], readme) == 0


def test_a_row_edited_by_hand_fails_the_check_and_the_text_around_it_is_kept(readme):
    good = readme.read_text(encoding="utf-8")
    readme.write_text(good.replace("| start a video |", "| starts a video |"), encoding="utf-8")
    assert tables.main(["--check"], readme) == 1
    assert tables.main([], readme) == 0
    assert readme.read_text(encoding="utf-8") == good


@pytest.mark.parametrize("name", tables.TABLES)
@pytest.mark.parametrize("which", [0, 1])
def test_a_missing_marker_fails_and_is_named(readme, capsys, name, which):
    marker = tables.markers(name)[which]
    text = readme.read_text(encoding="utf-8").replace(marker, "")
    readme.write_text(text, encoding="utf-8")
    assert tables.main([], readme) == 1
    assert marker in capsys.readouterr().out and readme.read_text(encoding="utf-8") == text
