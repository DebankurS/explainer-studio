import http.client
import json
import os
import signal
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from explainer import app
from explainer import play as module
from explainer.play import HOST, Player, byte_range, chapters_of, finished, webvtt

DATA = bytes(range(256)) * 4
SRT = "1\n00:00:00,000 --> 00:00:01,500\nFirst, a line.\n\n2\n01:00:02,100 --> 01:00:03,000\nIf a < b & c --> d, stop.\n"


def put(path, content=DATA):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if isinstance(content, bytes) else content.encode())
    return path


@pytest.fixture
def output(tmp_path, monkeypatch):
    monkeypatch.setattr(module.config, "OUTPUT", tmp_path / "output")
    monkeypatch.setattr(module.config, "WORK", tmp_path / ".work")
    (tmp_path / "output").mkdir()
    return tmp_path / "output"


@pytest.fixture
def ask(output):
    with Player(output) as player:
        thread = threading.Thread(target=player.serve_forever, args=(0.01,))
        thread.start()

        def send(path, method="GET", host=None, **headers):
            connection = http.client.HTTPConnection(HOST, player.server_port, timeout=5)
            connection.putrequest(method, path, skip_host=True)
            for value in [f"{HOST}:{player.server_port}"] if host is None else host:
                connection.putheader("Host", value.replace("PORT", str(player.server_port)))
            for name, value in headers.items():
                connection.putheader(name, value)
            connection.endheaders()
            answer = connection.getresponse()
            body = answer.read()
            connection.close()
            return answer, body

        yield send
        player.shutdown()
        thread.join()


def listed(ask):
    return [entry for group in json.loads(ask("/list")[1])["groups"] for entry in group["entries"]]


def grouped(ask):
    found = json.loads(ask("/list")[1])
    return {group["name"]: [entry["name"] for entry in group["entries"]] for group in found["groups"]}, found["skipped"]


def entries_of(output):
    return [entry for group in finished(output) for entry in group.entries]


def version(ask, number=0):
    return listed(ask)[number]["versions"][0]


@pytest.mark.parametrize(
    ("header", "wanted"),
    [
        ("bytes=0-1", range(0, 2)),
        ("bytes=500-", range(500, 1000)),
        ("bytes=-500", range(500, 1000)),
        ("bytes=-5000", range(0, 1000)),
        ("bytes=990-5000", range(990, 1000)),
        ("bytes=999-999", range(999, 1000)),
    ],
)
def test_a_range(header, wanted):
    assert byte_range(header, 1000) == wanted


@pytest.mark.parametrize("header", ["bytes=1000-", "bytes=5000-6000", "bytes=-0"])
def test_a_range_outside_the_file(header):
    assert byte_range(header, 1000) is not None
    assert not byte_range(header, 1000)


@pytest.mark.parametrize("header", [None, "", "bytes=-", "bytes=5-2", "bytes=0-1,5-6", "lines=0-1", "bytes=a-b", "bytes=٣-"])
def test_a_range_that_is_ignored(header):
    assert byte_range(header, 1000) is None


def test_seeking_gets_only_the_part_it_asks_for(output, ask):
    put(output / "topic.mp4")
    media = version(ask)["media"]
    answer, body = ask(media, Range="bytes=500-")
    assert (answer.status, body) == (206, DATA[500:])
    assert answer.headers["Content-Range"] == f"bytes 500-{len(DATA) - 1}/{len(DATA)}"
    assert answer.headers["Content-Length"] == str(len(DATA) - 500)
    assert ask(media, Range="bytes=0-1")[1] == DATA[:2]
    assert ask(media, Range="bytes=-500")[1] == DATA[-500:]


def test_the_whole_file_and_a_part_outside_it(output, ask):
    put(output / "topic.mp4")
    media = version(ask)["media"]
    answer, body = ask(media)
    assert (answer.status, body, answer.headers["Accept-Ranges"], answer.headers["Content-Type"]) == (200, DATA, "bytes", "video/mp4")
    answer, body = ask(media, Range="bytes=99999-")
    assert (answer.status, body, answer.headers["Content-Range"]) == (416, b"", f"bytes */{len(DATA)}")
    answer, body = ask(media, method="HEAD")
    assert (answer.status, body, answer.headers["Content-Length"]) == (200, b"", str(len(DATA)))


