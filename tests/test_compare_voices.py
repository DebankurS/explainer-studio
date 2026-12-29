import csv
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

KIT = Path(__file__).resolve().parents[1] / "voice_kit"
sys.path.insert(0, str(KIT))

import heldout  # noqa: E402
import training  # noqa: E402

from explainer.checks import record_check  # noqa: E402

SR = 24000
CLIPS = [("s01", "OK", "Fresh bread."), ("s02", "OK", "Measure twice."), ("s03", "OK", "NASA called."), ("s04", "CHECK", "Never mind.")]
F5 = "mine:ftv2-300:s01:tuned"
CLONE = "chatterbox:s01"
KOKORO = "kokoro:af_heart"
OWNER, STRANGER = 200, 2000


def tone(pitch, seconds=0.2):
    return 0.3 * np.sin(2 * np.pi * pitch * np.arange(int(SR * seconds)) / SR)


def loudest_pitch(wav):
    return float(np.argmax(np.abs(np.fft.rfft(wav))) * SR / len(wav))


class Encoder:
    def embed_utterance(self, wav):
        closeness = (STRANGER - loudest_pitch(wav)) / (STRANGER - OWNER)
        angle = (1 - closeness) * np.pi / 3
        return np.array([np.cos(angle), np.sin(angle)])


def melspectrogram(y, sr, **_):
    bands = np.linspace(0, 4000, 40)
    return np.tile(10 ** (-np.abs(bands - loudest_pitch(y)) / 1000), (5, 1)).T


