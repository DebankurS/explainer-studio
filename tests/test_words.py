import json

import numpy as np
import pytest
import soundfile as sf

from explainer.words import align, estimate_words, load_words, norm, speech_onset, spread, words_path


def spans(words):
    return [(w["text"], w["start"], w["end"]) for w in words]


def test_norm():
    assert norm("Don’t!") == "dont"
    assert norm("GPU-based,") == "gpubased"


def test_spread_weights_by_length():
    assert spans(spread(["a", "abcd"], 0.0, 1.0)) == [("a", 0.0, 0.2), ("abcd", 0.2, 1.0)]


def test_spread_punctuation_only_token_counts_as_one():
    assert spans(spread(["—", "a"], 0.0, 1.0)) == [("—", 0.0, 0.5), ("a", 0.5, 1.0)]


def test_estimate_words_covers_duration():
    words = estimate_words("one two three", 3.0)
    assert words[0]["start"] == 0.0
    assert words[-1]["end"] == pytest.approx(3.0)


def test_align_exact_match_keeps_heard_times():
    heard = [("Hello", 0.1, 0.5), ("world.", 0.5, 1.0)]
    assert spans(align("Hello, world!", heard, 1.2)) == [("Hello,", 0.1, 0.5), ("world!", 0.5, 1.0)]


def test_align_same_length_substitution_takes_times():
    heard = [("the", 0.0, 0.2), ("cat", 0.2, 0.6), ("sat", 0.6, 1.0)]
    assert spans(align("the dog sat", heard, 1.2)) == [("the", 0.0, 0.2), ("dog", 0.2, 0.6), ("sat", 0.6, 1.0)]


def test_align_uneven_substitution_spreads_over_heard_span():
    heard = [("a", 0.0, 0.2), ("vllm", 0.2, 1.0), ("b", 1.0, 1.2)]
    out = spans(align("a vee el el em b", heard, 1.5))
    assert out[0] == ("a", 0.0, 0.2)
    assert out[1][1] == 0.2
    assert out[4][2] == pytest.approx(1.0)
    assert out[-1] == ("b", 1.0, 1.2)


def test_align_missing_words_fill_the_gap():
    heard = [("one", 0.0, 0.3), ("four", 1.0, 1.3)]
    out = spans(align("one two three four", heard, 2.0))
    assert out[0] == ("one", 0.0, 0.3)
    assert out[1][1] == 0.3
    assert out[2][2] == pytest.approx(1.0)
    assert out[3] == ("four", 1.0, 1.3)


def test_align_missing_tail_runs_to_duration():
    out = spans(align("one two", [("one", 0.0, 0.4)], 1.0))
    assert out == [("one", 0.0, 0.4), ("two", 0.4, 1.0)]


def test_align_nothing_heard_spreads_whole_line():
    assert spans(align("ab cd", [], 2.0)) == [("ab", 0.0, 1.0), ("cd", 1.0, 2.0)]


def test_align_times_never_decrease():
    heard = [("x", 0.0, 0.2), ("y", 0.2, 0.4), ("z", 0.9, 1.1)]
    out = align("x extra y more words z tail", heard, 1.5)
    starts = [w["start"] for w in out]
    assert starts == sorted(starts)
    assert all(w["end"] >= w["start"] for w in out)


def test_speech_onset(tmp_path):
    sr = 16000
    audio = np.concatenate([np.zeros(int(0.3 * sr)), 0.3 * np.ones(int(0.5 * sr))]).astype("float32")
    sf.write(tmp_path / "a.wav", audio, sr)
    assert speech_onset(tmp_path / "a.wav") == pytest.approx(0.3, abs=0.011)


def test_load_words(tmp_path):
    wav = tmp_path / "k.wav"
    assert load_words(wav) is None
    words_path(wav).write_text(json.dumps([{"text": "a", "start": 0, "end": 1}]))
    assert words_path(wav).name == "k.words.json"
    assert load_words(wav) == [{"text": "a", "start": 0, "end": 1}]
