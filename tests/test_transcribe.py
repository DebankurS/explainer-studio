import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from explainer import sounds, words
from explainer.words import (
    ensure_words,
    parse_text,
    parse_words,
    transcribe_to_cache,
    whisper_available,
    whisper_path,
    words_path,
)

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
    sounds.espeak()

    def fail(*args, **kwargs):
        raise AssertionError(f"a process was launched: {args}")

    for name in ["Popen", "run", "call", "check_call", "check_output"]:
        monkeypatch.setattr(subprocess, name, fail)
    for name in ["system", "posix_spawn", "posix_spawnp", "execv", "execvp", "execvpe"]:
        if hasattr(os, name):
            monkeypatch.setattr(os, name, fail)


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


def test_a_respelt_line_is_compared_as_written_and_as_spoken():
    item = {"text": "vee el el em is fast", "line": "vLLM is fast", "names": {"vLLM": "vee el el em"}}
    assert verify.problems(item, "vLLM is fast.") == []
    assert verify.problems(item, "V-L-L-M is fast.") == []
    assert verify.problems(item, "Is fast.") == [("vLLM", "")]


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


class FakeWhisper:
    def __init__(self):
        self.calls, self.skip, self.broken, self.exit = [], set(), set(), 0

    def __call__(self, cmd, **kwargs):
        if cmd[0] != "whisper-cli":
            raise AssertionError(cmd)
        self.calls.append(cmd)
        wavs = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-f"]
        batch = len(wavs) > 1
        lines, code = [], self.exit if batch else 0
        for wav in wavs:
            if Path(wav).stem in self.broken:
                code = 1
                continue
            if batch and Path(wav).stem in self.skip:
                continue
            data = LEAKED if sf.info(wav).duration > 2.9 else CLEAN
            Path(wav + ".json").write_text(json.dumps(data))
            lines.append(f"output_json: saving output to '{wav}.json'\n")
        return FakeProcess(cmd, lines, code)


class FakeProcess:
    def __init__(self, args, lines, returncode):
        self.args, self.stderr, self.returncode = args, iter(lines), None
        self.code = returncode

    def wait(self, timeout=None):
        self.returncode = self.code
        return self.code

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.wait()


@pytest.fixture
def fake_whisper(monkeypatch):
    sounds.espeak()
    fake = FakeWhisper()

    def run(*args, **kwargs):
        raise AssertionError(f"subprocess.run: {args}")

    monkeypatch.setattr(subprocess, "Popen", fake)
    monkeypatch.setattr(subprocess, "run", run)
    return fake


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


def test_one_whisper_call_for_all_new_lines(tmp_path, fake_whisper, capsys):
    voice = narrate(
        tmp_path,
        [
            {"key": "a", "text": "Hello world again.", "seconds": 1.6},
            {"key": "b", "text": "Hello world again.", "seconds": 2.0},
            {"key": "c", "text": "Hello world again.", "seconds": 1.8},
        ],
    )
    assert len(fake_whisper.calls) == 1
    cmd = fake_whisper.calls[0]
    assert "-of" not in cmd
    assert [cmd[i + 1] for i, x in enumerate(cmd) if x == "-f"] == [str(voice / f"{k}.wav") for k in "abc"]
    out = capsys.readouterr().out.strip().splitlines()
    assert [line for line in out if line.startswith("PROGRESS transcribe")] == [f"PROGRESS transcribe {i} 3" for i in (1, 2, 3)]
    assert json.loads(out[-1]) == []
    assert [w["text"] for w in json.loads(words_path(voice / "a.wav").read_text())] == ["Hello", "world", "again."]
    assert [p.name for p in voice.iterdir() if p.name.endswith(".wav.json")] == []


def test_one_more_call_for_the_trimmed_lines(tmp_path, fake_whisper):
    voice = narrate(
        tmp_path,
        [
            {"key": "a", "text": "Hello world again.", "seconds": 3.0},
            {"key": "b", "text": "Hello world again.", "seconds": 1.6},
            {"key": "c", "text": "Hello world again.", "seconds": 3.0},
        ],
    )
    assert len(fake_whisper.calls) == 2
    second = fake_whisper.calls[1]
    assert [second[i + 1] for i, x in enumerate(second) if x == "-f"] == [str(voice / "a.wav"), str(voice / "c.wav")]
    assert sf.info(str(voice / "a.wav")).duration == pytest.approx(2.08, abs=0.01)
    assert json.loads(whisper_path(voice / "a.wav").read_text()) == CLEAN


