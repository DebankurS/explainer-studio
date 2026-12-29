import json
import sys
import time
from pathlib import Path

import soundfile as sf
import torch
from chatterbox.tts import ChatterboxTTS

sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "refs.py").exists())))
from device import pick_device
from downloads import hub
from refs import build_ref
from usage import save_usage

EXAGGERATION = 0.5
CFG_WEIGHT = 0.5


def main(items_path, out_dir):
    items = json.loads(Path(items_path).read_text())
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    model = ChatterboxTTS.from_local(hub("chatterbox"), pick_device())
    prepared, seconds = None, {}
    for i, item in enumerate(items, 1):
        target = out / f"{item['key']}.wav"
        if target.exists():
            continue
        spec = item["ref"]
        if spec != prepared:
            model.prepare_conditionals(build_ref(spec)[0], exaggeration=EXAGGERATION)
            prepared = spec
        torch.manual_seed(item.get("seed", 42))
        start = time.time()
        wav = model.generate(item["text"], exaggeration=EXAGGERATION, cfg_weight=CFG_WEIGHT)
        audio = wav.squeeze(0).cpu().numpy()
        seconds[item["key"]] = time.time() - start
        sf.write(target, audio, model.sr, subtype="PCM_16")
        print(f"[{i}/{len(items)}] {seconds[item['key']]:.1f}s {item['text'][:70]}", flush=True)
    save_usage(out, seconds)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
