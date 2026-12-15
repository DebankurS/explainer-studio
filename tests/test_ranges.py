import json

import pytest

from explainer import cli
from explainer.ranges import frame_range, line_range


def timeline(*spans):
    return [{"index": i, "start": start, "end": end} for i, (start, end) in enumerate(spans, 1)]


LINES = timeline((0.5, 2.01), (2.61, 4.0), (5.1, 7.333))


@pytest.mark.parametrize("first, last, expected", [("3", "", (3, 3)), ("2", "5", (2, 5)), ("4", "4", (4, 4))])
def test_line_range(first, last, expected):
    assert line_range(first, last) == expected


@pytest.mark.parametrize(
    "first, last, message", [("", "3", "needs from="), ("0", "", "from=0"), ("2", "x", "to=x"), ("-1", "", "from=-1"), ("5", "2", "after")]
)
def test_bad_line_range(first, last, message):
    with pytest.raises(ValueError, match=message):
        line_range(first, last)


@pytest.mark.parametrize(
    "first, last, expected", [(1, 1, (15, 61)), (2, 2, (78, 120)), (1, 2, (15, 120)), (2, 3, (78, 219)), (3, 3, (153, 219))]
)
def test_frames_cover_the_lines_within_the_video(first, last, expected):
    assert frame_range(LINES, first, last) == expected


def test_frames_past_the_end_name_the_number_of_lines():
    with pytest.raises(ValueError, match="lines 2-4: this video has 3 lines"):
        frame_range(LINES, 2, 4)


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "WORK", tmp_path)
    (tmp_path / "x").mkdir()
    return tmp_path / "x"


def test_manim_range_is_passed_on_as_lines(work, capsys):
    assert cli.main(["draft-range", "x", "--from", "3", "--to", "5"]) == 0
    assert capsys.readouterr().out == "3-5\n"


def test_remotion_range_is_frames(work, capsys):
    (work / "package.json").write_text("{}")
    assert cli.main(["draft-range", "x", "--from", "2", "--to", ""]) == 1
    assert "run `make voiceover video=x` first" in capsys.readouterr().err
    (work / "public").mkdir()
    (work / "public" / "timeline.json").write_text(json.dumps(LINES))
    assert cli.main(["draft-range", "x", "--from", "2", "--to", ""]) == 0
    assert capsys.readouterr().out == "78-120\n"
    assert cli.main(["draft-range", "x", "--from", "9", "--to", ""]) == 1
    assert "line 9: this video has 3 lines" in capsys.readouterr().err
