import json
import sys
import time
from pathlib import Path

import librosa
import soundfile as sf
import torch
from chatterbox.tts import ChatterboxTTS

sys.path.insert(0, str(next(p for p in Path(__file__).resolve().parents if (p / "refs.py").exists())))
from device import pick_device
from refs import build_ref, clip_likeness

EXAGGERATION = 0.5
CFG_WEIGHT = 0.5
REF_SECONDS = 10
VE_SR = 16000


def embed_clips(model, paths):
    return model.ve.embeds_from_wavs([librosa.load(p, sr=VE_SR)[0] for p in paths], sample_rate=VE_SR)


def main(items_path, out_dir):
    items = json.loads(Path(items_path).read_text())
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    model = ChatterboxTTS.from_pretrained(device=pick_device())
    prepared, likeness = None, None
    for i, item in enumerate(items, 1):
        target = out / f"{item['key']}.wav"
        if target.exists():
            continue
        spec = item["ref"]
        if spec != prepared:
            if "+" in spec and likeness is None:
                likeness = clip_likeness(lambda paths: embed_clips(model, paths))
            ref_file, _ = build_ref(spec, tail=0, max_seconds=REF_SECONDS, likeness=likeness)
            model.prepare_conditionals(ref_file, exaggeration=EXAGGERATION)
            prepared = spec
        torch.manual_seed(item.get("seed", 42))
        start = time.time()
        wav = model.generate(item["text"], exaggeration=EXAGGERATION, cfg_weight=CFG_WEIGHT)
        sf.write(target, wav.squeeze(0).cpu().numpy(), model.sr, subtype="PCM_16")
        print(f"[{i}/{len(items)}] {time.time() - start:.1f}s {item['text'][:70]}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
