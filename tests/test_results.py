import json
import shutil
from pathlib import Path

import pytest
from test_render import LINES, STYLES, everything, narrator, start, tools

from explainer import app
from explainer import results as module
from explainer.finish import finish
from explainer.render import render
from explainer.results import move, place_of, playlists

assert narrator and tools
WIDE = ["topic.mp4", "topic.srt", "topic.chapters.txt", "topic.transcript.txt"]
VIDEO = [*WIDE, "topic.4k.mp4", "topic.vertical.mp4", "topic.vertical.srt", "topic.vertical.4k.mp4"]
VOICE = ["voiceover.wav", "timeline.json", "subtitles.srt"]


def put(folder, *names):
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / name).write_text(f"{folder.name}/{name}")


def tree(folder):
    return {path.relative_to(folder).as_posix(): path.read_text() for path in folder.rglob("*") if path.is_file()}


@pytest.fixture
def output(tmp_path, monkeypatch):
    monkeypatch.setattr(module.config, "OUTPUT", tmp_path / "output")
    put(tmp_path / "output")
    return tmp_path / "output"


def test_every_version_and_text_file_moves_in_and_out_again(output):
    put(output, *VIDEO, "topic2.mp4", "topic.final.mp4", "topic.notes.txt")
    before = tree(output)
    result = move(["topic"], "ml")
    assert result.ok, result.message
    assert sorted(path.name for path in (output / "ml").iterdir()) == sorted(VIDEO)
    assert sorted(path.name for path in output.iterdir()) == ["ml", "topic.final.mp4", "topic.notes.txt", "topic2.mp4"]
    assert sorted(result.files) == sorted(str(output / "ml" / name) for name in VIDEO)
    assert "output/ml/" in result.message and result.next == "explainer play ml/"
    assert move(["topic"], "output").next == "explainer play topic"
    assert tree(output) == before
    assert not (output / "ml").exists()


def test_a_voice_over_moves_in_and_out_again(output):
    put(output / "talk", *VOICE)
    before = tree(output)
    assert move(["talk"], "ml").ok
    assert sorted(tree(output)) == sorted(f"ml/talk/{name}" for name in VOICE)
    assert [folder.name for folder in playlists(output)] == ["ml"]
    assert move(["talk"], "output").ok
    assert tree(output) == before


def test_several_at_once_and_from_one_folder_to_another(output):
    put(output, "a.mp4")
    put(output / "b", *VOICE)
    put(output / "old", "c.mp4", "stays.mp4")
    assert move(["a", "b", "c", "a"], "new").ok
    assert sorted(tree(output)) == sorted(["new/a.mp4", *(f"new/b/{name}" for name in VOICE), "new/c.mp4", "old/stays.mp4"])


def test_into_a_part_and_out_again(output):
    put(output, *VIDEO)
    put(output / "talk", *VOICE)
    before = tree(output)
    result = move(["topic", "talk"], "ml/1_part")
    assert result.ok and result.next == "explainer play ml/1_part/"
    assert sorted(tree(output)) == sorted([f"ml/1_part/{name}" for name in VIDEO] + [f"ml/1_part/talk/{name}" for name in VOICE])
    assert place_of("topic", output) == output / "ml/1_part"
    assert move(["topic"], "ml").ok and (output / "ml/topic.mp4").is_file()
    assert move(["topic", "talk"], "output").ok
    assert tree(output) == before and not (output / "ml").exists()


@pytest.mark.parametrize("to", ["ml/", "output/ml", "output/ml/"])
def test_other_ways_to_write_a_folder(output, to):
    put(output, "topic.mp4")
    assert move(["topic"], to).ok
    assert list(tree(output)) == ["ml/topic.mp4"]


def test_a_part_cannot_be_in_a_voice_over(output):
    put(output, "topic.mp4")
    put(output / "talk", *VOICE)
    refused(output, ["topic"], "talk/part", "name_taken")
    refused(output, ["topic"], "ml/talk", "name_taken")


def test_a_video_that_is_already_there(output):
    put(output / "ml", "topic.mp4")
    result = move(["topic"], "ml")
    assert (result.ok, result.files) == (True, []) and "already in output/ml/" in result.message


