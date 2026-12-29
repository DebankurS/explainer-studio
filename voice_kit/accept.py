import json
import sys
from pathlib import Path

from made_by import voice_id

from explainer.checks import accept
from explainer.delivery import delivery_path, note_delivery


def main(pending_path, staged_dir, voice_dir, failed):
    items = json.loads(Path(pending_path).read_text())
    voices = json.loads((Path(voice_dir) / "made_by.json").read_text())
    passed = accept([{**item, "made_by": voices[voice_id(item)]} for item in items], staged_dir, voice_dir, set(json.loads(failed)))
    if not delivery_path(staged_dir).exists():
        print("The GPU machine doesn't check pauses, pace and endings yet: run explainer setup --gpu to update it.", file=sys.stderr)
    print(json.dumps(note_delivery(items, staged_dir, voice_dir, passed)))


if __name__ == "__main__":
    main(*sys.argv[1:5])
