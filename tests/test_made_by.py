import json
import os
import shutil
import sys
import tomllib
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from explainer.checks import CHECK_VERSION, accept, made_by, record_check, record_path
from explainer.voice import line_key, tts

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "voice_kit"))

import changed  # noqa: E402
import made_by as parts  # noqa: E402

MINE = "mine:ftv2-100:s02+s05:tuned"
BASE = "mine:s05"
CLONE = "chatterbox:s02"
KOKORO = "kokoro:af_heart"
ask_worker = changed.ask_worker
VOICES = [MINE, BASE, CLONE, KOKORO]


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


class Machines:
    def __init__(self, folder, monkeypatch):
        self.here, self.worker, self.voice = folder / "repo/voice_kit", folder / "worker", folder / "voice"
        self.patch, self.asked, self.answer = monkeypatch, 0, None
        for root in (self.here, self.worker):
            for name in ("narrate.py", "f5_model.py", "refs.py"):
                write(root / name, name.encode())
            for clip in ("s02", "s05"):
                write(root / f"clips/{clip}.wav", clip.encode())
            self.texts(root, s02="Two.", s05="Five.")
        write(self.here / "engines/chatterbox_gen.py", b"clone")
        write(self.here / "engines/kokoro_gen.py", b"kokoro")
        write(self.here / "models/kokoro/kokoro-v1.0.onnx", b"model")
        write(self.here / "models/kokoro/voices-v1.0.bin", b"voices")
        write(self.here.parent / "gpu/uv.lock", b"lock")
        write(self.here.parent / "gpu/engines/chatterbox/uv.lock", b"clone lock")
        write(self.worker / "engines/chatterbox/chatterbox_gen.py", b"clone")
        write(self.worker / "engines/chatterbox/uv.lock", b"clone lock")
        write(self.worker / "uv.lock", b"lock")
        write(self.worker / "ckpts/mine_v2/trained_100.pt", b"trained")
        write(self.worker / "train_data/mine_v2_pinyin/vocab.txt", b"vocab")
        self.voice.mkdir()
        monkeypatch.setattr(parts, "ROOT", self.here)
        monkeypatch.setattr(parts, "IMAGE", folder / "no-image")
        monkeypatch.setattr(changed, "ask_worker", self.ask)

    def texts(self, root, **texts):
        rows = "".join(f"{clip},{clip}.wav,{text}\n" for clip, text in texts.items())
        write(root / "clips/manifest.csv", f"id,file,text\n{rows}".encode())

    def ask(self, pending, compute):
        self.asked += 1
        if self.answer:
            return None, self.answer
        with self.patch.context() as patch:
            patch.setattr(parts, "ROOT", self.worker)
            return parts.every_voice(json.loads(Path(pending).read_text())), changed.MISSING

    def compare(self, voice):
        pending = self.voice / "pending.json"
        pending.unlink(missing_ok=True)
        tts(f"Read by {voice}.", voice, self.voice, queue_all=True)
        changed.main(pending, self.voice, "" if voice == KOKORO else "ssh")
        return json.loads(pending.read_text()) if pending.exists() else []

    def narrate(self):
        again = []
        for voice in VOICES:
            for item in self.compare(voice):
                again.append(voice)
                wav = self.voice / f"{item['key']}.wav"
                sf.write(wav, np.zeros(2400), 24000, subtype="PCM_16")
                made = json.loads((self.voice / "made_by.json").read_text())
                record_check(wav, made[parts.voice_id(item)])
        return again


@pytest.fixture
def machines(tmp_path, monkeypatch):
    machines = Machines(tmp_path, monkeypatch)
    assert machines.narrate() == VOICES
    assert machines.narrate() == []
    return machines


def on_both(path, here=None):
    def change(m):
        write(m.here / (here or path), b"changed")
        write(m.worker / path, b"changed")

    return change


def new_text(m):
    for root in (m.here, m.worker):
        m.texts(root, s02="Another text.", s05="Five.")


def new_revision(name):
    return lambda m: m.patch.setitem(parts.HUB, name, parts.HUB[name]._replace(revision="another"))


def new_package(name):
    return lambda m: m.patch.setattr(parts, "version", lambda package: "99" if package == name else parts_version(package))


