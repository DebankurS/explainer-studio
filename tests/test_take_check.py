import csv
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "voice_kit"))

import take_check  # noqa: E402

SR = 48000


def harmonic_voice(f0, seconds=2.0, rolloff=0.0, seed=0):
    t = np.arange(int(seconds * SR)) / SR
    audio = np.zeros_like(t)
    for k in range(1, int(8000 / f0)):
        audio += np.sin(2 * np.pi * k * f0 * t) / k ** (1.0 + rolloff)
    audio += 1e-3 * np.random.default_rng(seed).standard_normal(len(t))
    return 0.3 * audio / np.max(np.abs(audio))


def frames_of(audio):
    hop = int(SR * take_check.FRAME)
    n = len(audio) // hop
    return audio[: n * hop].reshape(n, hop)


@pytest.mark.parametrize("f0", [90.0, 120.0, 180.0, 250.0])
def test_pitch_of_harmonic_tone(f0):
    pitch = take_check._estimate_pitch_hz(frames_of(harmonic_voice(f0)), SR)
    assert pitch == pytest.approx(f0, rel=0.03)


def test_pitch_of_noise_is_none():
    noise = 0.1 * np.random.default_rng(1).standard_normal(2 * SR)
    assert take_check._estimate_pitch_hz(frames_of(noise), SR) is None


def test_pitch_of_silence_is_none():
    assert take_check._estimate_pitch_hz(frames_of(np.zeros(2 * SR)), SR) is None


def test_measure_tone_short_or_silent_audio_is_ok():
    assert take_check.measure_tone(np.zeros(int(0.2 * SR)), SR) == dict(tone="ok", tone_db=None, pitch_hz=None)
    assert take_check.measure_tone(np.zeros(2 * SR), SR)["tone_db"] is None


def test_measure_tone_bright_voice_passes():
    result = take_check.measure_tone(harmonic_voice(150.0), SR)
    assert result["tone"] == "ok"
    assert result["pitch_hz"] == pytest.approx(150.0, rel=0.03)


def test_measure_tone_boomy_voice_blocks():
    result = take_check.measure_tone(harmonic_voice(150.0, rolloff=1.5), SR)
    assert result["tone"] == "block"
    assert result["tone_db"] > take_check.TONE_BLOCK_DB


def test_higher_voices_get_a_looser_limit():
    tilt = 0.35
    low = take_check.measure_tone(harmonic_voice(120.0, rolloff=tilt), SR)
    high = take_check.measure_tone(harmonic_voice(250.0, rolloff=tilt), SR)
    assert high["tone_db"] > low["tone_db"]
    assert take_check.TONE_PITCH_SLOPE > 0


def test_measure_tone_rises_with_low_mid_energy():
    bright = take_check.measure_tone(harmonic_voice(150.0), SR)["tone_db"]
    dull = take_check.measure_tone(harmonic_voice(150.0, rolloff=0.5), SR)["tone_db"]
    assert dull > bright


def test_measure_tone_takes_first_channel():
    mono = harmonic_voice(150.0)
    stereo = np.stack([mono, np.zeros_like(mono)], axis=1)
    assert take_check.measure_tone(stereo, SR) == take_check.measure_tone(mono, SR)


@pytest.mark.parametrize("rolloff", [0.0, 1.5])
def test_measure_tone_without_numpy_trapezoid(monkeypatch, rolloff):
    audio = harmonic_voice(150.0, rolloff=rolloff)
    expected = take_check.measure_tone(audio, SR)
    monkeypatch.delattr(np, "trapezoid", raising=False)
    assert take_check.measure_tone(audio, SR) == expected


def take(speech=0.3, noise=1e-4, seconds=8.0, quiet=2.0):
    audio = noise * np.random.default_rng(3).standard_normal(int(seconds * SR))
    voice = harmonic_voice(150.0, seconds - quiet)
    audio[-len(voice) :] += speech / 0.3 * voice
    return audio


