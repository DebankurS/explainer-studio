import json
import subprocess

import numpy as np
import pytest
import soundfile as sf

from explainer import loudness
from explainer.loudness import (
    CEILING_DBFS,
    LIMITER_HEADROOM_DB,
    TARGET_LUFS,
    TOLERANCE_LU,
    correct,
    level_dir,
    level_line,
    limit,
    loudness_of,
    measure,
    on_target,
    true_peak_db,
)

SR = 48000


def speechlike(seconds=3.0, level=0.1, seed=0):
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * SR)) / SR
    tone = np.sin(2 * np.pi * 220 * t) + 0.5 * np.sin(2 * np.pi * 880 * t) + 0.2 * rng.standard_normal(len(t))
    envelope = 0.5 + 0.5 * np.sin(2 * np.pi * 3 * t) ** 2
    return level * tone * envelope / np.max(np.abs(tone))


@pytest.mark.parametrize("level", [0.01, 0.1, 0.5])
def test_correct_lands_on_target_under_ceiling(level):
    audio = correct(speechlike(level=level), SR, TARGET_LUFS, CEILING_DBFS)
    assert abs(loudness_of(audio, SR) - TARGET_LUFS) < TOLERANCE_LU
    assert true_peak_db(audio) <= CEILING_DBFS


def test_correct_tames_a_loud_spike():
    audio = speechlike(level=0.05)
    audio[SR : SR + 200] = 0.99
    out = correct(audio, SR, TARGET_LUFS, CEILING_DBFS)
    assert true_peak_db(out) <= CEILING_DBFS
    assert abs(loudness_of(out, SR) - TARGET_LUFS) < TOLERANCE_LU


def test_limit_leaves_quiet_audio_untouched():
    audio = speechlike(level=0.1)
    assert limit(audio, SR, CEILING_DBFS) is audio


def test_limit_brings_peaks_under_ceiling():
    out = limit(speechlike(level=1.0), SR, CEILING_DBFS - LIMITER_HEADROOM_DB)
    assert true_peak_db(out) <= CEILING_DBFS


def test_limit_stereo():
    mono = speechlike(level=1.0)
    out = limit(np.stack([mono, 0.5 * mono], axis=1), SR, CEILING_DBFS - LIMITER_HEADROOM_DB)
    assert out.shape == (len(mono), 2)
    assert true_peak_db(out) <= CEILING_DBFS


def test_loudness_of_too_short_or_silent():
    assert loudness_of(np.zeros(int(0.3 * SR)), SR) is None
    assert loudness_of(np.zeros(SR), SR) is None


def test_correct_skips_unmeasurable_audio():
    audio = np.zeros(int(0.2 * SR))
    assert correct(audio, SR, TARGET_LUFS, CEILING_DBFS) is audio


def test_on_target():
    assert on_target(-16.5, -2.0, TARGET_LUFS, CEILING_DBFS)
    assert not on_target(-17.5, -2.0, TARGET_LUFS, CEILING_DBFS)
    assert not on_target(-16.0, -1.0, TARGET_LUFS, CEILING_DBFS)


def bursts(lufs, seconds=3.0, seed=0):
    audio = speechlike(seconds=seconds, level=0.1, seed=seed)
    audio = audio * (np.arange(len(audio)) % SR < 0.7 * SR)
    return audio * 10 ** ((lufs - loudness_of(audio, SR)) / 20)


def write(path, audio):
    sf.write(str(path), audio, SR, subtype="PCM_16")
    return path


@pytest.fixture
def no_ffmpeg(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("subprocess.run called")

    monkeypatch.setattr(subprocess, "run", fail)


@pytest.mark.parametrize("lufs", [-30.0, -8.0])
def test_level_line_lands_on_target_without_ffmpeg(tmp_path, no_ffmpeg, lufs):
    wav = write(tmp_path / "line.wav", np.clip(bursts(lufs), -1, 1))
    frames = sf.info(str(wav)).frames
    result = level_line(wav)
    loud, peak = measure(wav)
    assert result == pytest.approx(loud)
    assert abs(loud - TARGET_LUFS) < TOLERANCE_LU
    assert peak <= CEILING_DBFS
    assert sf.info(str(wav)).frames == frames


def test_level_line_leaves_on_target_file_unchanged(tmp_path, no_ffmpeg):
    wav = write(tmp_path / "line.wav", bursts(TARGET_LUFS - 0.3))
    assert on_target(*measure(wav), TARGET_LUFS, CEILING_DBFS)
    before = wav.read_bytes()
    assert level_line(wav) is None
    assert wav.read_bytes() == before


def test_level_line_skips_short_clip(tmp_path, no_ffmpeg):
    wav = write(tmp_path / "line.wav", speechlike(seconds=0.3, level=0.01))
    before = wav.read_bytes()
    assert level_line(wav) is None
    assert wav.read_bytes() == before


def test_correct_stops_early_once_on_target(monkeypatch):
    calls = []
    original = loudness.loudness_of

    def counted(audio, sr):
        calls.append(1)
        return original(audio, sr)

    monkeypatch.setattr(loudness, "loudness_of", counted)
    correct(speechlike(level=0.1), SR, TARGET_LUFS, CEILING_DBFS)
    assert len(calls) <= 2


def make_voice_dir(path, count):
    path.mkdir()
    index = {}
    for i in range(count):
        key = f"line{i}"
        write(path / f"{key}.wav", np.clip(bursts(-30.0 + 6 * (i % 4), seed=i), -1, 1))
        index[key] = {"text": key}
    (path / "index.json").write_text(json.dumps(index))
    return path


def test_level_dir_pool_matches_serial(tmp_path, no_ffmpeg, monkeypatch):
    pooled = make_voice_dir(tmp_path / "pooled", 5)
    serial = make_voice_dir(tmp_path / "serial", 5)
    pooled_result = level_dir(pooled)
    monkeypatch.setattr(loudness, "workers", lambda count: 1)
    serial_result = level_dir(serial)
    assert pooled_result == serial_result
    assert len(pooled_result) == 5
    for i in range(5):
        assert (pooled / f"line{i}.wav").read_bytes() == (serial / f"line{i}.wav").read_bytes()


@pytest.mark.parametrize("serial", [False, True])
def test_level_dir_measures_each_line_once(tmp_path, monkeypatch, serial):
    voice = make_voice_dir(tmp_path / "voice", 5)
    write(voice / "line0.wav", bursts(TARGET_LUFS - 0.3))
    if serial:
        monkeypatch.setattr(loudness, "workers", lambda count: 1)
    measured, original = [], loudness.measure
    monkeypatch.setattr(loudness, "measure", lambda wav: measured.append(wav) or original(wav))
    levelled = level_dir(voice)
    assert sorted(key for key, _ in levelled) == [f"line{i}" for i in range(1, 5)]
    assert sorted(measured) == sorted(voice / f"line{i}.wav" for i in range(5))


@pytest.mark.parametrize(
    ("cpus", "count", "expected"),
    [(8, 10, 6), (16, 10, 8), (32, 10, 8), (1, 10, 1), (None, 10, 1), (8, 3, 1), (8, 4, 6)],
)
def test_workers(monkeypatch, cpus, count, expected):
    monkeypatch.setattr(loudness.os, "cpu_count", lambda: cpus)
    assert loudness.workers(count) == expected
