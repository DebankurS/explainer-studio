import os
import subprocess
import sys
from importlib import import_module
from pathlib import Path

import pytest

from explainer import config, voice

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "voice_kit"))
record = import_module("record")

LINES = {
    "PLAIN=kokoro:af_heart": "kokoro:af_heart",
    'PLAIN="kokoro:af_heart"': "kokoro:af_heart",
    "PLAIN='two words'": "two words",
    "PLAIN=kokoro:af_heart   # the starter voice": "kokoro:af_heart",
    'PLAIN="a # b" # a comment': "a # b",
    "PLAIN='a \"b\"'# a comment": 'a "b"',
    "PLAIN=  kokoro:af_heart\t# a # b  ": "kokoro:af_heart",
    "# settings\nPLAIN='kokoro:af_heart' # note": "kokoro:af_heart",
    "PLAIN=a#b": "a#b",
    "PLAIN= # only a comment": "",
    "PLAIN=": "",
    "  PLAIN = spaced  ": "spaced",
    "PLAIN=windows\r": "windows",
    "\ufeffPLAIN=notepad": "notepad",
    "PLAIN=a=b": "a=b",
    "PLAIN=$HOME `id` $(id) it's": "$HOME `id` $(id) it's",
    "PLAIN=Mikrofon für Bücher": "Mikrofon für Bücher",
    "PLAIN=first\nPLAIN=last": "last",
    "# PLAIN=off\nnot a setting\n1BAD=x\nPLAIN=on": "on",
}


@pytest.fixture
def repo(tmp_path, monkeypatch):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/config.sh").write_text((ROOT / "scripts/config.sh").read_text())
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config.env")
    monkeypatch.setattr(record, "CONFIG", tmp_path / "config.env")
    monkeypatch.delenv("PLAIN", raising=False)
    return tmp_path


def in_python(repo):
    return config.load_config().get("PLAIN", "")


def in_bash(repo):
    command = ["bash", "-euc", f'source "{repo}/scripts/config.sh"; printf %s "${{PLAIN:-}}"']
    return subprocess.run(command, check=True, capture_output=True, encoding="utf-8", cwd=repo).stdout


def in_the_recorder(repo):
    return record.config_value("PLAIN")


@pytest.mark.parametrize("read", [in_python, in_bash, in_the_recorder])
@pytest.mark.parametrize("text", LINES)
def test_every_reader_understands_a_line_the_same_way(repo, read, text):
    (repo / "config.env").write_bytes(text.encode())
    assert read(repo) == LINES[text]


@pytest.mark.parametrize("read", [in_python, in_bash, in_the_recorder])
@pytest.mark.parametrize(("value", "expected"), [("from outside", "from outside"), ("", "from the file")])
def test_the_environment_wins_unless_it_is_empty(repo, monkeypatch, read, value, expected):
    (repo / "config.env").write_text("PLAIN=from the file\n")
    monkeypatch.setenv("PLAIN", value)
    assert read(repo) == expected


@pytest.mark.parametrize("read", [in_python, in_bash, in_the_recorder])
def test_a_missing_file_means_no_settings(repo, read):
    assert read(repo) == ""


def test_voices_come_from_the_environment_without_a_file(repo, monkeypatch):
    monkeypatch.setenv("EXPLAINER_VOICE", "kokoro:bm_george")
    assert config.load_config()["EXPLAINER_VOICE"] == "kokoro:bm_george"
    assert voice.load_config is config.load_config


def test_a_package_in_the_current_folder_cant_change_the_settings(repo, tmp_path_factory):
    (repo / "config.env").write_text("PLAIN=from the file\n")
    planted = tmp_path_factory.mktemp("elsewhere") / "explainer"
    planted.mkdir()
    (planted / "__init__.py").touch()
    (planted / "config.py").write_text("print('PLAIN=planted')")
    command = ["bash", "-euc", f'source "{repo}/scripts/config.sh"; printf %s "$PLAIN"']
    done = subprocess.run(command, check=True, capture_output=True, encoding="utf-8", cwd=planted.parent)
    assert done.stdout == "from the file"


def test_a_script_stops_when_the_settings_cannot_be_read(repo):
    (repo / "config.env").write_bytes(b"PLAIN=\xff\xfe\n")
    command = ["bash", "-c", f'source "{repo}/scripts/config.sh"; echo went on']
    result = subprocess.run(command, capture_output=True, text=True, env=os.environ, cwd=repo)
    assert result.returncode == 1
    assert "went on" not in result.stdout


def test_a_file_in_the_old_windows_encoding_is_read_and_saved_as_utf8(repo, monkeypatch):
    monkeypatch.setattr("locale.getencoding", lambda: "cp1252")
    (repo / "config.env").write_bytes("PLAIN=Büro\nREC_DEVICE=Gerät\n".encode("cp1252"))
    assert in_python(repo) == in_the_recorder(repo) == "Büro"
    record.save_mic("Mikrofon für Bücher")
    assert (repo / "config.env").read_text(encoding="utf-8") == "PLAIN=Büro\nREC_DEVICE=Mikrofon für Bücher\n"
