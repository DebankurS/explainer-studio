import json

import pytest

pytest.importorskip("manim")

from manim import Circle, Create, config, tempconfig

from explainer.manim_style import NarratedScene


class Demo(NarratedScene):
    VOICE = "kokoro:af_heart"

    def construct(self):
        self.wait(1)
        self.chapter("Intro")
        with self.vo("one two three four five six seven eight nine ten eleven twelve thirteen", pad=0.5):
            self.play(Create(Circle()), run_time=1)
        with self.vo("one two three four five six seven eight nine ten eleven twelve thirteen", pad=0.5):
            self.chapter("Middle")
        self.chapter("End")
        with self.vo("Bye."):
            pass


class OwnNames(NarratedScene):
    VOICE = "kokoro:af_heart"

    def construct(self):
        self.chapters = self.narration = "a scene's own attributes"
        self.chapter("Intro")
        with self.vo("Bye."):
            pass


def test_a_scene_can_use_its_own_chapters_and_narration(tmp_path, monkeypatch):
    monkeypatch.setattr("explainer.voice.WORK", tmp_path)
    with tempconfig({"dry_run": True, "media_dir": str(tmp_path / "media"), "progress_bar": "none"}):
        OwnNames().render()
    assert json.loads((tmp_path / "tests" / "chapters.json").read_text()) == [{"title": "Intro", "start": 0}]


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.setattr("explainer.voice.WORK", tmp_path)
    folder = tmp_path / "tests"
    with tempconfig({"dry_run": True, "frame_rate": 30, "media_dir": str(tmp_path / "media"), "progress_bar": "none"}):
        assert config.frame_rate == 30
        Demo().render()
    return folder


def test_scene_writes_line_and_chapter_times(work):
    timeline = json.loads((work / "timeline.json").read_text())
    assert [e["index"] for e in timeline] == [1, 2, 3]
    assert [e["start"] for e in timeline] == pytest.approx([1, 6.5, 12], abs=0.1)
    assert [e["end"] - e["start"] for e in timeline] == pytest.approx([5, 5, 1], abs=0.01)
    assert timeline[0]["file"] is None
    assert timeline[1]["words"][0]["start"] == pytest.approx(timeline[1]["start"], abs=0.001)
    assert timeline[1]["words"][-1]["end"] == pytest.approx(timeline[1]["end"], abs=0.01)
    chapters = json.loads((work / "chapters.json").read_text())
    assert [c["title"] for c in chapters] == ["Intro", "Middle", "End"]
    assert [c["start"] for c in chapters] == [timeline[0]["start"], timeline[1]["start"], timeline[2]["start"]]