def test_a_clean_take_is_measured_and_passes():
    report = take_check.analyse(take(), SR)
    assert (report["verdict"], report["block"], report["warn"]) == ("ok", [], [])
    assert report["seconds"] == 8.0 and report["room_tone"] and report["peak_db"] == pytest.approx(-10.5, abs=0.3)


@pytest.mark.parametrize(
    ("audio", "overflows", "reason"),
    [
        (np.zeros(8 * SR), 0, "the mic sent silence"),
        (take(seconds=4.0), 0, "very short"),
        (np.clip(10 * take(), -1, 1), 0, "clipping"),
        (take(), 2, "audio dropouts (2x)"),
        (take(speech=0.0, noise=0.01), 0, "no speech found"),
        (take(noise=0.03), 0, "too noisy to clean"),
    ],
)
def test_a_bad_take_is_blocked_with_the_reason(audio, overflows, reason):
    report = take_check.analyse(audio, SR, overflows)
    assert report["verdict"] == "block" and report["warn"] == []
    assert len(report["block"]) == 1 and reason in report["block"][0]


@pytest.mark.parametrize(("enforced", "verdict", "place"), [(False, "ok", "warn"), (True, "block", "block")])
def test_a_boomy_take_is_blocked_only_when_the_tone_check_is_enforced(monkeypatch, enforced, verdict, place):
    monkeypatch.setattr(take_check, "TONE_ENFORCED", enforced)
    boomy = take(speech=0.0)
    boomy[2 * SR :] += harmonic_voice(150.0, 6.0, rolloff=1.5)
    report = take_check.analyse(boomy, SR)
    assert report["verdict"] == verdict
    assert [note.startswith("boomy tone") for note in report[place]] == [True]


def write_manifest(path, rows):
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["session", "file", "status", "tone"])
        writer.writeheader()
        writer.writerows(rows)
    return path


def row(i, status="OK", tone="ok", session="01_s"):
    return {"session": session, "file": f"c{i}.wav", "status": status, "tone": tone}


def test_validate_manifest_without_failures(tmp_path, capsys):
    take_check.validate_training_manifest(write_manifest(tmp_path / "m.csv", [row(i) for i in range(4)]))
    assert capsys.readouterr().err == ""


@pytest.fixture
def enforced(monkeypatch):
    monkeypatch.setattr(take_check, "TONE_ENFORCED", True)


def test_validate_manifest_reports_only_when_not_enforced(tmp_path, capsys):
    rows = [row(0, "OK", "block", "02_s"), row(1, "OK", "block", "03_s"), row(2), row(3)]
    take_check.validate_training_manifest(write_manifest(tmp_path / "m.csv", rows))
    err = capsys.readouterr().err
    assert "2 of 4" in err and "still trained on" in err


def test_validate_manifest_warns_below_share(tmp_path, capsys, enforced):
    rows = [row(0, "TONE", "block", "02_s")] + [row(i) for i in range(1, 4)]
    take_check.validate_training_manifest(write_manifest(tmp_path / "m.csv", rows))
    err = capsys.readouterr().err
    assert "1 of 4" in err and "02_s" in err


def test_validate_manifest_refuses_at_share(tmp_path, enforced):
    rows = [row(0, "TONE", "block", "02_s"), row(1, "TONE", "block", "03_s"), row(2), row(3)]
    with pytest.raises(SystemExit, match="2 of 4.*02_s, 03_s"):
        take_check.validate_training_manifest(write_manifest(tmp_path / "m.csv", rows))


def test_validate_manifest_refuses_without_usable_clips(tmp_path, enforced):
    rows = [row(0, "TONE", "block"), row(1, "CHECK"), row(2, "CHECK")]
    with pytest.raises(SystemExit, match="training refused"):
        take_check.validate_training_manifest(write_manifest(tmp_path / "m.csv", rows))


def test_validate_manifest_ignores_rows_without_file(tmp_path, capsys, enforced):
    rows = [row(0, "TONE", "block")] + [row(i) for i in range(1, 3)] + [{"session": "01_s", "file": "", "status": "MISSING", "tone": ""}]
    take_check.validate_training_manifest(write_manifest(tmp_path / "m.csv", rows))
    assert "1 of 3" in capsys.readouterr().err
