import json
import sys
from pathlib import Path

import soundfile as sf
from f5_model import load
from made_by import trained_files
from refs import build_ref

PRESETS = {
    "default": {},
    "tuned": {"nfe_step": 64, "cfg_strength": 1.5},
}


def load_model(name):
    if name == "base":
        return load()
    trained = trained_files(name)
    if trained:
        return load(*trained)
    raise ValueError(f"unknown model {name}; use base, ftN, or ftvK-N")


def main(pending_path, out_dir):
    items = json.loads(Path(pending_path).read_text())
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    models, refs = {}, {}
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
        wav, sr, _ = models[model_name].infer(
            ref_file=ref_file,
            ref_text=ref_text,
            gen_text=item["text"],
            seed=item.get("seed", 42),
            **PRESETS[item.get("preset", "default")],
        )
        sf.write(target, wav, sr, subtype="PCM_16")
        print(f"PROGRESS generate {i} {len(items)}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
