import json
import sys
from pathlib import Path

from made_by import voice_id

from explainer.checks import accept


def main(pending_path, staged_dir, voice_dir, failed):
    items = json.loads(Path(pending_path).read_text())
    voices = json.loads((Path(voice_dir) / "made_by.json").read_text())
    accept([{**item, "made_by": voices[voice_id(item)]} for item in items], staged_dir, voice_dir, set(json.loads(failed)))


if __name__ == "__main__":
    main(*sys.argv[1:5])
