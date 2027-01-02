import pytest

from explainer.ranges import frame_range, line_range


def timeline(*spans):
    return [{"index": i, "start": start, "end": end} for i, (start, end) in enumerate(spans, 1)]


LINES = timeline((0.5, 2.01), (2.61, 4.0), (5.1, 7.333))


@pytest.mark.parametrize("text, expected", [("3", (3, 3)), ("2-5", (2, 5)), ("4-4", (4, 4))])
def test_line_range(text, expected):
    assert line_range(text) == expected


@pytest.mark.parametrize("text", ["", "-3", "0", "2-x", "3-", "1-2-3", "²", "5-2"])
def test_bad_line_range(text):
    with pytest.raises(ValueError, match="12-15"):
        line_range(text)


@pytest.mark.parametrize(
    "first, last, expected", [(1, 1, (15, 61)), (2, 2, (78, 120)), (1, 2, (15, 120)), (2, 3, (78, 219)), (3, 3, (153, 219))]
)
def test_frames_cover_the_lines_within_the_video(first, last, expected):
    assert frame_range(LINES, first, last) == expected


def test_frames_past_the_end_name_the_number_of_lines():
    with pytest.raises(ValueError, match="lines 2-4: this video has 3 lines"):
        frame_range(LINES, 2, 4)


def test_live_check():
    assert line_range
