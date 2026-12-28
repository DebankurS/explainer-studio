import os
import shutil
import subprocess
from pathlib import Path

import pytest

from explainer import voice

ROOT = Path(__file__).resolve().parents[1]
NAME = "EXPLAINER_TEST_VOICE"


@pytest.mark.parametrize(
    "written, value",
    [
        ("kokoro:af_heart", "kokoro:af_heart"),
        ("kokoro:af_heart # my voice", "kokoro:af_heart"),
        ("  kokoro:af_heart\t# a # b  ", "kokoro:af_heart"),
        ('"kokoro:af_heart"', "kokoro:af_heart"),
        ('"a # b" # note', "a # b"),
        ("'kokoro:af_heart' # note", "kokoro:af_heart"),
        ("a#b", "a#b"),
        ("# only a comment", ""),
        ("", ""),
    ],
)
def test_python_and_the_scripts_read_config_env_alike(tmp_path, monkeypatch, written, value):
    (tmp_path / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "config.sh", tmp_path / "scripts")
    config = tmp_path / "config.env"
    config.write_text(f"# settings\n{NAME}={written}\n")
    monkeypatch.setattr(voice, "CONFIG_FILE", config)
    monkeypatch.delenv(NAME, raising=False)
    assert voice.load_config()[NAME] == value
    script = f'source "$1"; printf "%s" "${NAME}"'
    shell = subprocess.run(["bash", "-c", script, "_", tmp_path / "scripts" / "config.sh"], capture_output=True, text=True, env=os.environ)
    assert shell.stdout == value
