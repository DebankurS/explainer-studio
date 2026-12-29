import json
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from explainer.checks import CHECK_VERSION, record_path
from explainer.delivery import delivery_problems
from explainer.words import whisper_path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "voice_kit"))

import verify  # noqa: E402

SR = 24000
LINE = "The model reads every word, and then it guesses the next one. It repeats this until the answer is done."
WORDS = LINE.split()


def tone(seconds, level=0.1):
    return level * np.sin(2 * np.pi * 220 * np.arange(round(seconds * SR)) / SR)


def spoken(folder, line=LINE, word=0.35, pauses=None, start=0.1, end=0.2, noise=0.0, extra=()):
    parts, tokens, t = [np.zeros(round(start * SR))], [], start
    for i, text in enumerate(line.split()):
        parts.append(tone(word))
        t += word
        tokens.append({"text": f" {text}", "t_dtw": round(100 * t)})
        pause = (pauses or {}).get(i, 0)
        parts.append(np.zeros(round(pause * SR)))
        t += pause
    parts += [np.zeros(round(end * SR)), *extra]
    audio = np.concatenate(parts)
    audio = audio + noise * np.random.default_rng(0).standard_normal(len(audio))
    wav = folder / "line.wav"
    sf.write(wav, audio, SR, subtype="PCM_16")
    whisper_path(wav).write_text(json.dumps({"transcription": [{"text": f" {line}", "tokens": tokens}]}))
    return wav


def test_ordinary_speech_has_no_problems(tmp_path):
    assert delivery_problems(spoken(tmp_path, pauses={4: 0.4, 11: 0.8}), LINE) == []


def test_a_long_pause_inside_a_sentence_is_a_problem(tmp_path):
    [problem] = delivery_problems(spoken(tmp_path, pauses={6: 2.0}), LINE)
    assert "2.0 s" in problem and 'after "then"' in problem


def test_a_long_pause_counts_in_a_noisy_or_quiet_clip(tmp_path):
    [problem] = delivery_problems(spoken(tmp_path, pauses={6: 2.0}, noise=0.0005), LINE)
    assert "2.0 s" in problem


@pytest.mark.parametrize("mark", [".", "?", "!", ":", ";", '."', "…"])
def test_a_break_between_sentences_may_be_longer(tmp_path, mark):
    line = f"First we look at the data{mark} Then we train the model on it."
    assert delivery_problems(spoken(tmp_path, line, pauses={5: 1.4}), line) == []
    [problem] = delivery_problems(spoken(tmp_path, line, pauses={5: 3.0}), line)
    assert "3.0 s" in problem and "between sentences" in problem


@pytest.mark.parametrize("word, speed", [(0.1, "fast"), (1.1, "slow")])
def test_speech_far_from_normal_pace_is_a_problem(tmp_path, word, speed):
    [problem] = delivery_problems(spoken(tmp_path, word=word), LINE)
    assert speed in problem and "words per second" in problem


def test_a_long_pause_does_not_also_count_as_slow(tmp_path):
    line = "Now watch what happens to the loss curve."
    [problem] = delivery_problems(spoken(tmp_path, line, pauses={3: 6.0}), line)
    assert "6.0 s" in problem


def test_the_pace_of_a_short_line_is_not_judged(tmp_path):
    line = "Now watch what happens to this one."
    assert delivery_problems(spoken(tmp_path, line, word=1.1), line) == []


def test_sound_after_the_last_word_is_a_problem(tmp_path):
    [problem] = delivery_problems(spoken(tmp_path, extra=[tone(0.8)]), LINE)
    assert "after the last word" in problem and "1.0 s" in problem


def test_a_number_at_the_end_may_go_on_after_its_word_time(tmp_path):
    line = "Apollo 11 landed on the Moon in July 1969."
    assert delivery_problems(spoken(tmp_path, line, end=0, extra=[tone(0.6), np.zeros(SR // 5)]), line) == []
    [problem] = delivery_problems(spoken(tmp_path, line, extra=[tone(1.6), np.zeros(SR // 5)]), line)
    assert "after the last word" in problem


def test_silence_after_the_last_word_is_fine(tmp_path):
    assert delivery_problems(spoken(tmp_path, end=2.0), LINE) == []


def test_a_last_word_cut_off_by_the_end_of_the_file_is_a_problem(tmp_path):
    [problem] = delivery_problems(spoken(tmp_path, end=0.0), LINE)
    assert "cut off" in problem


def test_audio_without_sound_or_words_has_no_delivery_to_judge(tmp_path):
    wav = tmp_path / "silent.wav"
    for audio in (np.zeros(SR), np.zeros(0)):
        sf.write(wav, audio, SR, subtype="PCM_16")
        whisper_path(wav).write_text(json.dumps({"transcription": []}))
        assert delivery_problems(wav, LINE) == []


def test_verify_warns_about_delivery_and_still_passes_the_line(tmp_path, capsys):
    wav = spoken(tmp_path, pauses={6: 2.0})
    pending = tmp_path / "pending.json"
    pending.write_text(json.dumps([{"key": wav.stem, "text": LINE}]))
    verify.main(pending, tmp_path)
    out = capsys.readouterr().out
    assert json.loads(out.splitlines()[-1]) == []
    assert any(text.startswith("WARN") and LINE in text for text in out.splitlines()) and "2.0 s" in out
    assert json.loads(record_path(wav).read_text()) == {"version": CHECK_VERSION}
    assert "2.0 s" in json.loads((tmp_path / "delivery.json").read_text())[wav.stem][0]
