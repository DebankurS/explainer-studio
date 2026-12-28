import csv
import hashlib
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "voice_kit"))

import heldout  # noqa: E402
import kaggle_job  # noqa: E402
import training  # noqa: E402

ROWS = [("s01", "OK", "Fresh bread."), ("s02", "OK", "Measure twice."), ("f01", "FREE", "Free talk."), ("s03", "CHECK", "Other.")]


def sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def kit(tmp_path, monkeypatch):
    clips = tmp_path / "clips"
    clips.mkdir()
    with open(clips / "manifest.csv", "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "session", "status", "duration", "tone", "file", "text"])
        for id, status, text in ROWS:
            (clips / f"{id}.wav").write_bytes(id.encode())
            writer.writerow([id, "01_first", status, "30.0", "ok", f"{id}.wav", text])
    (tmp_path / "heldout.txt").write_text("Measure twice.\n")
    (tmp_path / "uv.lock").write_text("locked")
    monkeypatch.setattr(heldout, "LIST", tmp_path / "heldout.txt")
    monkeypatch.setattr(training, "ROOT", tmp_path)
    monkeypatch.setattr(training, "IMAGE_LOCK", tmp_path / "no-image.lock")
    monkeypatch.setenv("VK_COMMIT", "abc123")
    return tmp_path


def record(kit, name="mine_v2", epochs=300):
    return json.loads(training.write_record(name, epochs, kit / "clips", kit / "ckpts" / name).read_text())


def test_metadata_has_only_the_training_clips(kit):
    training.write_metadata(kit / "clips", kit / "metadata.csv")
    lines = (kit / "metadata.csv").read_text().splitlines()
    assert lines == ["audio_file|text", f"{kit}/clips/s01.wav|Fresh bread.", f"{kit}/clips/f01.wav|Free talk."]


def test_nothing_left_to_train_on_stops(kit):
    (kit / "heldout.txt").write_text("Measure twice.\nFresh bread.\nFree talk.\n")
    with pytest.raises(SystemExit, match="no clips to train on"):
        training.write_metadata(kit / "clips", kit / "metadata.csv")


def test_the_record_names_the_data_and_the_software(kit):
    made = record(kit)
    assert made["name"] == "mine_v2"
    assert made["commit"] == "abc123"
    assert made["seed"] == training.SEED
    assert made["lock"] == {"source": "uv.lock", "sha256": sha(b"locked")}
    assert made["config"]["epochs"] == 300
    assert made["config"]["learning_rate"] == 1e-5
    assert made["dataset"]["minutes"] == 1.0
    assert [(c["id"], c["sha256"]) for c in made["dataset"]["clips"]] == [("s01", sha(b"s01")), ("f01", sha(b"f01"))]
    assert made["heldout"]["clips"] == ["s02"]
    assert set(made["base_model"]) == {"repo", "revision", "sha256"}
    assert made["existing_checkpoints"] == []


def test_the_dataset_hash_follows_audio_and_text_only(kit):
    first = record(kit)["dataset"]["sha256"]
    (kit / "clips/s03.wav").write_bytes(b"not trained on")
    assert record(kit)["dataset"]["sha256"] == first
    (kit / "clips/s01.wav").write_bytes(b"another take")
    changed = record(kit)["dataset"]["sha256"]
    assert changed != first
    manifest = kit / "clips/manifest.csv"
    manifest.write_text(manifest.read_text().replace("Free talk.", "Free speech."))
    assert record(kit)["dataset"]["sha256"] not in (first, changed)


def test_every_run_keeps_its_own_record(kit):
    ckpts = kit / "ckpts/mine_v2"
    record(kit)
    (ckpts / "model_300.pt").touch()
    (ckpts / "model_last.pt").touch()
    record(kit)
    records = training.load_records(ckpts)
    assert [r["existing_checkpoints"] for r in records] == [[], ["model_300.pt", "model_last.pt"]]


def test_without_a_lock_file_the_installed_packages_are_hashed_and_listed(kit):
    (kit / "uv.lock").unlink()
    lock = record(kit)["lock"]
    assert lock["source"] == "installed packages"
    assert any(p.startswith("pytest==") for p in lock["packages"])


def test_the_image_lock_wins_inside_the_container(kit, monkeypatch):
    image = kit / "image.lock"
    image.write_text("built in")
    monkeypatch.setattr(training, "IMAGE_LOCK", image)
    assert record(kit)["lock"]["sha256"] == sha(b"built in")


def test_a_prepared_dataset_missing_a_clip_stops(kit):
    prepared = kit / "train_data/mine_v2_pinyin"
    prepared.mkdir(parents=True)
    (prepared / "duration.json").write_text(json.dumps({"duration": [1.0]}))
    with pytest.raises(SystemExit, match="1 of 2 clips"):
        training.check_prepared(prepared, kit / "clips")
    (prepared / "duration.json").write_text(json.dumps({"duration": [1.0, 2.0]}))
    training.check_prepared(prepared, kit / "clips")


def test_trained_texts_are_known_only_from_a_complete_history(kit):
    ckpts = kit / "ckpts/mine_v2"
    assert training.trained_texts(training.load_records(ckpts)) is None
    record(kit)
    assert training.trained_texts(training.load_records(ckpts)) == {"fresh bread", "free talk"}
    other = kit / "ckpts/mine_v1"
    other.mkdir(parents=True)
    (other / "model_300.pt").touch()
    record(kit, "mine_v1")
    assert training.trained_texts(training.load_records(other)) is None


def test_finetune_seeds_before_f5_starts(monkeypatch):
    calls = []
    cli = SimpleNamespace(main=lambda: calls.append(("train", sys.argv[1:])))
    monkeypatch.setitem(sys.modules, "accelerate", SimpleNamespace())
    monkeypatch.setitem(sys.modules, "accelerate.utils", SimpleNamespace(set_seed=lambda seed: calls.append(("seed", seed))))
    monkeypatch.setitem(sys.modules, "f5_tts", SimpleNamespace())
    monkeypatch.setitem(sys.modules, "f5_tts.train", SimpleNamespace(finetune_cli=cli))
    monkeypatch.setattr(training, "base_weights", lambda: Path("/models/base.safetensors"))
    monkeypatch.setattr(sys, "argv", ["training.py"])
    training.finetune("mine_v2", 5)
    assert calls[0] == ("seed", training.SEED)
    args = calls[1][1]
    assert args[args.index("--dataset_name") + 1] == "mine_v2"
    assert args[args.index("--epochs") + 1] == "5"
    assert args[args.index("--pretrain") + 1] == "/models/base.safetensors"
    assert "--finetune" in args


def test_kaggle_never_uploads_held_out_recordings(kit):
    count, minutes = kaggle_job.prepare_dataset(kit / "clips", kit / "stage", "someone/voice")
    assert (count, minutes) == (2, 1.0)
    assert sorted(p.name for p in (kit / "stage/clips").glob("*.wav")) == ["f01.wav", "s01.wav"]


def test_the_kaggle_kernel_carries_the_same_code_and_pins(kit):
    script = kaggle_job.kernel_script("v2", 300, "someone/voice")
    compile(script, "train.py", "exec")
    spec = kaggle_job.f5_requirement()
    assert spec.startswith("f5-tts @ https://files.pythonhosted.org/") and "#sha256=" in spec
    assert spec in script
    assert "'abc123'" in script
    support = {}
    exec(next(line for line in script.splitlines() if line.startswith("SUPPORT = ")), support)
    assert support["SUPPORT"].keys() == {"heldout.py", "heldout.txt", "downloads.py", "training.py"}
    kit_dir = Path(training.__file__).parent
    assert all(text == (kit_dir / name).read_text() for name, text in support["SUPPORT"].items())


def test_train_sh_shows_the_files_f5_skips():
    script = (Path(training.__file__).parent / "train.sh").read_text()
    kept = re.search(r'grep -E "([^"]+)"', script).group(1)
    shown = [
        "audio /clips/s01.wav not found, skipping",
        "Warning: Failed to process /clips/s01.wav due to error: bad header. Skipping corrupt file.",
        "For mine_v2_pinyin, sample count: 57",
    ]
    assert all(re.search(kept, line) for line in shown)
    assert not re.search(kept, "Saving to train_data/mine_v2_pinyin ...")


def test_an_exported_checkpoint_from_before_the_records_makes_the_history_incomplete(kit):
    ckpts = kit / "ckpts/mine_v1"
    ckpts.mkdir(parents=True)
    (ckpts / "trained_3000.pt").touch()
    (ckpts / "pretrained_model_1250000.safetensors").touch()
    assert record(kit, "mine_v1")["existing_checkpoints"] == ["trained_3000.pt"]
    assert training.trained_texts(training.load_records(ckpts)) is None
