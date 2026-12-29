import hashlib
import importlib.metadata
import json
import os
import platform
import sys
from datetime import UTC, datetime
from pathlib import Path

import heldout
from downloads import F5_BASE, HUB, base_weights, sha256

ROOT = Path(__file__).resolve().parent
IMAGE_LOCK = Path("/opt/vk/uv.lock")
SEED = 42
SETTINGS = {
    "exp_name": "F5TTS_v1_Base",
    "tokenizer": "pinyin",
    "learning_rate": 1e-5,
    "batch_size_per_gpu": 3200,
    "batch_size_type": "frame",
    "max_samples": 64,
    "num_warmup_updates": 100,
    "save_per_updates": 300,
    "last_per_updates": 100,
    "keep_last_n_checkpoints": -1,
}


def training_clips(clips_dir):
    train, held = heldout.split(clips_dir)
    if not train:
        sys.exit(f"no clips to train on in {Path(clips_dir) / 'manifest.csv'}")
    return train, held


def minutes(rows):
    return round(sum(float(r["duration"]) for r in rows) / 60, 1)


def write_metadata(clips_dir, path):
    train, held = training_clips(clips_dir)
    with open(path, "w", encoding="utf-8") as f:
        f.write("audio_file|text\n")
        for r in train:
            f.write(f"{Path(clips_dir).absolute() / r['file']}|{r['text']}\n")
    print(f"{len(train)} clips, {minutes(train)} minutes; {len(held)} held out for evaluation", flush=True)
    if not held:
        print("note: none of the sentences in heldout.txt are recorded, so explainer voice eval will have nothing to score", flush=True)


def check_prepared(prepared, clips_dir):
    train, _ = training_clips(clips_dir)
    count = len(json.loads((Path(prepared) / "duration.json").read_text())["duration"])
    if count != len(train):
        sys.exit(f"F5 prepared {count} of {len(train)} clips; look for skipped files above, fix them and train again")


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def lock_hash():
    for path in (IMAGE_LOCK, ROOT / "uv.lock"):
        if path.is_file():
            return {"source": "uv.lock", "sha256": sha256(path)}
    packages = sorted({f"{d.metadata['Name']}=={d.version}" for d in importlib.metadata.distributions()})
    return {"source": "installed packages", "sha256": digest(packages), "packages": packages}


def installed(package):
    try:
        return importlib.metadata.version(package)
    except importlib.metadata.PackageNotFoundError:
        return None


def environment():
    found = {"python": platform.python_version()} | {name: installed(name) for name in ("f5-tts", "torch", "torchaudio", "accelerate")}
    try:
        import torch
    except ImportError:
        return found
    return found | {"cuda": torch.version.cuda, "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None}


def write_record(name, epochs, clips_dir, ckpts):
    train, held = training_clips(clips_dir)
    clips = [{"id": r["id"], "sha256": sha256(Path(clips_dir) / r["file"]), "text": r["text"]} for r in train]
    base = HUB["f5-base"]
    started = datetime.now(UTC)
    record = {
        "name": name,
        "started": started.isoformat(timespec="seconds"),
        "commit": os.environ.get("VK_COMMIT") or "unknown",
        "seed": SEED,
        "config": {**SETTINGS, "epochs": int(epochs)},
        "lock": lock_hash(),
        "environment": environment(),
        "base_model": {"repo": base.repo, "revision": base.revision, "sha256": base.files[F5_BASE]},
        "dataset": {"sha256": digest(clips), "minutes": minutes(train), "clips": clips},
        "heldout": {"sha256": digest(heldout.sentences()), "clips": [r["id"] for r in held]},
        "existing_checkpoints": sorted(p.name for kind in ("model", "trained") for p in Path(ckpts).glob(f"{kind}_*.pt")),
    }
    path = Path(ckpts) / f"run-{started:%Y%m%dT%H%M%S%fZ}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"run record: {path}", flush=True)
    return path


def load_records(ckpts):
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(ckpts).glob("run-*.json"))]


def trained_texts(records):
    if not records or records[0]["existing_checkpoints"]:
        return None
    return {heldout.normalise(clip["text"]) for record in records for clip in record["dataset"]["clips"]}


def finetune(name, epochs):
    from accelerate.utils import set_seed
    from f5_tts.train import finetune_cli

    set_seed(SEED)
    options = {**SETTINGS, "epochs": epochs, "dataset_name": name, "pretrain": base_weights()}
    sys.argv = ["finetune_cli", "--finetune", *(str(part) for key, value in options.items() for part in (f"--{key}", value))]
    finetune_cli.main()


def main(step, name, epochs):
    clips, prepared, ckpts = ROOT / "clips", ROOT / "train_data" / f"{name}_pinyin", ROOT / "ckpts" / name
    if step == "metadata":
        from take_check import validate_training_manifest

        validate_training_manifest(clips / "manifest.csv")
        write_metadata(clips, clips / "metadata.csv")
    elif step == "record":
        check_prepared(prepared, clips)
        base_weights()
        write_record(name, epochs, clips, ckpts)
    elif step == "finetune":
        finetune(name, epochs)
    else:
        sys.exit(f"unknown step {step}; expected metadata, record or finetune")


if __name__ == "__main__":
    main(*sys.argv[1:4])