def test_an_empty_file_is_answered(output, ask):
    put(output / "topic.mp4", b"")
    media = version(ask)["media"]
    assert (ask(media)[0].status, ask(media, Range="bytes=0-1")[0].status) == (200, 416)


@pytest.mark.parametrize("host", [["127.0.0.1:PORT"], ["localhost:PORT"]])
def test_this_computer_is_answered(ask, host):
    assert ask("/", host=host)[0].status == 200


@pytest.mark.parametrize(
    "host", [[], ["evil.example"], ["evil.example:PORT"], ["127.0.0.1"], ["127.0.0.1:1"], ["127.0.0.1:PORT", "evil.example"]]
)
def test_another_host_is_refused_everywhere(output, ask, host):
    put(output / "topic.mp4")
    for path in ("/", "/list", version(ask)["media"]):
        answer, body = ask(path, host=host)
        assert answer.status == 403
        assert DATA not in body and b"topic" not in body


def test_it_only_listens_on_this_computer(output):
    with Player(output) as player:
        assert player.server_address[0] == "127.0.0.1"


def test_files_outside_the_list_are_refused(output, ask, tmp_path):
    put(output / "topic.mp4")
    put(output / "notes.txt")
    put(output / "folder/part/deeper/deep.mp4")
    put(output / ".hidden.mp4")
    put(tmp_path / "secret.mp4")
    paths = [
        "notes.txt",
        "folder/part/deeper/deep.mp4",
        ".hidden.mp4",
        "../secret.mp4",
        "%2e%2e/secret.mp4",
        "..%2fsecret.mp4",
        "topic.mp4",
    ]
    assert [entry["name"] for entry in listed(ask)] == ["topic"]
    for path in [f"/{kind}{name}" for kind in ("", "media/", "subtitles/", "picture/") for name in paths] + [str(tmp_path / "secret.mp4")]:
        assert ask(path)[0].status == 404, path


def test_a_link_to_another_place_is_not_a_result(output, tmp_path):
    put(tmp_path / "secret.mp4")
    put(tmp_path / "private/voiceover.wav")
    put(output / "topic.mp4")
    (output / "linked.mp4").symlink_to(tmp_path / "secret.mp4")
    (output / "folder").symlink_to(tmp_path / "private")
    (output / "topic.srt").symlink_to(tmp_path / "secret.mp4")
    assert [entry.name for entry in entries_of(output)] == ["topic"]
    shown, files = module.listing(output)
    assert shown["groups"][0]["entries"][0]["versions"][0]["subtitles"] is None
    assert sorted(kind for kind, _ in files.values()) == ["media", "picture"]


def test_nothing_can_be_written(output, ask):
    put(output / "topic.mp4")
    media = version(ask)["media"]
    assert {ask(media, method=method)[0].status for method in ("POST", "PUT", "DELETE")} == {501}
    assert [path.name for path in output.iterdir()] == ["topic.mp4"]


def test_subtitles_are_converted_when_asked_and_not_saved(output, ask):
    put(output / "topic.mp4")
    put(output / "topic.srt", SRT)
    answer, body = ask(version(ask)["subtitles"])
    assert answer.headers["Content-Type"] == "text/vtt; charset=utf-8"
    assert body.decode() == webvtt(SRT)
    assert sorted(path.name for path in output.iterdir()) == ["topic.mp4", "topic.srt"]


def test_webvtt_changes_the_times_and_protects_the_words():
    assert webvtt(SRT).splitlines() == [
        "WEBVTT",
        "",
        "1",
        "00:00:00.000 --> 00:00:01.500",
        "First, a line.",
        "",
        "2",
        "01:00:02.100 --> 01:00:03.000",
        "If a &lt; b &amp; c --&gt; d, stop.",
    ]
    assert webvtt(SRT.replace("\n", "\r\n")) == webvtt(SRT)


def test_chapters():
    assert chapters_of("0:00 Intro\n1:05 The 2:30 rule\n\nnot a chapter\n1:00:01 End\n") == [
        {"start": 0, "time": "0:00", "title": "Intro"},
        {"start": 65, "time": "1:05", "title": "The 2:30 rule"},
        {"start": 3601, "time": "1:00:01", "title": "End"},
    ]


