import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "voice_kit"))

import record  # noqa: E402

DENOISER = '#!/bin/sh\nmkdir -p "$3" && cp "$4" "$3/"\n'


@pytest.fixture
def take(tmp_path, monkeypatch):
    published = tmp_path / "published"
    published.write_text(DENOISER)
    name = record.downloads.pinned_name("deep-filter")
    pin = record.downloads.FILES[name]._replace(url=published.as_uri(), sha256=record.downloads.sha256(published))
    monkeypatch.setitem(record.downloads.FILES, name, pin)
    monkeypatch.setattr(record, "ROOT", tmp_path)
    monkeypatch.setattr(record, "DEEP_FILTER", tmp_path / "tools/deep-filter")
    played = []
    monkeypatch.setattr(record, "play", lambda sd, audio, sr: played.append(len(audio)))
    sf.write(tmp_path / "part1.wav", np.zeros(record.RATE), record.RATE, subtype="PCM_24")
    return tmp_path / "part1.wav", published, played


def test_the_cleaned_preview_downloads_the_denoiser_when_it_is_missing(take):
    path, _, played = take
    record.play_cleaned(None, path)
    assert played == [record.RATE]


def test_a_denoiser_that_cant_be_downloaded_only_skips_the_preview(take, capsys):
    path, published, played = take
    published.unlink()
    record.play_cleaned(None, path)
    assert played == [] and "couldn't download" in capsys.readouterr().out
