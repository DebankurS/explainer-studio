import pytest

pytest.importorskip("manim")

from manim import Text, config, tempconfig
from manim.manager import Manager

from explainer.manim_style import NarratedScene

LONG = "When a transformer reads a sentence, which of these decides how much one word looks at another?"
OPTIONS = ["A fixed table learned during training", "How well the query of one word matches the key of the other", "Their distance"]


class Asking(NarratedScene):
    VOICE = "kokoro:af_heart"

    def construct(self):
        self.card = self.ask(LONG, OPTIONS, think=3)
        self.ended = self.renderer.time


@pytest.fixture
def ask(tmp_path, monkeypatch):
    monkeypatch.setattr("explainer.voice.WORK", tmp_path)

    def run(size):
        settings = {"dry_run": True, "media_dir": str(tmp_path / "media"), "progress_bar": "none", "disable_caching": True}
        with tempconfig({**settings, "pixel_width": size[0], "pixel_height": size[1]}):
            scene = Asking()
            Manager(scene).render()
            return scene, config.frame_width

    return run


@pytest.mark.parametrize("size", [(1920, 1080), (1080, 1920)])
def test_a_long_question_fits_the_safe_area(ask, size, capsys):
    ask(size)
    assert "layout [" not in capsys.readouterr().err


def test_only_the_question_is_spoken_then_silence(ask):
    scene, _ = ask((1920, 1080))
    assert [line["text"] for line in scene._narration_log] == [LONG]
    assert scene.ended - scene._narration_log[0]["end"] == pytest.approx(3, abs=0.1)


def test_the_card_stays_and_each_option_can_be_reached(ask):
    scene, _ = ask((1920, 1080))
    assert len(scene.card) == 1 + len(OPTIONS)
    assert scene.card in scene.mobjects
    labels = [next(m for m in option.get_family() if isinstance(m, Text)).original_text for option in scene.card[1:]]
    assert labels == ["A", "B", "C"]
