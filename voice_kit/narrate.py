import json
import re
import sys
import time
from pathlib import Path

import soundfile as sf
from f5_model import load
from refs import build_ref
from usage import save_usage

ROOT = Path(__file__).resolve().parent
PRESETS = {
    "default": {},
    "tuned": {"nfe_step": 64, "cfg_strength": 1.5},
}


def finetuned(name):
    m = re.fullmatch(r"ft(?:(v\d+)-)?(\d+)", name)
    if not m:
        return None
    dataset = f"mine_{m.group(1)}" if m.group(1) else "mine"
    return dataset, int(m.group(2))


def load_model(name):
    if name == "base":
        return load()
    spec = finetuned(name)
    if spec:
        dataset, update = spec
        return load(ROOT / "ckpts" / dataset / f"trained_{update}.pt", ROOT / "train_data" / f"{dataset}_pinyin" / "vocab.txt")
    raise ValueError(f"unknown model {name}; use base, ftN, or ftvK-N")


def main(pending_path, out_dir):
    items = json.loads(Path(pending_path).read_text())
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    models, refs, seconds = {}, {}, {}
    for i, item in enumerate(items, 1):
        target = out / f"{item['key']}.wav"
        if target.exists():
            print(f"PROGRESS generate {i} {len(items)}", flush=True)
            continue
        model_name = item.get("model", "base")
        if model_name not in models:
            models[model_name] = load_model(model_name)
        clips = item.get("clips", "clips")
        ref_key = (clips, item["ref"])
        if ref_key not in refs:
            refs[ref_key] = build_ref(item["ref"], clips=clips)
        ref_file, ref_text = refs[ref_key]
        start = time.time()
        wav, sr, _ = models[model_name].infer(
            ref_file=ref_file,
            ref_text=ref_text,
            gen_text=item["text"],
            seed=item.get("seed", 42),
            **PRESETS[item.get("preset", "default")],
        )
        seconds[item["key"]] = time.time() - start
        sf.write(target, wav, sr, subtype="PCM_16")
        print(f"PROGRESS generate {i} {len(items)}", flush=True)
    save_usage(out, seconds)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
