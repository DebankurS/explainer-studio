import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "voice_kit"))

import voice_scale  # noqa: E402


def score(*takes):
    return voice_scale.on_scale(takes, others=0.0, real=100.0)


def speech(frames=60, bands=8):
    rng = np.random.default_rng(1)
    return 10 ** rng.uniform(-3, 0, (bands, frames))


@pytest.mark.parametrize(
    ("value", "others", "real", "expected"),
    [(0.9, 0.5, 0.9, 100), (0.5, 0.5, 0.9, 0), (0.7, 0.5, 0.9, 50), (0.94, 0.5, 0.9, 110), (0.46, 0.5, 0.9, -10), (3.0, 12.0, 0.0, 75)],
)
def test_the_scale_runs_from_other_speakers_to_the_owner(value, others, real, expected):
    assert voice_scale.points(value, others, real) == pytest.approx(expected)


@pytest.mark.parametrize(("others", "real"), [(0.9, 0.9), (0.9, 0.8)])
def test_similarity_without_a_gap_between_the_ends_has_no_scale(others, real):
    with pytest.raises(ValueError, match="other speakers"):
        voice_scale.check_ends(others, real)


def test_a_score_has_a_mean_and_its_lowest_and_highest_take():
    found = voice_scale.on_scale([0.6, 0.7, 0.8], others=0.5, real=0.9)
    assert found["raw"] == pytest.approx(0.7)
    assert [found[key] for key in ("points", "low", "high")] == pytest.approx([50, 25, 75])


def test_low_stays_below_high_when_less_is_better():
    found = voice_scale.on_scale([4.0, 6.0], others=10.0, real=0.0)
    assert [found[key] for key in ("points", "low", "high")] == pytest.approx([50, 40, 60])


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        ((80, 82, 84), (83, 84, 85), True),
        ((80, 81, 82), (84, 85, 86), False),
        ((70, 80, 90), (85,), True),
        ((84, 85, 86), (80,), False),
        ((80,), (80.1,), False),
        ((80,), (80,), True),
    ],
)
def test_voices_tie_when_their_difference_is_within_the_larger_spread(first, second, expected):
    assert voice_scale.tied(score(*first), score(*second)) is expected
    assert voice_scale.tied(score(*second), score(*first)) is expected


def test_every_tied_pair_is_listed_even_when_the_ends_of_a_chain_differ():
    scores = {"a": score(88, 90, 92), "b": score(85, 87, 89), "c": score(82, 84, 86), "d": score(20)}
    assert voice_scale.ties(scores) == [["a", "b"], ["b", "c"]]


def test_the_shortlist_holds_the_best_of_each_measure_and_its_ties():
    similarity = {"a": score(89, 90, 91), "b": score(88, 89, 90), "c": score(50, 51, 52), "d": score(0)}
    mel = {"a": score(30, 31, 32), "b": score(30, 31, 32), "c": score(60, 61, 62), "d": score(1)}
    assert voice_scale.shortlist([similarity, mel]) == ["a", "b", "c"]
    assert voice_scale.shortlist([similarity, similarity]) == ["a", "b"]


def test_louder_audio_has_the_same_decibels():
    mel = speech()
    assert voice_scale.decibels(mel * 50) == pytest.approx(voice_scale.decibels(mel))


def test_silence_does_not_change_the_level_of_the_speech():
    mel = speech()
    padded = np.concatenate([mel, np.zeros((8, 40))], axis=1)
    assert voice_scale.decibels(padded)[:, :60] == pytest.approx(voice_scale.decibels(mel))


def test_a_recording_is_at_distance_zero_from_itself():
    mel = voice_scale.decibels(speech())
    assert voice_scale.mel_distance(mel, mel) == pytest.approx(0, abs=1e-4)


def test_a_slower_reading_of_the_same_sounds_is_aligned():
    mel = voice_scale.decibels(speech())
    slower = np.repeat(mel, 2, axis=1)
    assert voice_scale.mel_distance(mel, slower) == pytest.approx(0, abs=1e-4)
    assert np.sqrt(np.mean((slower[:, :60] - mel) ** 2)) > 5


def test_the_distance_is_the_average_difference_in_decibels():
    mel = voice_scale.decibels(speech())
    assert voice_scale.mel_distance(mel, mel + 6) == pytest.approx(6, abs=1.5)
    flat = np.zeros((8, 30))
    assert voice_scale.mel_distance(flat, flat + 6) == pytest.approx(6)


def test_other_sounds_are_further_away_than_the_same_ones():
    mel = voice_scale.decibels(speech())
    near = mel + np.random.default_rng(2).normal(0, 1, mel.shape)
    assert voice_scale.mel_distance(mel, near) < voice_scale.mel_distance(mel, mel[::-1])
