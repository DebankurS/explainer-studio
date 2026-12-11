import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from explainer.words import ensure_words, parse_text, parse_words, whisper_available, whisper_path, words_path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "voice_kit"))

import transcribe  # noqa: E402
import trim_leak  # noqa: E402
import verify  # noqa: E402

FIXTURE = json.loads((Path(__file__).parent / "data" / "whisper.json").read_text())
SR = 16000


def test_parse_words_groups_tokens_into_words_with_end_times():
    assert parse_words(FIXTURE) == [
        ("Hello,", 0.5),
        ("world,", 1.26),
        ("don't", 1.5),
        ("stop.", 1.86),
        ("Paged", 2.3),
        ("attention", 2.9),
    ]


def test_parse_text_joins_segment_texts():
    assert parse_text(FIXTURE) == "Hello, world, don't stop. Paged attention."


def test_parse_nothing_heard():
    assert parse_words({"transcription": []}) == []
    assert parse_text({"transcription": []}) == ""


def tone(path, seconds):
    sf.write(path, 0.3 * np.ones(int(seconds * SR), dtype="float32"), SR)


def segment(*tokens):
    return {"text": "".join(t for t, _ in tokens), "tokens": [{"text": t, "t_dtw": int(end * 100)} for t, end in tokens]}


@pytest.fixture
def no_whisper(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError(f"subprocess ran: {args}")

    monkeypatch.setattr(subprocess, "run", fail)


def test_ensure_words_reads_the_cache(tmp_path, no_whisper):
    wav = tmp_path / "k.wav"
    tone(wav, 3.0)
    whisper_path(wav).write_text(json.dumps(FIXTURE))
    out = ensure_words(wav, "Hello, world, don't stop. Paged attention.", 3.0)
    assert [w["text"] for w in out] == ["Hello,", "world,", "don't", "stop.", "Paged", "attention."]
    assert out[1]["end"] == 1.26
    assert json.loads(words_path(wav).read_text()) == out


def test_verify_reads_the_cache(tmp_path, no_whisper, capsys):
    for key in ["good", "bad"]:
        tone(tmp_path / f"{key}.wav", 3.0)
        whisper_path(tmp_path / f"{key}.wav").write_text(json.dumps(FIXTURE))
    pending = tmp_path / "pending.json"
    items = [{"key": "good", "text": "Hello world, don't stop. Paged attention."}, {"key": "bad", "text": "Something else entirely."}]
    pending.write_text(json.dumps(items))
    verify.main(pending, tmp_path)
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1]) == ["bad"]


def test_verdict_score():
    assert verify.score({"Hello, world!"}, "hello world") == 1.0
    assert verify.score({"vee el el em is fast", "vLLM is fast"}, "vLLM is fast.") == 1.0
    assert verify.score({"the cat sat"}, "a dog ran") < verify.THRESHOLD


def heard(*pairs):
    out, start = [], 0.0
    for w, end in pairs:
        out.append({"w": w, "t0": start, "t1": end})
        start = end
    return out


def test_leak_start_finds_the_line_after_a_leak():
    words = heard(("but", 0.3), ("stick", 0.6), ("with", 0.8), ("me", 1.0), ("hello", 1.5), ("world", 2.0), ("again", 2.5))
    assert trim_leak.leak_start(words, {"Hello world again."}) == pytest.approx(0.92)


def test_leak_start_none_when_line_starts_cleanly():
    assert trim_leak.leak_start(heard(("hello", 0.5), ("world", 1.0), ("again", 1.5)), {"Hello world again."}) is None


LEAKED = {
    "transcription": [
        segment((" But", 0.3), (" stick", 0.6), (" with", 0.8), (" me", 1.0), (" hello", 1.5), (" world", 2.0), (" again", 2.5))
    ]
}
CLEAN = {"transcription": [segment((" hello", 0.5), (" world", 1.0), (" again", 1.5))]}


@pytest.fixture
def fake_whisper(monkeypatch):
    calls = []

    def run(cmd, **kwargs):
        if cmd[0] == "ffmpeg":
            shutil.copyfile(cmd[cmd.index("-i") + 1], cmd[-1])
        elif cmd[0] == "whisper-cli":
            calls.append(cmd)
            wavs = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-f"]
            outs = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-of"]
            for wav, of in zip(wavs, outs):
                data = LEAKED if sf.info(wav).duration > 2.9 else CLEAN
                Path(of + ".json").write_text(json.dumps(data))
        else:
            raise AssertionError(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    return calls


def narrate(tmp_path, items):
    raw, voice = tmp_path / "raw", tmp_path / "voice"
    raw.mkdir()
    voice.mkdir()
    for item in items:
        tone(raw / f"{item['key']}.wav", item.pop("seconds"))
    pending = tmp_path / "pending.json"
    pending.write_text(json.dumps(items))
    transcribe.main(pending, raw, voice)
    trim_leak.main(pending, voice)
    verify.main(pending, voice)
    for item in items:
        wav = voice / f"{item['key']}.wav"
        ensure_words(wav, item["text"], sf.info(str(wav)).duration)
    return voice


def test_one_whisper_call_per_new_line(tmp_path, fake_whisper, capsys):
    voice = narrate(
        tmp_path, [{"key": "a", "text": "Hello world again.", "seconds": 1.6}, {"key": "b", "text": "Hello world again.", "seconds": 2.0}]
    )
    assert len(fake_whisper) == 2
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1]) == []
    assert [w["text"] for w in json.loads(words_path(voice / "a.wav").read_text())] == ["Hello", "world", "again."]


def test_two_whisper_calls_for_a_trimmed_line(tmp_path, fake_whisper):
    voice = narrate(tmp_path, [{"key": "a", "text": "Hello world again.", "seconds": 3.0}])
    assert len(fake_whisper) == 2
    assert sf.info(str(voice / "a.wav")).duration == pytest.approx(2.08, abs=0.01)
    assert json.loads(whisper_path(voice / "a.wav").read_text()) == CLEAN


def test_transcribe_replaces_stale_cache_and_word_timings(tmp_path, fake_whisper):
    raw, voice = tmp_path / "raw", tmp_path / "voice"
    raw.mkdir()
    voice.mkdir()
    tone(raw / "a.wav", 1.6)
    whisper_path(voice / "a.wav").write_text(json.dumps(FIXTURE))
    words_path(voice / "a.wav").write_text("[]")
    (tmp_path / "pending.json").write_text(json.dumps([{"key": "a", "text": "Hello world again."}]))
    transcribe.main(tmp_path / "pending.json", raw, voice)
    assert json.loads(whisper_path(voice / "a.wav").read_text()) == CLEAN
    assert not words_path(voice / "a.wav").exists()
    assert (voice / "a.wav").read_bytes() == (raw / "a.wav").read_bytes()


@pytest.mark.skipif(not whisper_available() or shutil.which("say") is None, reason="needs whisper-cli, its model and macOS say")
def test_real_whisper_on_speech(tmp_path):
    aiff = tmp_path / "a.aiff"
    subprocess.run(["say", "-o", str(aiff), "Hello world, this is a test."], check=True)
    wav = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(aiff), str(wav)], check=True)
    ensure_words(wav, "Hello world, this is a test.", sf.info(str(wav)).duration)
    data = json.loads(whisper_path(wav).read_text())
    assert verify.score({"Hello world, this is a test."}, parse_text(data)) >= verify.THRESHOLD
    times = [w["end"] for w in json.loads(words_path(wav).read_text())]
    assert times == sorted(times) and times[-1] > 0.5
