import argparse
import json
import os
import shutil
import sys
import tomllib
from pathlib import Path

from training import minutes, training_clips

ROOT = Path(__file__).resolve().parent
LOCK = ROOT.parent / "gpu" / "uv.lock"
SUPPORT = ["heldout.py", "heldout.txt", "downloads.py", "training.py"]
BUDGET_HOURS = 10.0


def kaggle_username(require_auth=True):
    user = os.environ.get("KAGGLE_USER") or os.environ.get("KAGGLE_USERNAME")
    cred = Path(os.environ.get("KAGGLE_CONFIG_DIR", Path.home() / ".kaggle")) / "kaggle.json"
    has_env_auth = bool(os.environ.get("KAGGLE_KEY") or os.environ.get("KAGGLE_API_TOKEN"))
    if cred.exists():
        data = json.loads(cred.read_text())
        user = user or data.get("username")
    elif require_auth and not has_env_auth:
        sys.exit(
            "Kaggle API credentials not found. Place your token at ~/.kaggle/kaggle.json "
            "(chmod 600) or set KAGGLE_USERNAME and KAGGLE_KEY in your environment."
        )
    if not user:
        sys.exit("Kaggle username not found; set KAGGLE_USER in config.env or include username in ~/.kaggle/kaggle.json")
    return user


def f5_requirement():
    package = next(p for p in tomllib.loads(LOCK.read_text())["package"] if p["name"] == "f5-tts")
    wheel = package["wheels"][0]
    return f"f5-tts @ {wheel['url']}#{wheel['hash'].replace(':', '=')}"


def prepare_dataset(clips_dir, out_dir, slug):
    clips_dir = Path(clips_dir)
    out_dir = Path(out_dir)
    manifest = clips_dir / "manifest.csv"
    if not manifest.exists():
        sys.exit(f"{manifest} not found; run explainer voice process first")
    rows, _ = training_clips(clips_dir)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    staged_clips = out_dir / "clips"
    staged_clips.mkdir(parents=True)
    shutil.copy2(manifest, staged_clips / "manifest.csv")
    for r in rows:
        shutil.copy2(clips_dir / r["file"], staged_clips / r["file"])
    title = slug.split("/")[-1]
    meta = {
        "title": title,
        "id": slug,
        "licenses": [{"name": "other"}],
        "isPrivate": True,
    }
    (out_dir / "dataset-metadata.json").write_text(json.dumps(meta, indent=2) + "\n")
    return len(rows), minutes(rows)


