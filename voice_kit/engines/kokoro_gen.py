import json
import sys
import time
from pathlib import Path

import soundfile as sf
from kokoro_onnx import Kokoro

MODELS = Path(__file__).resolve().parents[1] / "models" / "kokoro"
LANGS = {"a": "en-us", "b": "en-gb"}


def main(items_path, out_dir):
    items = json.loads(Path(items_path).read_text())
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    model_file, voices_file = MODELS / "kokoro-v1.0.onnx", MODELS / "voices-v1.0.bin"
    if not model_file.exists():
        sys.exit("Kokoro model missing: run `make models` first")
    kokoro = Kokoro(str(model_file), str(voices_file))
    for i, item in enumerate(items, 1):
        target = out / f"{item['key']}.wav"
        if target.exists():
            continue
        voice = item["voice"]
        start = time.time()
        samples, sr = kokoro.create(item["text"], voice=voice, speed=float(item.get("speed", 1.0)), lang=LANGS.get(voice[0], "en-us"))
        sf.write(target, samples, sr, subtype="PCM_16")
        print(f"[{i}/{len(items)}] {time.time() - start:.1f}s {item['text'][:70]}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
