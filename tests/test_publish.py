import json
import wave

import numpy as np
import pytest

from explainer import publish
from explainer.checks import record_check
from explainer.script import assemble, parse_script
from explainer.voice import line_key, spoken_text

KOKORO = "kokoro:af_heart"
PLAIN = "One two.\n\n[pause 1.5]\n\nThree four five.\n\nSix.\n"
HEADED = "# Title\n\n## Intro\n\nOne two.\n\n[pause 1.5]\n\n### Detail\n\n## Middle part\nThree four five.\n\nSix.\n"


def script_of(folder, text):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "script.md"
    path.write_text(text)
    return path


def narrate(script, voice_dir, seconds=1.0, rate=24000):
    voice_dir.mkdir(parents=True, exist_ok=True)
    for entry in parse_script(script):
        if "text" in entry:
            wav = voice_dir / f"{line_key(spoken_text(entry['text'], KOKORO), KOKORO)}.wav"
            record_check(wav)
            with wave.open(str(wav), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(rate)
                w.writeframes((np.ones(int(seconds * rate), dtype="<i2") * 1000).tobytes())


def timeline_of(*lines):
    return [
        {"index": i, "start": start, "end": end, "text": text, "file": None, "words": []} for i, (start, end, text) in enumerate(lines, 1)
    ]


def at(*pairs):
    return [{"title": title, "start": start} for title, start in pairs]


def test_parse_script_yields_second_level_headings_only(tmp_path):
    entries = parse_script(script_of(tmp_path, "# T\n\n## Intro to C# ##\nA.\n### Sub\nB.\n\n##\n\n##No space\n"))
    assert entries == [{"heading": "Intro to C#"}, {"text": "A."}, {"text": "B."}]


def test_headings_leave_the_voice_over_unchanged(tmp_path):
    plain, headed = script_of(tmp_path / "a", PLAIN), script_of(tmp_path / "b", HEADED)
    narrate(plain, tmp_path / "voice")
    for script in (plain, headed):
        assemble(script, KOKORO, tmp_path / "voice", script.parent / "out")
    for name in ("voiceover.wav", "timeline.json", "subtitles.srt", "captions.json"):
        assert (plain.parent / "out" / name).read_bytes() == (headed.parent / "out" / name).read_bytes()


def test_script_chapters_start_at_their_first_line_and_the_first_at_zero(tmp_path, capsys):
    timeline = timeline_of((0.5, 1.5, "One two."), (3.6, 5.6, "Three four five."), (6.2, 7, "Six."))
    assert publish.script_chapters(parse_script(script_of(tmp_path, HEADED)), timeline) == at(("Intro", 0), ("Middle part", 3.6))
    assert capsys.readouterr().err == ""


def test_headings_without_narration_are_dropped_with_a_warning(tmp_path, capsys):
    script = script_of(tmp_path, "## Empty\n\n## Intro\n\nA.\n\n## End\n\n[pause 2]\n")
    assert publish.script_chapters(parse_script(script), timeline_of((0.5, 1, "A."))) == at(("Intro", 0))
    err = capsys.readouterr().err
    assert "'Empty'" in err and "'End'" in err and "'Intro'" not in err


def test_a_script_edited_after_narration_keeps_the_chapters_it_can_place(tmp_path, capsys):
    script = script_of(tmp_path, "## Intro\n\nReworded.\n\nB.\n\n## New\n\nNever narrated.\n\n## End\n\nC.\n")
    timeline = timeline_of((0.5, 1, "A."), (2, 3, "B."), (4, 5, "C."))
    assert publish.script_chapters(parse_script(script), timeline) == at(("Intro", 0), ("End", 4))
    err = capsys.readouterr().err
    assert "narrate it again" in err and "'New'" in err


def test_repeated_lines_map_in_order(tmp_path):
    script = script_of(tmp_path, "## One\n\nSame.\n\n## Two\n\nSame.\n")
    assert publish.script_chapters(parse_script(script), timeline_of((0.5, 1, "Same."), (9, 10, "Same."))) == at(("One", 0), ("Two", 9))


def test_chapter_lines_round_down_and_gain_hours():
    text = publish.chapters_text(at(("Intro", 0), ("Middle", 59.99), ("Late", 3599.9), ("Hour", 3600), ("End", 36061.2)))
    assert text == "0:00 Intro\n0:59 Middle\n59:59 Late\n1:00:00 Hour\n10:01:01 End\n"


@pytest.mark.parametrize(
    "chapters, duration, expected",
    [
        ([], 5, None),
        (at(("A", 0), ("B", 10), ("C", 20.4)), 30.5, None),
        (at(("A", 0), ("B", 10.05), ("C", 20.1)), 31, None),
        (at(("A", 0), ("B", 20)), 40, ["at least 3 chapters"]),
        (at(("A", 0), ("B", 9.9), ("C", 30)), 35, ["at least 10 s", "'A'", "'C'"]),
        (at(("A", 2), ("B", 20), ("C", 40)), 60, ["0:00", "'A'"]),
    ],
)
def test_youtube_rules(chapters, duration, expected):
    warning = publish.youtube_warning(chapters, duration)
    if expected is None:
        assert warning is None
    else:
        assert all(part in warning for part in expected)
        assert "'B'" not in warning


def test_transcript_groups_lines_by_chapter():
    timeline = timeline_of((0.5, 1, "A."), (2, 3, "B."), (4, 5, "C."))
    assert publish.transcript_text(at(("Intro", 0), ("End", 4)), timeline) == "Intro\n\nA.\n\nB.\n\nEnd\n\nC.\n"
    assert publish.transcript_text([], timeline) == "A.\n\nB.\n\nC.\n"


def test_transcript_keeps_a_line_that_is_already_being_spoken_when_its_chapter_starts():
    assert publish.transcript_text(at(("Intro", 0), ("End", 2.5)), timeline_of((0, 1, "A."), (2, 3, "B."))) == "Intro\n\nA.\n\nB.\n\nEnd\n"


def test_voice_over_files(tmp_path, capsys):
    def publish_it(script):
        _, _, seconds = assemble(script, KOKORO, script.parent / "voice", out)
        publish.publish_voiceover(script, out, seconds)

    script = script_of(tmp_path / "work" / "demo", HEADED)
    narrate(script, tmp_path / "work" / "demo" / "voice")
    out = tmp_path / "output" / "demo"
    publish_it(script)
    assert (out / "chapters.txt").read_text() == "0:00 Intro\n0:03 Middle part\n"
    assert (out / "transcript.txt").read_text() == "Intro\n\nOne two.\n\nMiddle part\n\nThree four five.\n\nSix.\n"
    assert "at least 3 chapters" in capsys.readouterr().err
    script.write_text(PLAIN)
    publish_it(script)
    assert not (out / "chapters.txt").exists()
    assert (out / "transcript.txt").read_text() == "One two.\n\nThree four five.\n\nSix.\n"
    assert capsys.readouterr().err == ""


@pytest.fixture
def project(tmp_path):
    work, mp4 = tmp_path / "work" / "demo", tmp_path / "output" / "demo.mp4"
    work.mkdir(parents=True)
    mp4.parent.mkdir()
    mp4.write_bytes(b"video")
    return work, mp4


LINES = timeline_of((0.5, 4, "A."), (5, 9, "B."), (11, 14, "C."))


def test_the_files_next_to_a_video_manim(project, capsys):
    work, mp4 = project
    before = mp4.read_bytes()
    (work / "timeline.json").write_text(json.dumps(LINES))
    (work / "chapters.json").write_text(json.dumps(at(("Intro", 0.4), ("End", 11))))
    publish.publish_video(work, mp4, 15)
    assert sorted(p.name for p in mp4.parent.iterdir()) == ["demo.chapters.txt", "demo.mp4", "demo.srt", "demo.transcript.txt"]
    assert mp4.read_bytes() == before
    assert (mp4.parent / "demo.chapters.txt").read_text() == "0:00 Intro\n0:11 End\n"
    assert (mp4.parent / "demo.srt").read_text().startswith("1\n00:00:00,500 --> 00:00:04,000\nA.\n\n2\n")
    warnings = capsys.readouterr().err.strip().splitlines()
    assert len(warnings) == 1 and "'End'" in warnings[0]


def test_the_files_next_to_a_video_remotion(project):
    work, mp4 = project
    (work / "package.json").write_text("{}")
    script_of(work, "# T\n\n## Intro\n\nA.\n\nB.\n\n## End\n\nC.\n")
    (work / "public").mkdir()
    (work / "public" / "timeline.json").write_text(json.dumps(LINES))
    publish.publish_video(work, mp4, 15)
    assert (mp4.parent / "demo.chapters.txt").read_text() == "0:00 Intro\n0:11 End\n"
    assert (mp4.parent / "demo.transcript.txt").read_text() == "Intro\n\nA.\n\nB.\n\nEnd\n\nC.\n"
    assert (mp4.parent / "demo.srt").exists()


def test_the_files_next_to_a_video_without_chapters_removes_an_old_chapters_file(project, capsys):
    work, mp4 = project
    (mp4.parent / "demo.chapters.txt").write_text("0:00 Old\n")
    (work / "timeline.json").write_text(json.dumps(LINES))
    (work / "chapters.json").write_text("[]")
    publish.publish_video(work, mp4, 15)
    assert sorted(p.name for p in mp4.parent.iterdir()) == ["demo.mp4", "demo.srt", "demo.transcript.txt"]
    assert capsys.readouterr().err == ""