def kernel_script(version, epochs, dataset_slug, budget_hours=BUDGET_HOURS):
    name = f"mine_{version}"
    dataset_dir = dataset_slug.split("/")[-1]
    support = {file: (ROOT / file).read_text(encoding="utf-8") for file in SUPPORT}
    return f"""import json
import os
import shutil
import subprocess
import sys
import time
from importlib.resources import files
from pathlib import Path

NAME = {name!r}
EPOCHS = {int(epochs)}
DATASET_DIR = {dataset_dir!r}
COMMIT = {os.environ.get("VK_COMMIT") or "unknown"!r}
SUPPORT = {support!r}
BUDGET_S = {float(budget_hours) * 3600:.0f}
STABLE_S = 120
WORK = Path("/kaggle/working")
INPUT = Path("/kaggle/input")
CKPTS = WORK / "ckpts" / NAME
DATA = WORK / "train_data"
TRAIN_DATA = DATA / f"{{NAME}}_pinyin"
KIT = Path("/tmp/voice_kit")
STARTED = time.monotonic()

subprocess.run([sys.executable, "-m", "pip", "install", "-q", {f5_requirement()!r}], check=True)
KIT.mkdir(exist_ok=True)
for file, text in SUPPORT.items():
    (KIT / file).write_text(text, encoding="utf-8")
sys.path.insert(0, str(KIT))
os.environ["VK_COMMIT"] = COMMIT

import torch
import training
from downloads import ensure


def arch_supported():
    major, minor = torch.cuda.get_device_capability(0)
    for arch in torch.cuda.get_arch_list():
        digits = "".join(c for c in arch.removeprefix("sm_") if c.isdigit())
        if arch.startswith("sm_") and len(digits) >= 2 and int(digits[:-1]) == major and int(digits[-1]) <= minor:
            return True
    return False


if not torch.cuda.is_available():
    sys.exit("no GPU in this session: the kernel must run with a GPU accelerator")
if not arch_supported():
    sys.exit(f"{{torch.cuda.get_device_name(0)}} isn't supported by torch {{torch.__version__}}; push with --accelerator NvidiaTeslaT4")
print(f"gpu: {{torch.cuda.get_device_name(0)}}, torch {{torch.__version__}}", flush=True)

CKPTS.mkdir(parents=True, exist_ok=True)
ensure("f5-vocab", WORK)

f5_pkg = Path(str(files("f5_tts")))
f5_root = f5_pkg.parents[1]
for sub, target in (("data", DATA), ("ckpts", WORK / "ckpts")):
    link = f5_root / sub
    if link.is_symlink():
        link.unlink()
    if link.exists():
        sys.exit(f"{{link}} exists and isn't a symlink; F5 would read it instead of {{target}}")
    link.symlink_to(target)

previous = sorted(INPUT.glob(f"**/ckpts/{{NAME}}/model_last.pt"))
if previous:
    shutil.copy2(previous[-1], CKPTS / "model_last.pt")
    for record in previous[-1].parent.glob("run-*.json"):
        shutil.copy2(record, CKPTS / record.name)
    print(f"resuming from {{previous[-1]}}", flush=True)

clips_root = INPUT / DATASET_DIR / "clips"
if not clips_root.exists():
    clips_root = next(INPUT.glob("**/clips/manifest.csv")).parent
meta = WORK / "metadata.csv"
training.write_metadata(clips_root, meta)

prep = f5_pkg / "train/datasets/prepare_csv_wavs.py"
subprocess.run([sys.executable, str(prep), str(meta), str(TRAIN_DATA)], check=True)
training.check_prepared(TRAIN_DATA, clips_root)
training.base_weights()
training.write_record(NAME, EPOCHS, clips_root, CKPTS)


def update_of(path):
    return int(path.stem.split("_")[1])


def export(src):
    dst = CKPTS / f"trained_{{update_of(src)}}.pt"
    ck = torch.load(src, map_location="cpu", weights_only=False)
    weights = {{f"ema_model.{{k}}": v.half() for k, v in ck["model_state_dict"].items()}}
    torch.save({{"ema_model_state_dict": weights}}, dst)
    del ck, weights
    src.unlink()
    print(f"exported {{dst.name}} ({{dst.stat().st_size / 1e9:.2f}} GB), removed {{src.name}}", flush=True)


def export_saved(final=False):
    saved = sorted(CKPTS.glob("model_[0-9]*.pt"), key=update_of)
    for src in saved:
        settled = time.time() - src.stat().st_mtime > STABLE_S
        if final or src != saved[-1] or settled:
            export(src)


def last_saved():
    last = CKPTS / "model_last.pt"
    return last.stat().st_mtime if last.exists() else 0.0


trainer = subprocess.Popen([sys.executable, str(KIT / "training.py"), "finetune", NAME, str(EPOCHS)])
stopped = False
while trainer.poll() is None:
    time.sleep(30)
    export_saved()
    if time.monotonic() - STARTED > BUDGET_S:
        seen = last_saved()
        deadline = time.monotonic() + 900
        while trainer.poll() is None and last_saved() == seen and time.monotonic() < deadline:
            time.sleep(10)
        time.sleep(30)
        trainer.terminate()
        trainer.wait()
        stopped = True
        print(f"stopped after {{BUDGET_S / 3600:.1f}} h, right after a model_last.pt save; run explainer voice train again to resume", flush=True)
        break
export_saved(final=True)
finished = not stopped and trainer.returncode == 0
if finished:
    (CKPTS / "model_last.pt").unlink(missing_ok=True)
(WORK / "status.json").write_text(json.dumps({{"name": NAME, "finished": finished, "returncode": trainer.returncode}}) + "\\n")
if not stopped and trainer.returncode != 0:
    sys.exit(trainer.returncode)
"""


def prepare_kernel(out_dir, kernel_slug, dataset_slug, version, epochs=300, resume_kernel=None):
    out_dir = Path(out_dir)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    title = kernel_slug.split("/")[-1]
    meta = {
        "id": kernel_slug,
        "title": title,
        "code_file": "train.py",
        "language": "python",
        "kernel_type": "script",
        "is_private": True,
        "enable_gpu": True,
        "enable_internet": True,
        "dataset_sources": [dataset_slug],
        "competition_sources": [],
        "kernel_sources": [resume_kernel] if resume_kernel else [],
    }
    (out_dir / "kernel-metadata.json").write_text(json.dumps(meta, indent=2) + "\n")
    (out_dir / "train.py").write_text(kernel_script(version, epochs, dataset_slug))
    return out_dir


def main():
    parser = argparse.ArgumentParser(description="Prepare private Kaggle dataset and GPU training kernel")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("user")
    ds = sub.add_parser("dataset")
    ds.add_argument("clips_dir")
    ds.add_argument("out_dir")
    ds.add_argument("slug")
    kr = sub.add_parser("kernel")
    kr.add_argument("out_dir")
    kr.add_argument("kernel_slug")
    kr.add_argument("dataset_slug")
    kr.add_argument("version")
    kr.add_argument("--epochs", type=int, default=300)
    kr.add_argument("--resume", default="")
    st = sub.add_parser("finished")
    st.add_argument("status_dir")
    args = parser.parse_args()
    if args.cmd == "user":
        print(kaggle_username())
    elif args.cmd == "dataset":
        count, mins = prepare_dataset(args.clips_dir, args.out_dir, args.slug)
        print(f"staged {count} clips ({mins:.1f} min) in {args.out_dir} (private dataset {args.slug})")
    elif args.cmd == "kernel":
        prepare_kernel(args.out_dir, args.kernel_slug, args.dataset_slug, args.version, args.epochs, args.resume or None)
        print(f"prepared kernel {args.kernel_slug} in {args.out_dir}")
    elif args.cmd == "finished":
        found = sorted(Path(args.status_dir).glob("**/status.json"))
        sys.exit(0 if found and json.loads(found[-1].read_text()).get("finished") else 1)


if __name__ == "__main__":
    main()