parts_version = parts.version


@pytest.mark.parametrize(
    "change, voices, reason",
    [
        (lambda m: write(m.worker / "ckpts/mine_v2/trained_100.pt", b"retrained"), [MINE], "the trained voice changed"),
        (lambda m: write(m.worker / "train_data/mine_v2_pinyin/vocab.txt", b"new"), [MINE], "the trained voice changed"),
        (on_both("clips/s02.wav"), [MINE, CLONE], "the reference clip s02 changed"),
        (new_text, [MINE, CLONE], "the text of the reference clip s02 changed"),
        (on_both("narrate.py"), [MINE, BASE], "the script of the voice engine changed"),
        (on_both("f5_model.py"), [MINE, BASE], "the script of the voice engine changed"),
        (on_both("refs.py"), [MINE, BASE, CLONE], "the script of the voice engine changed"),
        (on_both("engines/chatterbox/chatterbox_gen.py", "engines/chatterbox_gen.py"), [CLONE], "the script of the voice engine changed"),
        (on_both("uv.lock", "../gpu/uv.lock"), [MINE, BASE], "the list of packages of the voice engine changed"),
        (
            on_both("engines/chatterbox/uv.lock", "../gpu/engines/chatterbox/uv.lock"),
            [CLONE],
            "the list of packages of the voice engine changed",
        ),
        (new_revision("chatterbox"), [CLONE], "the voice model changed"),
        (new_revision("f5-base"), [BASE], "the voice model changed"),
        (new_revision("vocos"), [MINE, BASE], "the voice model changed"),
        (lambda m: write(m.here / "engines/kokoro_gen.py", b"new"), [KOKORO], "the script of the voice engine changed"),
        (lambda m: write(m.here / "models/kokoro/kokoro-v1.0.onnx", b"new model"), [KOKORO], "the voice model changed"),
        (lambda m: write(m.here / "models/kokoro/voices-v1.0.bin", b"new voices"), [KOKORO], "the file with Kokoro's voices changed"),
        (new_package("kokoro-onnx"), [KOKORO], "the version of kokoro-onnx changed"),
        (new_package("onnxruntime"), [KOKORO], "the version of onnxruntime changed"),
    ],
)
def test_a_change_makes_only_the_lines_it_affects_again(machines, capsys, change, voices, reason):
    capsys.readouterr()
    change(machines)
    assert machines.narrate() == voices
    assert capsys.readouterr().out.splitlines() == [f"1 line again: {reason}"] * len(voices)
    assert machines.narrate() == []


def test_kokoro_has_the_same_packages_here_and_on_the_worker():
    here, worker = (
        {package["name"]: package["version"] for package in tomllib.loads((REPO / lock).read_text(encoding="utf-8"))["package"]}
        for lock in ("uv.lock", "gpu/uv.lock")
    )
    assert [here[name] for name in parts.KOKORO_PACKAGES] == [worker[name] for name in parts.KOKORO_PACKAGES]


def test_a_clip_written_again_with_the_same_contents_changes_nothing(machines):
    for root in (machines.here, machines.worker):
        write(root / "clips/s02.wav", b"s02")
        os.utime(root / "clips/s02.wav", (1, 1))
    assert machines.narrate() == []


def test_a_large_file_is_read_again_only_when_its_size_or_date_changes(machines, monkeypatch):
    read = []
    monkeypatch.setattr(parts, "sha256", lambda path: read.append(path.name) or "hash")
    checkpoint = machines.worker / "ckpts/mine_v2/trained_100.pt"
    monkeypatch.setattr(parts, "ROOT", machines.worker)
    parts.large_file_hash(checkpoint)
    assert read == []
    os.utime(checkpoint, (1, 1))
    parts.large_file_hash(checkpoint)
    parts.large_file_hash(checkpoint)
    assert read == ["trained_100.pt"]


def test_a_worker_that_is_off_reuses_the_lines_and_says_what_it_could_not_check(machines, capsys):
    capsys.readouterr()
    machines.answer = changed.OFF
    assert machines.narrate() == []
    assert capsys.readouterr().out.splitlines() == [
        "Couldn't check whether the trained voice changed, because the GPU worker is off."
        " If you retrained it, turn the machine on and narrate again."
    ]


