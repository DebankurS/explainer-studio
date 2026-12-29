import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from explainer import checks, loudness, render_check
from explainer.checks import CHECK_VERSION, accept, is_checked, record_check, record_path
from explainer.words import whisper_path, words_path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "voice_kit"))

import verify  # noqa: E402

SR = 24000


def write_wav(path, value=0.1):
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(path, np.full(SR, value, dtype="float32"), SR, subtype="PCM_16")
    return path


def checked_wav(path, value=0.1):
    write_wav(path, value)
    record_check(path)
    return path


def test_a_wav_counts_only_with_its_record(tmp_path):
    wav = write_wav(tmp_path / "a.wav")
    assert not is_checked(wav)
    record_check(wav)
    assert is_checked(wav)
    assert json.loads((tmp_path / "a.check.json").read_text()) == {"version": CHECK_VERSION}
    wav.unlink()
    assert not is_checked(wav)


@pytest.mark.parametrize("text", ["", "{", "[]", "1", "{}", '{"version": null}', json.dumps({"version": CHECK_VERSION - 1})])
def test_a_damaged_or_older_record_does_not_count(tmp_path, text):
    wav = write_wav(tmp_path / "a.wav")
    record_path(wav).write_text(text)
    assert not is_checked(wav)


def test_a_record_may_hold_more_than_the_version(tmp_path):
    wav = write_wav(tmp_path / "a.wav")
    record_path(wav).write_text(json.dumps({"version": CHECK_VERSION, "made_by": {"engine": "kokoro"}}))
    assert is_checked(wav)


def transcript(text):
    return json.dumps({"transcription": [{"text": f" {text}", "tokens": []}]})


def test_verify_records_only_the_lines_that_pass(tmp_path, capsys):
    items = [{"key": key, "text": "The cat sat on the mat."} for key in ("good", "bad", "gone")]
    for key, heard in [("good", "The cat sat on the mat."), ("bad", "Something else entirely.")]:
        whisper_path(write_wav(tmp_path / f"{key}.wav")).write_text(transcript(heard))
    record_check(tmp_path / "bad.wav")
    pending = tmp_path / "pending.json"
    pending.write_text(json.dumps(items))
    verify.main(pending, tmp_path)
    out = capsys.readouterr().out
    assert json.loads(out.splitlines()[-1]) == ["bad", "gone"]
    assert "heard: Something else entirely." in out
    assert is_checked(tmp_path / "good.wav")
    assert [p.name for p in tmp_path.glob("*.check.json")] == ["good.check.json"]


def test_accept_moves_only_the_lines_that_passed(tmp_path):
    staged, voice_dir = tmp_path / "staged", tmp_path / "voice"
    whisper_path(checked_wav(staged / "good.wav")).write_text("{}")
    write_wav(staged / "bad.wav")
    assert accept([{"key": "good"}, {"key": "bad"}], staged, voice_dir, {"bad"}) == ["good"]
    assert sorted(p.name for p in voice_dir.iterdir()) == ["good.check.json", "good.wav", "good.whisper.json"]
    assert is_checked(voice_dir / "good.wav")


def test_accept_replaces_old_audio_only_when_the_new_line_passed(tmp_path):
    staged, voice_dir = tmp_path / "staged", tmp_path / "voice"
    new = checked_wav(staged / "good.wav", 0.2).read_bytes()
    write_wav(staged / "bad.wav")
    for key in ("good", "bad"):
        words_path(checked_wav(voice_dir / f"{key}.wav")).write_text("[]")
    old = (voice_dir / "bad.wav").read_bytes()
    accept([{"key": "good"}, {"key": "bad"}], staged, voice_dir, {"bad"})
    assert sorted(p.name for p in voice_dir.iterdir()) == ["bad.wav", "bad.words.json", "good.check.json", "good.wav"]
    assert (voice_dir / "good.wav").read_bytes() == new
    assert (voice_dir / "bad.wav").read_bytes() == old and not is_checked(voice_dir / "bad.wav")


