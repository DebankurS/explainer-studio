import json
import sys
from pathlib import Path

from explainer.words import transcribe_new


def main(items_path, raw_dir, voice_dir):
    items = json.loads(Path(items_path).read_text())
    for i, n in transcribe_new(items, raw_dir, voice_dir):
        print(f"PROGRESS transcribe {i} {n}", flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:4])
