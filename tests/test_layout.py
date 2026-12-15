import pytest

pytest.importorskip("manim")

from manim import DOWN, RIGHT, UP, Text, config, tempconfig

from explainer.manim_style import NarratedScene


def warnings(capsys, size, *positions):
    with tempconfig({"dry_run": True, "pixel_width": size[0], "pixel_height": size[1]}):
        scene = NarratedScene()
        frame = (config.frame_width, config.frame_height)
        scene.add(*[Text("hi", font_size=30, disable_ligatures=True).move_to(p) for p in positions])
        scene.check_layout("A line.")
    return frame, capsys.readouterr().err


@pytest.mark.parametrize("position", [3.5 * RIGHT, 5 * DOWN, 6 * UP, 3.6 * -RIGHT])
def test_vertical_safe_area(capsys, position):
    frame, err = warnings(capsys, (1080, 1920), position)
    assert frame == pytest.approx((8, 128 / 9))
    assert "outside the vertical safe area: 'hi' by" in err


@pytest.mark.parametrize("position", [2.5 * RIGHT, 3.8 * DOWN, 5.3 * UP, 3.1 * -RIGHT])
def test_inside_the_vertical_safe_area(capsys, position):
    assert warnings(capsys, (1080, 1920), position)[1] == ""


def test_landscape_keeps_its_margins(capsys):
    frame, err = warnings(capsys, (1920, 1080), 3.5 * RIGHT, 3 * DOWN, 6 * RIGHT)
    assert frame == pytest.approx((128 / 9, 8))
    assert err == ""
    assert "outside the landscape safe area" in warnings(capsys, (1920, 1080), 7 * RIGHT)[1]