@pytest.mark.parametrize(
    "change, name",
    [
        ("clips/s02.wav", "the reference clip s02"),
        ("narrate.py", "the script of the voice engine"),
        ("../gpu/uv.lock", "the list of packages of the voice engine"),
    ],
)
def test_a_worker_that_is_off_stops_when_something_here_changed(machines, capsys, change, name):
    machines.answer = changed.OFF
    write(machines.here / change, b"changed")
    records = {path: path.read_bytes() for path in machines.voice.glob("*.check.json")}
    with pytest.raises(SystemExit, match="the GPU worker is off. Turn the machine on"):
        machines.compare(MINE)
    assert f"1 line again: {name} changed" in capsys.readouterr().out
    assert {path: path.read_bytes() for path in machines.voice.glob("*.check.json")} == records


def test_a_worker_that_is_off_stops_when_a_line_has_no_note(machines):
    machines.answer = changed.OFF
    wav = machines.voice / f"{line_key(f'Read by {MINE}.', MINE)}.wav"
    record_check(wav)
    with pytest.raises(SystemExit, match="New audio is needed"):
        machines.compare(MINE)
    assert wav.exists()


def test_without_clips_here_the_clips_are_named_too(machines, capsys):
    shutil.rmtree(machines.here / "clips")
    machines.answer = changed.OFF
    capsys.readouterr()
    assert machines.compare(CLONE) == []
    out = capsys.readouterr().out
    assert "the reference clip s02 and the text of the reference clip s02 changed" in out and "If you changed them" in out


def test_a_change_here_that_the_worker_does_not_have_stops(machines):
    write(machines.here / "clips/s02.wav", b"changed")
    with pytest.raises(SystemExit, match="the reference clip s02. Run explainer setup --gpu"):
        machines.compare(CLONE)


def test_a_checkpoint_copy_here_is_not_compared_with_the_worker(machines):
    write(machines.here / "ckpts/mine_v2/trained_100.pt", b"another copy")
    assert machines.narrate() == []


def test_a_removed_checkpoint_does_not_throw_the_lines_away(machines, capsys):
    (machines.worker / "ckpts/mine_v2/trained_100.pt").unlink()
    capsys.readouterr()
    assert machines.compare(MINE) == []
    assert "Couldn't check whether the trained voice changed, because a file is missing" in capsys.readouterr().out


def test_a_worker_that_fails_reuses_finished_lines_and_stops_for_new_audio(machines, monkeypatch, capsys, tmp_path):
    script = tmp_path / "compute.sh"
    script.write_text("echo 'docker is not running' >&2; exit 1")
    monkeypatch.setattr(changed, "COMPUTE_SH", script)
    assert ask_worker("pending.json", "ssh") == (None, changed.NO_ANSWER)
    machines.answer = changed.NO_ANSWER
    assert machines.compare(MINE) == []
    assert "because the GPU worker couldn't answer" in capsys.readouterr().out
    write(machines.here / "clips/s02.wav", b"changed")
    with pytest.raises(SystemExit, match="Fix the problem shown above"):
        machines.compare(MINE)


@pytest.mark.parametrize("compute", ["", "kaggle"])
def test_no_worker_reuses_finished_lines(compute):
    assert changed.ask_worker("pending.json", compute) == (None, changed.NO_WORKER)


def test_the_record_says_what_made_the_line(tmp_path):
    staged, voice = tmp_path / "staged", tmp_path / "voice"
    write(staged / "a.wav", b"sound")
    record_check(staged / "a.wav")
    accept([{"key": "a", "made_by": {"script": "x"}}], staged, voice, set())
    assert json.loads(record_path(voice / "a.wav").read_text()) == {"version": CHECK_VERSION, "made_by": {"script": "x"}}


@pytest.mark.parametrize("record", ["", "[]", '{"version": 2}', '{"version": 2, "made_by": "s02"}'])
def test_a_record_that_does_not_say_what_made_the_line(tmp_path, record):
    record_path(tmp_path / "a.wav").write_text(record)
    assert made_by(tmp_path / "a.wav") == {}