@pytest.mark.parametrize("moves", [0, 1, 2])
def test_a_stop_while_a_line_moves_leaves_it_unchecked(tmp_path, monkeypatch, moves):
    staged, voice_dir = tmp_path / "staged", tmp_path / "voice"
    whisper_path(checked_wav(staged / "a.wav", 0.2)).write_text("{}")
    checked_wav(voice_dir / "a.wav")
    move, done = checks.shutil.move, []

    def stopping(src, dst):
        if len(done) == moves:
            raise KeyboardInterrupt
        done.append(Path(src).name)
        return move(src, dst)

    monkeypatch.setattr(checks.shutil, "move", stopping)
    with pytest.raises(KeyboardInterrupt):
        accept([{"key": "a"}], staged, voice_dir, set())
    assert not is_checked(voice_dir / "a.wav")
    assert done[:1] == ["a.wav"][:moves]


@pytest.mark.parametrize("record", [None, {"version": CHECK_VERSION - 1}])
def test_accept_stops_when_the_check_that_ran_was_older(tmp_path, record):
    staged, voice_dir = tmp_path / "staged", tmp_path / "voice"
    write_wav(staged / "a.wav")
    if record:
        record_path(staged / "a.wav").write_text(json.dumps(record))
    with pytest.raises(SystemExit, match="make deploy-gpu"):
        accept([{"key": "a"}], staged, voice_dir, set())
    assert not (voice_dir / "a.wav").exists()


def test_a_stop_while_levelling_leaves_the_checked_line_whole(tmp_path, monkeypatch):
    t = np.arange(SR) / SR
    wav = tmp_path / "a.wav"
    sf.write(wav, 0.01 * np.sin(2 * np.pi * 220 * t), SR, subtype="PCM_16")
    (tmp_path / "index.json").write_text(json.dumps({"a": "Hello."}))
    before, write = wav.read_bytes(), sf.write

    def stopping(path, audio, *args, **kwargs):
        write(path, audio[:100], *args, **kwargs)
        raise KeyboardInterrupt

    monkeypatch.setattr(loudness.sf, "write", stopping)
    with pytest.raises(KeyboardInterrupt):
        loudness.level_dir(tmp_path)
    assert wav.read_bytes() == before
    monkeypatch.setattr(loudness.sf, "write", write)
    assert [key for key, _ in loudness.level_dir(tmp_path)] == ["a"]
    assert [p.name for p in tmp_path.glob("*.wav")] == ["a.wav"]


@pytest.fixture
def remotion(tmp_path):
    work = tmp_path / "demo"
    (work / "public").mkdir(parents=True)
    lines = [{"index": i, "text": f"Line {key}.", "file": f"{key}.wav"} for i, key in enumerate("abc", 1)]
    (work / "public" / "timeline.json").write_text(json.dumps(lines))
    for key in "abc":
        checked_wav(work / "voice" / f"{key}.wav")
    return work


def test_a_remotion_render_goes_ahead_when_every_line_is_checked(remotion):
    command = [sys.executable, "-m", "explainer.render_check", str(remotion)]
    run = subprocess.run(command, capture_output=True, text=True)
    assert (run.returncode, run.stdout, run.stderr) == (0, "", "")


def test_a_remotion_render_names_the_lines_without_checked_audio(remotion, capsys):
    record_path(remotion / "voice" / "b.wav").unlink()
    assert render_check.main([str(remotion)]) == 1
    err = capsys.readouterr().err
    assert "line 2: Line b." in err and "Line a." not in err and "Line c." not in err
    assert "make voiceover video=demo" in err


def test_a_remotion_render_needs_a_timeline(remotion, capsys):
    (remotion / "public" / "timeline.json").unlink()
    assert render_check.main([str(remotion)]) == 1
    assert "make voiceover video=demo" in capsys.readouterr().err
