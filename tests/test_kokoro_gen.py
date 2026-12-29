import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "voice_kit" / "engines"))

import kokoro_gen  # noqa: E402


class FakeKokoro:
    calls = []

    def create(self, text, voice, speed, lang):
        FakeKokoro.calls.append((text, voice, speed, lang))
        return np.full(2400, 0.1, dtype=np.float32), 24000


def make_fake():
    return FakeKokoro()


def items(n):
    return [{"key": f"k{i}", "text": f"line {i}", "voice": "af_heart"} for i in range(n)]


def progress(out):
    return [line for line in out.splitlines() if line.startswith("PROGRESS ")]


def test_generate_writes_every_key_and_reports_progress(tmp_path, capsys):
    FakeKokoro.calls = []
    kokoro_gen.generate(items(3), tmp_path, 1, make_fake)
    assert sorted(p.name for p in tmp_path.glob("*.wav")) == ["k0.wav", "k1.wav", "k2.wav"]
    assert progress(capsys.readouterr().out) == [f"PROGRESS generate {i} 3" for i in (1, 2, 3)]
    assert len(FakeKokoro.calls) == 3


def test_generate_records_how_long_each_line_took(tmp_path):
    kokoro_gen.generate(items(2), tmp_path, 1, make_fake)
    usage = json.loads((tmp_path / "usage.json").read_text())
    assert sorted(usage["seconds"]) == ["k0", "k1"] and all(spent >= 0 for spent in usage["seconds"].values())


def test_generate_skips_existing_wavs_but_counts_them(tmp_path, capsys):
    FakeKokoro.calls = []
    (tmp_path / "k1.wav").write_bytes(b"old")
    kokoro_gen.generate(items(3), tmp_path, 1, make_fake)
    assert (tmp_path / "k1.wav").read_bytes() == b"old"
    assert [c[0] for c in FakeKokoro.calls] == ["line 0", "line 2"]
    assert len(progress(capsys.readouterr().out)) == 3


def test_generate_passes_language_and_speed(tmp_path):
    FakeKokoro.calls = []
    kokoro_gen.generate([{"key": "a", "text": "hi", "voice": "bf_emma", "speed": "1.2"}], tmp_path, 1, make_fake)
    assert FakeKokoro.calls == [("hi", "bf_emma", 1.2, "en-gb")]


@pytest.mark.parametrize(
    "speed, tries",
    [(1.0, [1.0, 1.03, 0.97, 1.06, 0.94]), (1.2, [1.2, 1.236, 1.164]), (2.0, [2.0, 1.94, 1.88]), (0.5, [0.5, 0.515, 0.53])],
)
def test_each_try_uses_another_speed_the_voice_can_do(speed, tries):
    assert [kokoro_gen.retry_speed(speed, attempt) for attempt in range(len(tries))] == pytest.approx(tries)


def test_a_new_try_changes_only_the_speed(tmp_path, monkeypatch):
    FakeKokoro.calls = []
    (tmp_path / "kokoro-v1.0.onnx").touch()
    monkeypatch.setattr(kokoro_gen, "MODELS", tmp_path)
    monkeypatch.setattr(kokoro_gen, "make_kokoro", make_fake)
    pending = tmp_path / "pending.json"
    pending.write_text(json.dumps([{"key": "a", "text": "hi", "voice": "af_heart", "speed": 1.0}]))
    for attempt in ("0", "1", "2"):
        kokoro_gen.main(str(pending), str(tmp_path / attempt), attempt)
        assert (tmp_path / attempt / "a.wav").exists()
    assert FakeKokoro.calls == [("hi", "af_heart", speed, "en-us") for speed in (1.0, 1.03, 0.97)]


def test_generate_creates_out_dir(tmp_path):
    out = tmp_path / "raw"
    kokoro_gen.generate(items(1), out, 1, make_fake)
    assert (out / "k0.wav").exists()


@pytest.mark.parametrize("cpus,expected", [(1, 1), (2, 1), (4, 1), (8, 3), (16, 4), (64, 4), (None, 1)])
def test_auto_workers(cpus, expected):
    assert kokoro_gen.auto_workers(cpus) == expected


@pytest.mark.parametrize("cpus", [4, 8, 16, 64])
def test_threads_stay_within_budget(cpus):
    assert kokoro_gen.THREADS == 2
    assert kokoro_gen.auto_workers(cpus) * kokoro_gen.THREADS <= max(2, 0.8 * cpus)


@pytest.mark.parametrize(
    "value,expected",
    [(None, 3), ("", 3), ("abc", 3), ("0", 3), ("-2", 3), ("1", 1), ("2", 2), (" 6 ", 6)],
)
def test_jobs_from_env(value, expected):
    env = {} if value is None else {"KOKORO_JOBS": value}
    assert kokoro_gen.jobs(env, 8) == expected


MODEL = kokoro_gen.MODELS / "kokoro-v1.0.onnx"


@pytest.mark.skipif(not MODEL.exists(), reason="Kokoro model missing")
def test_real_model_same_bytes_for_one_and_three_workers(tmp_path):
    lines = [
        {"key": "a", "text": "A cache keeps the answer to a question you have already asked.", "voice": "af_heart"},
        {"key": "b", "text": "Memory is limited, and every entry pushes something else out.", "voice": "af_heart"},
        {"key": "c", "text": "Change one word, and only that line is spoken again.", "voice": "bf_emma"},
    ]
    kokoro_gen.generate(lines, tmp_path / "one", 1, kokoro_gen.make_kokoro)
    kokoro_gen.generate(lines, tmp_path / "three", 3, kokoro_gen.make_kokoro)
    for item in lines:
        name = f"{item['key']}.wav"
        assert (tmp_path / "one" / name).read_bytes() == (tmp_path / "three" / name).read_bytes()