def test_the_shapes_and_sizes_of_a_video_are_one_entry(output):
    for name in ("topic.vertical.4k", "topic.vertical", "topic.4k", "topic", "topic.final", "tall.vertical"):
        put(output / f"{name}.mp4")
    found = {entry.name: [version.label for version in entry.versions] for entry in entries_of(output)}
    assert found == {
        "tall": ["Vertical 1080p"],
        "topic": ["Landscape 1080p", "Landscape 4K", "Vertical 1080p", "Vertical 4K"],
        "topic.final": ["Landscape 1080p"],
    }


def test_each_version_has_its_own_text_files(output, ask):
    put(output / "topic.mp4")
    put(output / "topic.vertical.mp4")
    put(output / "topic.vertical.srt", SRT)
    put(output / "topic.vertical.chapters.txt", "0:00 Tall\n")
    wide, tall = listed(ask)[0]["versions"]
    assert (wide["subtitles"], wide["chapters"]) == (None, [])
    assert ask(tall["subtitles"])[0].status == 200
    assert [chapter["title"] for chapter in tall["chapters"]] == ["Tall"]


def test_a_voice_over(output, ask):
    put(output / "talk/voiceover.wav")
    put(output / "talk/subtitles.srt", SRT)
    put(output / "talk/chapters.txt", "0:00 Hello\n")
    put(output / "talk.mp4")
    put(output / "empty/notes.txt")
    os.utime(output / "talk/voiceover.wav", (1, 1))
    video, sound = listed(ask)
    assert [(entry["id"], entry["name"], entry["voiceover"]) for entry in (video, sound)] == [
        ("talk", "talk", False),
        ("talk/", "talk", True),
    ]
    answer, body = ask(sound["versions"][0]["media"], Range="bytes=0-1")
    assert (answer.status, answer.headers["Content-Type"], body) == (206, "audio/wav", DATA[:2])
    assert ask(sound["versions"][0]["subtitles"])[1].startswith(b"WEBVTT")
    assert sound["versions"][0]["chapters"][0]["title"] == "Hello"


def test_videos_outside_a_playlist_are_newest_first_and_read_again(output, ask):
    for time, name in enumerate(("b", "c", "a"), 1):
        os.utime(put(output / f"{name}.mp4"), (time, time))
    assert [entry["name"] for entry in listed(ask)] == ["a", "c", "b"]
    os.utime(put(output / "b.vertical.mp4"), (9, 9))
    assert [entry["name"] for entry in listed(ask)] == ["b", "a", "c"]


def test_a_video_made_again_gets_a_new_address(output, ask):
    os.utime(put(output / "topic.mp4"), (1, 1))
    old = version(ask)["media"]
    put(output / "topic.mp4", b"new")
    assert ask(old)[0].status == 404
    assert ask(version(ask)["media"])[1] == b"new"


def test_names_with_unusual_characters(output, ask):
    put(output / "it's 50% #1 <b>é.mp4")
    entry = listed(ask)[0]
    assert entry["name"] == "it's 50% #1 <b>é"
    assert not set(entry["id"]) & set(" '#<>")
    assert ask(entry["versions"][0]["media"])[1] == DATA


def test_the_page_loads_nothing_from_elsewhere(ask):
    answer, body = ask("/")
    assert answer.headers["Content-Type"] == "text/html; charset=utf-8"
    assert "default-src 'self'" in answer.headers["Content-Security-Policy"]
    assert b"http://" not in body and b"https://" not in body


def test_folders_are_playlists_in_counting_order(output, ask):
    for name in ("part 10/a", "part 2/2_b", "part 2/10_c", "part 2/1_d", "loose"):
        put(output / f"{name}.mp4")
    groups, skipped = grouped(ask)
    assert list(groups.items()) == [("part 2", ["1_d", "2_b", "10_c"]), ("part 10", ["a"]), (None, ["loose"])]
    assert skipped == []


def test_without_folders_there_is_one_group_without_a_name(output, ask):
    put(output / "topic.mp4")
    put(output / "talk/voiceover.wav")
    os.utime(output / "topic.mp4", (1, 1))
    put(output / "empty/notes.txt")
    assert grouped(ask) == ({None: ["talk", "topic"]}, [])


def test_every_video_can_be_in_a_playlist(output, ask):
    put(output / "ml/topic.mp4")
    assert grouped(ask) == ({"ml": ["topic"]}, [])


