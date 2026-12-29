import csv
import hashlib
import json
import os
import re
import sys
from importlib.metadata import version
from pathlib import Path

from downloads import FILES, HUB, sha256

ROOT = Path(__file__).resolve().parent
IMAGE = Path("/opt/vk")
SCRIPTS = {
    "kokoro": ["kokoro_gen.py"],
    "f5": ["narrate.py", "f5_model.py", "refs.py"],
    "chatterbox": ["chatterbox_gen.py", "refs.py"],
}
KOKORO_PACKAGES = ("kokoro-onnx", "onnxruntime")


def finetuned(name):
    m = re.fullmatch(r"ft(?:(v\d+)-)?(\d+)", name)
    if not m:
        return None
    dataset = f"mine_{m.group(1)}" if m.group(1) else "mine"
    return dataset, int(m.group(2))


def trained_files(name):
    spec = finetuned(name)
    if not spec:
        return None
    dataset, update = spec
    return ROOT / "ckpts" / dataset / f"trained_{update}.pt", ROOT / "train_data" / f"{dataset}_pinyin" / "vocab.txt"


def voice_id(item):
    return ":".join(item[field] for field in ("engine", "model", "ref", "clips") if field in item)


def text_hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def file_hash(path):
    return sha256(path) if path.is_file() else None


def large_file_hash(path):
    if not path.is_file():
        return None
    memory = ROOT / "generated" / "hashes.json"
    try:
        known = json.loads(memory.read_text())
    except (OSError, ValueError):
        known = {}
    name, stat = path.relative_to(ROOT).as_posix(), path.stat()
    seen = {"size": stat.st_size, "date": stat.st_mtime_ns}
    entry = known.get(name, {})
    if {**seen, "sha256": entry.get("sha256")} == entry:
        return entry["sha256"]
    known[name] = {**seen, "sha256": sha256(path)}
    memory.parent.mkdir(parents=True, exist_ok=True)
    partial = memory.with_name(f".{memory.name}.{os.getpid()}")
    partial.write_text(json.dumps(known, indent=1))
    os.replace(partial, memory)
    return known[name]["sha256"]


def script_hash(engine):
    hashes = []
    for name in SCRIPTS[engine]:
        places = [ROOT / name, ROOT / "engines" / engine / name, ROOT / "engines" / name]
        hashes.append(next((sha256(path) for path in places if path.is_file()), None))
    return text_hash(" ".join(hashes)) if all(hashes) else None


def lock_hash(engine, repo):
    project = "" if engine == "f5" else f"engines/{engine}"
    if repo:
        folder = ROOT.parent / "gpu"
    else:
        folder = IMAGE if (IMAGE / "venv").exists() else ROOT
    return file_hash(folder / project / "uv.lock")


def reference_parts(item):
    folder = ROOT / item.get("clips", "clips")
    manifest = folder / "manifest.csv"
    if not manifest.is_file():
        return {}
    with open(manifest, encoding="utf-8", newline="") as f:
        rows = {row["file"].removesuffix(".wav"): row for row in csv.DictReader(f) if row.get("file")}
    parts = {}
    for clip in item["ref"].split("+"):
        if clip in rows:
            parts[f"clip:{clip}"] = file_hash(folder / rows[clip]["file"])
            parts[f"text:{clip}"] = text_hash(rows[clip]["text"])
    return parts


def revisions(*names):
    return " ".join(HUB[name].revision for name in names)


def parts(item, repo=False):
    engine = item["engine"]
    found = {"script": script_hash(engine)}
    if engine == "kokoro":
        found["model"] = large_file_hash(ROOT / FILES["kokoro"].path)
        found["voices"] = large_file_hash(ROOT / FILES["kokoro-voices"].path)
        found |= {package: version(package) for package in KOKORO_PACKAGES}
    else:
        found["lock"] = lock_hash(engine, repo)
        found |= reference_parts(item)
    if engine == "chatterbox":
        found["model"] = revisions("chatterbox")
    if engine == "f5":
        trained = trained_files(item["model"])
        found["model"] = revisions("vocos") if trained else revisions("f5-base", "vocos")
        if trained and not repo:
            found["checkpoint"], found["vocab"] = large_file_hash(trained[0]), file_hash(trained[1])
    return {name: value for name, value in found.items() if value}


def every_voice(items, repo=False):
    return {name: parts(item, repo) for name, item in {voice_id(item): item for item in items}.items()}


if __name__ == "__main__":
    print(json.dumps(every_voice(json.load(sys.stdin))))
