import csv
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "voice_kit"))

import heldout  # noqa: E402
import training  # noqa: E402

SR = 24000
CLIPS = [("s01", "OK", "Fresh bread.", 0.1), ("s02", "OK", "Measure twice.", 0.9), ("s03", "OK", "Call me back.", 0.1)]
CLIPS += [("s04", "OK", "One in five.", 0.9), ("f01", "FREE", "Free talk.", 0.1)]


class Encoder:
    def embed_utterance(self, wav):
        level = float(np.max(np.abs(wav)))
        return np.array([1.0 - level, level])


@pytest.fixture
def evaluation(tmp_path, monkeypatch):
    clips = tmp_path / "clips"
    clips.mkdir()
    with open(clips / "manifest.csv", "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "session", "status", "duration", "tone", "tone_db", "file", "text"])
        for id, status, text, level in CLIPS:
            sf.write(clips / f"{id}.wav", np.full(SR, level), SR, subtype="PCM_24")
            writer.writerow([id, "01_first", status, "1.0", "ok", "0.0", f"{id}.wav", text])
    (tmp_path / "heldout.txt").write_text("Measure twice.\nOne in five.\nNever recorded.\n")
    (tmp_path / "uv.lock").write_text("locked")
    monkeypatch.setattr(heldout, "LIST", tmp_path / "heldout.txt")
    monkeypatch.setattr(training, "ROOT", tmp_path)
    asked = []

    def load(ckpt=None, vocab=None):
        voice = Path(ckpt).stem if ckpt else "zero-shot"

        def infer(ref_file, ref_text, gen_text, seed, **_):
            asked.append((voice, gen_text, seed))
            level = 0.3 if voice == "zero-shot" else 0.2
            return np.full(SR, level + (seed - 43) * 0.01), SR, None

        return SimpleNamespace(infer=infer)

    monkeypatch.setitem(sys.modules, "librosa", SimpleNamespace())
    monkeypatch.setitem(sys.modules, "f5_model", SimpleNamespace(load=load))
    monkeypatch.setitem(
        sys.modules, "resemblyzer", SimpleNamespace(VoiceEncoder=Encoder, preprocess_wav=lambda wav, sr: np.asarray(wav, dtype=float))
    )
    monkeypatch.delitem(sys.modules, "eval_ckpts", raising=False)
    import eval_ckpts

    monkeypatch.setattr(eval_ckpts, "pitch_spread", lambda wav, sr: 5.0)
    monkeypatch.setattr(eval_ckpts, "CLIPS", clips)
    monkeypatch.setattr(eval_ckpts, "CKPTS", tmp_path / "ckpts")
    monkeypatch.setattr(eval_ckpts, "OUT", tmp_path / "out")
    monkeypatch.setattr(eval_ckpts, "REF_IDS", ["s01"])
    monkeypatch.setattr(eval_ckpts, "build_ref", lambda spec, out_dir=None: ("ref.wav", "ref text"))
    exported = [tmp_path / "ckpts" / f"trained_{update}.pt" for update in (300, 600)]
    (tmp_path / "ckpts").mkdir()
    for path in exported:
        path.touch()

    def train():
        for path in exported:
            path.unlink()
        training.write_record("mine_v2", 300, clips, tmp_path / "ckpts")
        for path in exported:
            path.touch()

    def run(*names):
        monkeypatch.setattr(sys, "argv", ["eval_ckpts.py", *names])
        eval_ckpts.main()
        return json.loads((tmp_path / "out/results.json").read_text())

    yield SimpleNamespace(module=eval_ckpts, run=run, train=train, asked=asked, root=tmp_path, clips=clips)
    sys.modules.pop("eval_ckpts", None)


def test_the_similarity_reference_leaves_out_held_out_clips(evaluation):
    centroid, _, _ = evaluation.module.real_reference(Encoder(), evaluation.clips)
    assert centroid == pytest.approx(np.array([0.9, 0.1]) / np.linalg.norm([0.9, 0.1]), abs=1e-3)


def test_every_voice_reads_every_held_out_line_with_every_seed(evaluation):
    evaluation.run("trained_300")
    seeds = evaluation.module.SEEDS
    assert len(seeds) >= 3
    lines = ["Measure twice.", "One in five."]
    assert evaluation.asked == [(v, t, s) for v in ("zero-shot", "trained_300") for t in lines for s in seeds]


def test_each_checkpoint_is_compared_with_zero_shot(evaluation):
    results = evaluation.run("trained_300")
    voices = results["checkpoints"]
    against = voices["trained_300"]["against_zero_shot"]
    assert against["similarity"] == pytest.approx(voices["trained_300"]["similarity"] - voices["zero-shot"]["similarity"])
    assert against["similarity"] > 0
    assert against["higher"] == against["samples"] == 2 * len(evaluation.module.SEEDS)
    assert list(against["by_seed"]) == [str(s) for s in evaluation.module.SEEDS]
    assert "against_zero_shot" not in voices["zero-shot"]
    assert results["seeds"] == list(evaluation.module.SEEDS)
    assert [line["clip"] for line in results["lines"]] == ["s02", "s04"]
    assert results["real_similarity"] < voices["zero-shot"]["similarity"]


def test_results_name_the_runs_behind_the_checkpoints(evaluation, capsys):
    evaluation.train()
    results = evaluation.run("trained_300")
    assert results["trained_on_heldout"] == []
    assert results["runs"][0]["dataset"].keys() == {"sha256", "minutes"}
    assert "warning" not in capsys.readouterr().out


def test_checkpoints_that_may_have_seen_the_lines_are_flagged(evaluation, capsys):
    assert evaluation.run("trained_300")["trained_on_heldout"] is None
    assert "no complete run record" in capsys.readouterr().out
    held = (evaluation.root / "heldout.txt").read_text()
    (evaluation.root / "heldout.txt").write_text("Never recorded.\n")
    evaluation.train()
    (evaluation.root / "heldout.txt").write_text(held)
    assert evaluation.run("trained_300")["trained_on_heldout"] == ["s02", "s04"]
    assert "trained on 2 of these lines" in capsys.readouterr().out


def test_a_held_out_reference_is_refused(evaluation, monkeypatch):
    monkeypatch.setattr(evaluation.module, "REF_IDS", ["s01", "s02"])
    with pytest.raises(SystemExit, match="s02"):
        evaluation.run("trained_300")


def test_no_recorded_held_out_line_stops(evaluation):
    (evaluation.root / "heldout.txt").write_text("Never recorded.\n")
    with pytest.raises(SystemExit, match="heldout.txt"):
        evaluation.run("trained_300")


def test_a_missing_checkpoint_stops_before_generating(evaluation):
    with pytest.raises(SystemExit, match="trained_900"):
        evaluation.run("trained_300", "trained_900")
    assert evaluation.asked == []