def test_a_playlist_holds_versions_text_files_and_voice_overs(output, ask):
    put(output / "ml/2_topic.mp4")
    put(output / "ml/2_topic.vertical.mp4")
    put(output / "ml/2_topic.srt", SRT)
    put(output / "ml/1_talk/voiceover.wav")
    put(output / "ml/1_talk/chapters.txt", "0:00 Hello\n")
    talk, topic = listed(ask)
    assert [(entry["id"], entry["voiceover"], len(entry["versions"])) for entry in (talk, topic)] == [
        ("ml/1_talk/", True, 1),
        ("ml/2_topic", False, 2),
    ]
    assert ask(talk["versions"][0]["media"], Range="bytes=0-1")[1] == DATA[:2]
    assert talk["versions"][0]["chapters"][0]["title"] == "Hello"
    assert ask(topic["versions"][0]["subtitles"])[1].startswith(b"WEBVTT")


def test_the_parts_of_a_playlist(output, ask):
    for name in ("10_last/s_04_d", "2_the_gpu/s_03_c", "2_the_gpu/s_02_b", "s_01_a"):
        put(output / f"My Series/{name}.mp4")
    put(output / "My Series/2_the_gpu/s_05_talk/voiceover.wav")
    put(output / "My Series/3_empty/notes.txt")
    (group,) = json.loads(ask("/list")[1])["groups"]
    second, last = "My%20Series/2_the_gpu/", "My%20Series/10_last/"
    assert group["title"] == "My Series"
    assert group["parts"] == [{"id": second, "title": "The GPU"}, {"id": last, "title": "Last"}]
    assert [(entry["title"], entry["part"]) for entry in group["entries"]] == [
        ("A", None),
        ("B", second),
        ("C", second),
        ("Talk", second),
        ("D", last),
    ]
    assert ask(group["entries"][1]["versions"][0]["media"])[1] == DATA


def test_folders_inside_a_part_are_skipped_and_named(output, ask, tmp_path):
    put(tmp_path / "private/secret.mp4")
    put(output / "ml/topic.mp4")
    put(output / "ml/part/deeper/hidden.mp4")
    put(output / "ml/part/.cache/file.mp4")
    put(output / "ml/part/talk/voiceover.wav")
    (output / "ml/linked").symlink_to(tmp_path / "private")
    assert grouped(ask) == ({"ml": ["topic", "talk"]}, ["ml/linked", "ml/part/deeper"])
    assert ask("/media/ml/part/deeper/hidden.mp4")[0].status == 404
    assert ask("/media/ml/linked/secret.mp4")[0].status == 404


@pytest.mark.parametrize(
    ("name", "title"),
    [
        ("kv_cache", "KV cache"),
        ("vllm_on_72_gpus", "vLLM on 72 GPUs"),
        ("Already Written Well", "Already Written Well"),
        ("vLLM", "vLLM"),
        ("prefill_vs_decode", "Prefill vs decode"),
        ("72_gpus", "72 GPUs"),
        ("gpus", "GPUs"),
        ("vLLM basics", "vLLM basics"),
        ("_", ""),
    ],
)
def test_a_title_is_readable(name, title):
    assert module.title_of(name) == title


def test_only_the_numbers_of_a_series_are_left_out_of_titles(output):
    for name in ("ml/s_01_intro", "ml/s_02_72_gpus", "ml/gpt_4_explained", "ml/s_3", "s_01_loose", "s_02_loose"):
        put(output / f"{name}.mp4")
    playlist, loose = finished(output)
    assert [entry.title for entry in playlist.entries] == ["GPT 4 explained", "Intro", "72 GPUs", "S 3"]
    assert sorted(entry.title for entry in loose.entries) == ["S 01 loose", "S 02 loose"]


@pytest.fixture
def tool(monkeypatch):
    calls = []

    def answer(*command):
        calls.append(command[0])
        return b"12.5\n" if command[0] == "ffprobe" else b"picture" * calls.count("ffmpeg")

    monkeypatch.setattr(module, "tool_output", answer)
    return calls


def test_lengths_and_pictures_are_made_once_and_not_saved(output, ask, tool):
    put(output / "topic.mp4")
    put(output / "talk/voiceover.wav")
    os.utime(output / "topic.mp4", (1, 1))
    talk, topic = (entry["versions"][0] for entry in listed(ask))
    assert (talk["seconds"], talk["picture"], topic["seconds"]) == (12.5, None, 12.5)
    for _ in range(2):
        answer, body = ask(topic["picture"])
        assert (answer.status, answer.headers["Content-Type"], body) == (200, "image/jpeg", b"picture" * 3)
    assert (tool.count("ffprobe"), tool.count("ffmpeg")) == (2, 3)
    assert sorted(path.name for path in output.iterdir()) == ["talk", "topic.mp4"]