def test_a_missing_output_is_transcribed_again_on_its_own(tmp_path, fake_whisper):
    fake_whisper.skip = {"b"}
    voice = narrate(tmp_path, [{"key": k, "text": "Hello world again.", "seconds": 1.6} for k in "abc"])
    assert len(fake_whisper.calls) == 2
    single = fake_whisper.calls[1]
    assert [single[i + 1] for i, x in enumerate(single) if x == "-f"] == [str(voice / "b.wav")]
    assert all(json.loads(whisper_path(voice / f"{k}.wav").read_text()) == CLEAN for k in "abc")


def test_a_failed_batch_retries_only_the_lines_without_output(tmp_path, fake_whisper, capsys):
    fake_whisper.skip, fake_whisper.exit = {"b", "c"}, 11
    voice = narrate(tmp_path, [{"key": k, "text": "Hello world again.", "seconds": 1.6} for k in "abc"])
    singles = [[c[i + 1] for i, x in enumerate(c) if x == "-f"] for c in fake_whisper.calls[1:]]
    assert singles == [[str(voice / "b.wav")], [str(voice / "c.wav")]]
    assert all(json.loads(whisper_path(voice / f"{k}.wav").read_text()) == CLEAN for k in "abc")
    progress = [line for line in capsys.readouterr().out.splitlines() if line.startswith("PROGRESS transcribe")]
    assert progress[-1] == "PROGRESS transcribe 3 3"


def test_a_line_that_fails_on_its_own_stops_the_batch(tmp_path, fake_whisper):
    for k in "ab":
        tone(tmp_path / f"{k}.wav", 1.6)
    fake_whisper.broken = {"b"}
    with pytest.raises(subprocess.CalledProcessError):
        transcribe_to_cache([tmp_path / "a.wav", tmp_path / "b.wav"])
    assert len(fake_whisper.calls) == 2


def test_missing_inputs_are_reported_before_whisper_runs(tmp_path, fake_whisper):
    with pytest.raises(FileNotFoundError):
        transcribe_to_cache([tmp_path / "nope.wav"])
    assert fake_whisper.calls == []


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


def test_whisper_available_without_ffmpeg(tmp_path, monkeypatch):
    model = tmp_path / "model.bin"
    model.write_bytes(b"")
    monkeypatch.setattr(words, "WHISPER_MODEL", model)
    monkeypatch.setattr(shutil, "which", lambda name: "/bin/whisper-cli" if name == "whisper-cli" else None)
    assert whisper_available()
    model.unlink()
    assert not whisper_available()


@pytest.mark.skipif(
    not whisper_available() or shutil.which("say") is None or shutil.which("ffmpeg") is None,
    reason="needs whisper-cli, its model, macOS say and ffmpeg",
)
def test_real_whisper_on_two_clips(tmp_path):
    texts = {"a": ("Hello world, this is a test.", "24000"), "b": ("The second clip is shorter.", "16000")}
    wavs = []
    for key, (text, rate) in texts.items():
        aiff = tmp_path / f"{key}.aiff"
        subprocess.run(["say", "-o", str(aiff), text], check=True)
        wav = tmp_path / f"{key}.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(aiff), "-ar", rate, "-ac", "1", str(wav)], check=True)
        wavs.append(wav)
    transcribe_to_cache(wavs)
    for wav, (text, _) in zip(wavs, texts.values()):
        assert verify.problems({"text": text}, parse_text(json.loads(whisper_path(wav).read_text()))) == []
        ensure_words(wav, text, sf.info(str(wav)).duration)
        times = [w["end"] for w in json.loads(words_path(wav).read_text())]
        assert times == sorted(times) and times[-1] > 0.5
    assert sorted(p.name for p in tmp_path.glob("*.wav.json")) == []