def refused(output, videos, to, reason):
    before = tree(output), sorted(output.iterdir())
    result = move(videos, to)
    assert (result.ok, result.reason) == (False, reason), result.message
    assert result.next and "Nothing was" in result.message
    assert (tree(output), sorted(output.iterdir())) == before
    return result


def test_a_voice_over_cannot_have_the_name_of_a_folder(output):
    put(output / "talk", "topic.mp4")
    put(output / "ml/talk", *VOICE)
    refused(output, ["talk"], "output", "name_taken")
    refused(output, ["talk"], "other", "name_taken")


@pytest.mark.parametrize("place", ["talk", "ml/talk"])
def test_a_folder_cannot_have_the_name_of_a_voice_over(output, place):
    put(output, "topic.mp4")
    put(output / place, *VOICE)
    refused(output, ["topic"], "talk", "name_taken")
    refused(output, ["talk"], "talk", "name_taken")


@pytest.mark.parametrize("style", STYLES)
def test_a_name_in_two_places(output, style):
    for place in (output, output / "ml"):
        put(place / "topic", *VOICE) if style == "voiceover" else put(place, "topic.vertical.mp4")
    assert "output and output/ml" in refused(output, ["topic"], "other", "two_places").message


@pytest.mark.parametrize("there", ["topic.vertical.srt", "topic.4k.mp4.d"])
def test_a_move_never_replaces_a_file(output, there):
    put(output, *VIDEO, "first.mp4")
    if there.endswith(".d"):
        put(output / "ml" / there.removesuffix(".d"), "something")
    else:
        put(output / "ml", there)
    result = refused(output, ["first", "topic"], "ml", "already_exists")
    assert result.problems == [{"exists": f"output/ml/{there.removesuffix('.d')}"}]


def test_subtitles_of_something_else_are_not_picked_up(output):
    put(output, "topic.mp4")
    put(output / "ml", "topic.srt")
    refused(output, ["topic"], "ml", "already_exists")


@pytest.mark.parametrize(
    "to", ["", "/", ".", "..", "../else", "a/..", "a//b", "a/b/c", "output/a/b/c", "a\\b", ".hidden", "a/.hidden", "/tmp"]
)
def test_a_folder_is_a_playlist_or_a_part_of_one(output, to):
    put(output, "topic.mp4")
    refused(output, ["topic"], to, "bad_folder")


def test_a_folder_that_is_a_file_or_a_link(output, tmp_path):
    put(output, "topic.mp4", "ml")
    put(tmp_path / "elsewhere", "other.mp4")
    (output / "linked").symlink_to(tmp_path / "elsewhere")
    refused(output, ["topic"], "ml", "bad_folder")
    refused(output, ["topic"], "linked", "bad_folder")
    refused(output, ["other"], "new", "no_such_video")


@pytest.mark.parametrize("name", ["other", "../topic", "", "ml", "deep"])
def test_an_unknown_video_stops_the_whole_move(output, name):
    put(output, "topic.mp4")
    put(output / "ml/part/deeper", "deep.mp4")
    refused(output, ["topic", name], "new", "no_such_video")


def test_a_name_with_its_shape_is_not_a_video(output):
    put(output, *VIDEO)
    assert refused(output, ["topic.vertical.4k"], "ml", "no_such_video").next.endswith(": topic")


@pytest.mark.parametrize("error", [OSError("disk"), KeyboardInterrupt()])
def test_a_move_that_fails_halfway_is_undone(output, monkeypatch, error):
    put(output, *VIDEO)
    before, rename, calls = tree(output), Path.rename, []

    def fail(source, target):
        calls.append(source)
        if len(calls) == 3:
            raise error
        return rename(source, target)

    monkeypatch.setattr(Path, "rename", fail)
    if isinstance(error, OSError):
        assert move(["topic"], "ml/part").reason == "not_moved"
    else:
        with pytest.raises(KeyboardInterrupt):
            move(["topic"], "ml/part")
    assert tree(output) == before and not (output / "ml").exists()


def test_files_that_cannot_be_put_back_are_named(output, monkeypatch):
    put(output, *WIDE)
    rename, calls = Path.rename, []

    def fail(source, target):
        calls.append(source)
        if len(calls) > 1:
            raise OSError("disk")
        return rename(source, target)

    monkeypatch.setattr(Path, "rename", fail)
    result = move(["topic"], "ml")
    assert result.reason == "partly_moved" and len(result.problems) == 1 and "ml" in result.problems[0]["file"]