def test_without_ffmpeg_the_videos_are_still_listed(output, ask, monkeypatch):
    monkeypatch.setattr(module.subprocess, "run", lambda *args, **settings: (_ for _ in ()).throw(FileNotFoundError("ffmpeg")))
    put(output / "topic.mp4")
    found = version(ask)
    assert found["seconds"] is None
    assert ask(found["picture"])[0].status == 404
    assert ask(found["media"])[1] == DATA


def test_a_linked_folder_is_not_a_playlist(output, ask, tmp_path):
    put(tmp_path / "private/secret.mp4")
    put(output / "topic.mp4")
    (output / "linked").symlink_to(tmp_path / "private")
    assert grouped(ask) == ({None: ["topic"]}, [])


@pytest.fixture
def opened(monkeypatch):
    addresses = []
    monkeypatch.setattr(module, "open_browser", addresses.append)
    monkeypatch.setattr(Player, "serve_forever", lambda self: (_ for _ in ()).throw(KeyboardInterrupt))
    return addresses


@pytest.mark.parametrize(("name", "end"), [([], "/"), (["topic"], "/#topic"), (["talk"], "/#talk/")])
def test_the_command_opens_the_browser_and_ctrl_c_is_a_success(output, opened, capsys, name, end):
    put(output / "topic.mp4")
    put(output / "talk/voiceover.wav")
    assert app.main(["play", *name, "--json"]) == 0
    out, err = capsys.readouterr()
    assert json.loads(out)["ok"]
    assert opened[0].endswith(end)
    assert opened[0] in err


@pytest.mark.parametrize("missing", [False, True])
def test_no_results(output, opened, missing):
    if missing:
        output.rmdir()
    assert (module.play().reason, module.play("topic").reason, opened) == ("no_results", "no_results", [])


@pytest.mark.parametrize(
    ("name", "end"),
    [
        ("ml", "/#ml/"),
        ("ml/", "/#ml/"),
        ("inside", "/#ml/inside"),
        ("talk", "/#ml/talk/"),
        ("both", "/#both"),
        ("both/", "/#both/"),
        ("twice", "/#twice"),
        ("ml/1_part", "/#ml/1_part/"),
        ("ml/1_part/", "/#ml/1_part/"),
        ("deep", "/#ml/1_part/deep"),
    ],
)
def test_a_name_opens_a_video_or_a_playlist(output, opened, name, end):
    for path in ("ml/inside", "both", "both/other", "ml/twice", "twice", "ml/1_part/deep"):
        put(output / f"{path}.mp4")
    put(output / "ml/talk/voiceover.wav")
    assert module.play(name).ok
    assert opened[0].endswith(end)


def test_an_unknown_name(output, opened):
    put(output / "topic.mp4")
    result = module.play("other")
    assert (result.reason, result.next, opened) == ("no_such_video", "see all of them: explainer play", [])
    (module.config.WORK / "other").mkdir(parents=True)
    assert module.play("other").next == "finish it first: explainer finish other"
    assert module.play("../topic").reason == "no_such_video"


@pytest.mark.skipif(os.name == "nt", reason="needs Ctrl+C as a signal")
def test_a_real_ctrl_c(output):
    put(output / "topic.mp4")
    code = "import sys; from pathlib import Path; from explainer import app, config; config.OUTPUT = Path(sys.argv[1]); sys.exit(app.main(['play']))"
    default = "import signal; signal.signal(signal.SIGINT, signal.default_int_handler); "
    env = {**os.environ, "BROWSER": "true", "PYTHONUNBUFFERED": "1"}
    command = [sys.executable, "-c", default + code, str(output)]
    with subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd=Path(app.__file__).parents[1]
    ) as run:
        lines = [run.stderr.readline(), run.stderr.readline()]
        run.send_signal(signal.SIGINT)
        out, err = run.communicate(timeout=20)
    assert "http://127.0.0.1:" in lines[0]
    assert (run.returncode, out) == (0, "The player is stopped.\n"), err
