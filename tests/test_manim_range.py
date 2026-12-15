import pytest

pytest.importorskip("manim")

from manim import RIGHT, Circle, Create, FadeOut, Text, tempconfig
from manim.manager import Manager

from explainer.manim_style import NarratedScene


class Four(NarratedScene):
    VOICE = "kokoro:af_heart"

    def setup(self):
        self.wait(0.2)

    def construct(self):
        self.wait(1)
        for number in range(1, 5):
            self.next_section(f"own section {number}")
            with self.vo("Same line."):
                self.play(Create(Circle()), run_time=0.5)
                self.add(Text(f"far {number}", font_size=30).move_to(9 * RIGHT))
            self.play(FadeOut(Circle()), run_time=0.2)


@pytest.fixture
def draft(tmp_path, monkeypatch):
    monkeypatch.setattr("explainer.voice.WORK", tmp_path)

    def run(lines):
        if lines:
            monkeypatch.setenv("EXPLAINER_DRAFT_LINES", lines)
        with tempconfig(
            {"dry_run": True, "frame_rate": 15, "media_dir": str(tmp_path / "media"), "progress_bar": "none", "disable_caching": True}
        ):
            scene = Four()
            Manager(scene).render()
        return [i for i, animation in enumerate(scene.renderer.animations_hashes) if animation]

    return run


def test_only_the_lines_animations_are_rendered(draft, tmp_path, capsys):
    assert draft("2-3") == [5, 6, 7, 8, 9]
    assert not (tmp_path / "tests" / "timeline.json").exists()
    warnings = capsys.readouterr().err
    assert "far 3" in warnings and "far 4" not in warnings


def test_one_line(draft):
    assert draft("4-4") == [11, 12]


def test_without_a_range_everything_is_rendered(draft, tmp_path):
    assert draft(None) == list(range(14))
    assert (tmp_path / "tests" / "timeline.json").exists()


@pytest.mark.parametrize("lines, wanted", [("4-6", "lines 4-6"), ("9-9", "line 9")])
def test_past_the_end(draft, lines, wanted, capsys):
    with pytest.raises(SystemExit) as stop:
        draft(lines)
    assert stop.value.code == 1
    assert f"can't draft {wanted}: this video has 4 lines" in capsys.readouterr().err
