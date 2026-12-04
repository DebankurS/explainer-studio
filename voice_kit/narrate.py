import json
import re
import sys
import time
from pathlib import Path

import soundfile as sf
from device import pick_device
from f5_tts.api import F5TTS
from refs import build_ref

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
        return F5TTS(model="F5TTS_v1_Base", device=pick_device())
    spec = finetuned(name)
    if spec:
        dataset, update = spec
        return F5TTS(
            model="F5TTS_v1_Base",
            ckpt_file=str(ROOT / "ckpts" / dataset / f"trained_{update}.pt"),
            vocab_file=str(ROOT / "train_data" / f"{dataset}_pinyin" / "vocab.txt"),
            device=pick_device(),
        )
    raise ValueError(f"unknown model {name}; use base, ftN, or ftvK-N")


def main(pending_path, out_dir):
    items = json.loads(Path(pending_path).read_text())
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    models, refs = {}, {}
    for i, item in enumerate(items, 1):
        target = out / f"{item['key']}.wav"
        if target.exists():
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
        sf.write(target, wav, sr, subtype="PCM_16")
        print(f"[{i}/{len(items)}] {time.time() - start:.1f}s {item['text'][:70]}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
