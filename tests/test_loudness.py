import numpy as np
import pytest

from explainer.loudness import (
    CEILING_DBFS,
    LIMITER_HEADROOM_DB,
    TARGET_LUFS,
    TOLERANCE_LU,
    correct,
    limit,
    loudness_of,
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
