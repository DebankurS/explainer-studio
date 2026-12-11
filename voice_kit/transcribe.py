import json
import sys
from pathlib import Path

from explainer.words import transcribe_new


def progress(i, n):
    print(f"PROGRESS transcribe {i} {n}", flush=True)


def main(items_path, raw_dir, voice_dir):
    transcribe_new(json.loads(Path(items_path).read_text()), raw_dir, voice_dir, progress)


if __name__ == "__main__":
    main(*sys.argv[1:4])