def test_the_command(output, capsys):
    put(output, "topic.mp4", "other.mp4")
    assert app.main(["move", "topic", "other", "--to", "ml", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["command"] == "move"
    assert sorted(tree(output)) == ["ml/other.mp4", "ml/topic.mp4"]
    for missing in (["move"], ["move", "topic"], ["move", "--to", "ml"]):
        assert app.main(missing) == 2


@pytest.mark.parametrize("style", STYLES)
@pytest.mark.parametrize("folder", ["ml", "ml/part"])
def test_a_moved_video_is_rendered_where_it_is(tmp_path, tools, style, folder):
    output = tmp_path / "output"
    start(tmp_path, style)
    assert render("topic", keep=True).ok
    before = tree_names(output)
    assert move(["topic"], folder).ok
    result = render("topic", keep=True)
    assert result.ok, result.message
    assert tree_names(output) == {f"{folder}/{name}" for name in before}
    assert place_of("topic", output) == output / folder
    assert all(Path(path).is_relative_to(output / folder) for path in result.files)


def tree_names(folder):
    return {path.as_posix() for path in everything(folder)}


def test_other_versions_are_looked_for_in_the_folder(tmp_path, tools):
    start(tmp_path, "manim")
    put(tmp_path / "output/ml", "topic.vertical.mp4")
    result = render("topic", keep=True)
    assert (tmp_path / "output/ml/topic.mp4").is_file()
    assert "topic.4k.mp4: explainer" in result.message and "topic.vertical.mp4: explainer" not in result.message


def test_a_new_video_goes_directly_into_output(tmp_path, tools):
    start(tmp_path, "manim")
    put(tmp_path / "output/ml", "other.mp4")
    assert render("topic").ok
    assert (tmp_path / "output/topic.mp4").is_file()


@pytest.mark.parametrize("folder", ["output/topic", "output/ml/topic"])
def test_a_voice_over_is_never_written_into_another_folder(tmp_path, tools, narrator, folder):
    work = start(tmp_path, "voiceover")
    if folder == "output/ml/topic":
        put(tmp_path / "output/ml", "topic.mp4")
    put(tmp_path / folder, "other.mp4")
    before = tree(tmp_path / "output")
    for result in (render("topic"), finish(["topic"])):
        assert (result.ok, result.reason) == (False, "name_taken") and folder in result.message
    assert tree(tmp_path / "output") == before and work.exists() and not narrator.calls


def test_a_voice_over_that_was_not_saved_completely_can_be_rendered_again(tmp_path, tools, monkeypatch):
    start(tmp_path, "voiceover")
    real = shutil.move

    def fail(source, target):
        if Path(source).name == "voiceover.wav":
            raise OSError("disk")
        return real(source, target)

    with monkeypatch.context() as patch:
        patch.setattr(shutil, "move", fail)
        assert not render("topic", keep=True).ok
    folder = tmp_path / "output/topic"
    assert any(folder.iterdir()) and not (folder / "voiceover.wav").exists()
    result = render("topic", keep=True)
    assert result.ok, result.message
    assert (folder / "voiceover.wav").is_file()


@pytest.mark.parametrize("style", STYLES)
def test_a_video_in_two_places_is_not_rendered(tmp_path, tools, narrator, style):
    work = start(tmp_path, style)
    for place in ("output", "output/ml"):
        put(tmp_path / place, "topic.4k.mp4")
    before = tree(tmp_path / "output")
    assert render("topic").reason == finish(["topic"]).reason == "two_places"
    assert tree(tmp_path / "output") == before and work.exists() and not tools.calls and not narrator.calls


def test_finish_writes_into_the_folder(tmp_path, narrator):
    start(tmp_path, "voiceover", spoken=[])
    put(tmp_path / "output/ml/topic", "voiceover.wav")
    assert finish(["topic"]).ok
    assert not (tmp_path / "output/topic").exists()
    assert LINES[0] in (tmp_path / "output/ml/topic/transcript.txt").read_text()