@pytest.fixture
def comparison(tmp_path, monkeypatch):
    clips, kokoro = tmp_path / "clips", tmp_path / "kokoro"
    clips.mkdir()
    kokoro.mkdir()
    with open(clips / "manifest.csv", "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "status", "duration", "file", "text"])
        for id, status, text in CLIPS:
            sf.write(clips / f"{id}.wav", tone(OWNER), SR, subtype="PCM_24")
            writer.writerow([id, status, "1.0", f"{id}.wav", text])
    (tmp_path / "heldout.txt").write_text("Measure twice.\nNASA called.\nNever mind.\n")
    (tmp_path / "uv.lock").write_text("locked")
    monkeypatch.setattr(heldout, "LIST", tmp_path / "heldout.txt")
    monkeypatch.setattr(training, "ROOT", tmp_path)
    librosa = SimpleNamespace(
        resample=lambda wav, orig_sr, target_sr: wav,
        effects=SimpleNamespace(trim=lambda wav, top_db: (wav, None)),
        feature=SimpleNamespace(melspectrogram=melspectrogram),
    )
    monkeypatch.setitem(sys.modules, "librosa", librosa)
    monkeypatch.setitem(sys.modules, "f5_model", SimpleNamespace(load=None))
    monkeypatch.setitem(sys.modules, "resemblyzer", SimpleNamespace(VoiceEncoder=Encoder, preprocess_wav=lambda wav, sr: wav))
    for name in ("eval_ckpts", "narrate", "compare_voices"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    import compare_voices
    import eval_ckpts

    monkeypatch.setattr(eval_ckpts, "CLIPS", clips)
    monkeypatch.setattr(eval_ckpts, "pitch_spread", lambda wav, sr: 5.0)
    monkeypatch.setattr(compare_voices, "CLIPS", clips)
    monkeypatch.setattr(compare_voices, "CKPTS", tmp_path / "ckpts")
    monkeypatch.setattr(compare_voices, "EVAL", tmp_path / "eval")
    monkeypatch.setattr(compare_voices, "KOKORO", kokoro)
    with open(kokoro / "voices-v1.0.bin", "wb") as f:
        np.savez(f, **{name: np.zeros(1) for name in ("af_heart", *compare_voices.OTHER_SPEAKERS)})
    (tmp_path / "ckpts/mine_v2").mkdir(parents=True)
    training.write_record("mine_v2", 300, clips, tmp_path / "ckpts/mine_v2")
    (tmp_path / "ckpts/mine_v2/trained_300.pt").touch()
    asked = []
    pitches = {"f5": 500, "chatterbox": 1100, "kokoro": STRANGER}

    def run(script, *paths, log, settings=None):
        items = json.loads(paths[0].read_text())
        if script == "check_pending.sh":
            paths[2].mkdir()
            for item in items:
                sf.write(paths[2] / f"{item['key']}.wav", *sf.read(paths[1] / f"{item['key']}.wav"), subtype="PCM_16")
                if not item["key"].endswith("take3"):
                    record_check(paths[2] / f"{item['key']}.wav")
            return
        asked.extend(items)
        paths[1].mkdir()
        for item in items:
            shift = 0 if item["engine"] == "kokoro" else 100 * (item["seed"] - 43)
            pitch = pitches[item["engine"]] + shift
            sf.write(paths[1] / f"{item['key']}.wav", tone(pitch), SR, subtype="PCM_16")
        usage = {"seconds": {item["key"]: 0.1 for item in items}, "peak_gpu_mib": 0 if items[0]["engine"] == "kokoro" else 2048}
        (paths[1] / "usage.json").write_text(json.dumps(usage))

    monkeypatch.setattr(compare_voices, "run", run)

    def compare(*voices):
        compare_voices.main("compare-1", list(voices))
        return json.loads((tmp_path / "eval/compare-1/results.json").read_text())

    yield SimpleNamespace(module=compare_voices, compare=compare, asked=asked, root=tmp_path, clips=clips, pitches=pitches)
    for name in ("eval_ckpts", "narrate", "compare_voices"):
        sys.modules.pop(name, None)


def test_the_ends_of_the_scale_are_the_owner_and_other_speakers(comparison):
    report = comparison.compare(F5, CLONE, KOKORO)
    for measure in ("similarity", "mel_db"):
        assert report["your_recordings"][measure]["points"] == pytest.approx(100)
        assert report["other_speakers"][measure]["points"] == pytest.approx(0, abs=1e-6)
        assert report["voices"][KOKORO][measure]["points"] == pytest.approx(0, abs=5)
        assert 5 < report["voices"][CLONE][measure]["points"] < report["voices"][F5][measure]["points"] < 100
    assert list(report["voices"]) == [F5, CLONE, KOKORO]
    assert report["your_recordings"]["mel_db"]["raw"] == pytest.approx(0, abs=1e-3)


def test_every_voice_reads_the_same_held_out_lines(comparison):
    report = comparison.compare(F5, CLONE, KOKORO)
    assert [line["clip"] for line in report["lines"]] == ["s02", "s03"]
    seeds = {}
    for item in comparison.asked[2 * len(comparison.module.OTHER_SPEAKERS) :]:
        seeds.setdefault((item["engine"], item.get("line", item["text"])), []).append(item["seed"])
    texts = ("Measure twice.", "NASA called.")
    assert seeds == {(e, t): [42, 43, 44] for e in ("f5", "chatterbox") for t in texts} | {("kokoro", t): [42] for t in texts}


def test_no_line_used_for_scoring_is_in_the_centroid(comparison, monkeypatch):
    used = []
    real_reference = comparison.module.real_reference

    def spy(encoder, clips):
        used.extend(row["id"] for row in heldout.split(clips)[0])
        return real_reference(encoder, clips)

    monkeypatch.setattr(comparison.module, "real_reference", spy)
    report = comparison.compare(CLONE)
    assert used == ["s01"]
    assert not set(used) & {line["clip"] for line in report["lines"]}


def test_a_held_out_reference_is_refused_before_anything_is_generated(comparison):
    with pytest.raises(SystemExit, match="s02 is held out"):
        comparison.compare(KOKORO, "chatterbox:s01+s02")
    assert comparison.asked == []


def test_names_go_with_the_line_to_the_word_check(comparison):
    comparison.compare(KOKORO)
    names = {item["text"]: item.get("names", {}) for item in comparison.asked}
    assert "NASA" in names["NASA called."] and names["Measure twice."] == {}


def test_speed_memory_and_word_checks_are_reported(comparison):
    voices = comparison.compare(F5, KOKORO)["voices"]
    assert (voices[F5]["lines_right"], voices[F5]["lines_read"]) == (4, 6)
    assert (voices[KOKORO]["lines_right"], voices[KOKORO]["lines_read"]) == (2, 2)
    assert voices[F5]["speed"] == pytest.approx(2)
    assert (voices[F5]["peak_gpu_mib"], voices[KOKORO]["peak_gpu_mib"]) == (2048, 0)


def test_training_on_a_scored_line_is_marked(comparison):
    assert comparison.compare(F5)["voices"][F5]["trained_on"] == []
    for path in (comparison.root / "ckpts/mine_v2").glob("run-*.json"):
        record = json.loads(path.read_text())
        record["dataset"]["clips"].append({"text": "Measure twice!"})
        path.write_text(json.dumps(record))
    comparison.module.shutil.rmtree(comparison.root / "eval")
    assert comparison.compare(F5, CLONE)["voices"][F5]["trained_on"] == ["s02"]


def test_equal_voices_are_reported_as_a_tie(comparison):
    comparison.pitches["chatterbox"] = comparison.pitches["f5"]
    report = comparison.compare(F5, CLONE, KOKORO)
    assert [sorted(pair) for pair in report["ties"]["similarity"]] == [sorted([F5, CLONE])]
    assert sorted(report["shortlist"]) == sorted([F5, CLONE])


@pytest.mark.parametrize(
    ("voice", "problem"),
    [
        ("kokoro:af_nobody", "no voice called af_nobody"),
        ("chatterbox:s99", "no verified clip called s99"),
        ("chatterbox:s04", "no verified clip called s04"),
        ("mine:ftv2-900:s01:tuned", "explainer voice eval v2 --checkpoints 900"),
    ],
)
def test_a_voice_that_cannot_speak_stops_before_anything_is_generated(comparison, voice, problem):
    with pytest.raises(SystemExit, match=problem):
        comparison.compare(CLONE, voice)
    assert comparison.asked == []


def test_without_kokoro_there_are_no_other_speakers(comparison):
    (comparison.root / "kokoro/voices-v1.0.bin").unlink()
    with pytest.raises(SystemExit, match="setup --gpu"):
        comparison.compare(CLONE)


def test_recordings_no_closer_than_strangers_have_no_scale(comparison):
    for path in comparison.clips.glob("s0[23].wav"):
        sf.write(path, tone(STRANGER), SR, subtype="PCM_24")
    with pytest.raises(SystemExit, match="no scale"):
        comparison.compare(CLONE)


def test_a_failed_engine_shows_its_last_output(comparison, monkeypatch, tmp_path, capsys):
    monkeypatch.undo()
    script = tmp_path / "fails.sh"
    script.write_text("#!/usr/bin/env bash\necho out of memory\nexit 3\n")
    script.chmod(0o755)
    with pytest.raises(SystemExit, match="fails.sh failed"):
        comparison.module.run(script, log=tmp_path / "log.txt")
    assert "out of memory" in capsys.readouterr().err
