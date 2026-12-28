import json

import numpy as np
import pytest
import soundfile as sf

pytest.importorskip("manim")

from manim import Circle, Create, tempconfig
from manim.manager import Manager

from explainer.checks import FINAL_RENDER, record_check
from explainer.manim_style import NarratedScene
from explainer.voice import line_key

KOKORO = "kokoro:af_heart"
LINES = ["First line.", "Second line.", "Third line."]


class Three(NarratedScene):
    VOICE = KOKORO

    def construct(self):
        for text in LINES:
            with self.vo(text):
                self.play(Create(Circle()), run_time=0.5)


@pytest.fixture
def render(tmp_path, monkeypatch):
    monkeypatch.setattr("explainer.voice.WORK", tmp_path)
    voice_dir = tmp_path / "tests" / "voice"
    voice_dir.mkdir(parents=True)

    def run(final, checked=(), unchecked=()):
        for text in (*checked, *unchecked):
            wav = voice_dir / f"{line_key(text, KOKORO)}.wav"
            sf.write(wav, np.zeros(24000), 24000, subtype="PCM_16")
            if text in checked:
                record_check(wav)
        if final:
            monkeypatch.setenv(FINAL_RENDER, "1")
        else:
            monkeypatch.delenv(FINAL_RENDER, raising=False)
        settings = {
            "dry_run": True,
            "frame_rate": 15,
            "media_dir": str(tmp_path / "media"),
            "progress_bar": "none",
            "disable_caching": True,
        }
        with tempconfig(settings):
            scene = Three()
            Manager(scene).render()
        return scene

    return run


def test_a_final_render_names_the_lines_without_checked_audio(render, tmp_path, capsys):
    with pytest.raises(SystemExit) as stop:
        render(True, checked=LINES[:1], unchecked=LINES[1:2])
    assert stop.value.code == 1
    err = capsys.readouterr().err
    assert "line 2: Second line." in err and "line 3: Third line." in err and "First line." not in err
    assert "make narrate video=tests" in err
    assert not (tmp_path / "tests" / "timeline.json").exists()


def test_a_final_render_with_checked_audio_goes_ahead(render, tmp_path):
    scene = render(True, checked=LINES)
    assert all(scene.renderer.animations_hashes)
    assert all(line["file"] for line in json.loads((tmp_path / "tests" / "timeline.json").read_text()))


def test_nothing_is_drawn_after_the_first_line_without_checked_audio(render, monkeypatch):
    drawn = []
    play = NarratedScene.play
    monkeypatch.setattr(NarratedScene, "play", lambda self, *a, **k: (play(self, *a, **k), drawn.append(self.renderer.skip_animations)))
    with pytest.raises(SystemExit):
        render(True, checked=LINES[:1])
    assert drawn == [False, False, True, True, True, True]


def test_a_draft_or_dry_run_works_without_audio(render, tmp_path):
    render(False, unchecked=LINES[:1])
    timeline = json.loads((tmp_path / "tests" / "timeline.json").read_text())
    assert [line["file"] for line in timeline] == [None, None, None]
