import json
import sys
from pathlib import Path

from explainer.checks import is_checked, unchecked_text
from explainer.voice import saved_voice


def main(argv=None):
    work = Path((argv or sys.argv[1:])[0])
    publish = "" if saved_voice(work) else " (with publish=1 if you used it before)"
    narrate = f"Run make voiceover video={work.name}{publish}, then render again."
    timeline = work / "public" / "timeline.json"
    if not timeline.exists():
        print(f"There is no narration to render yet. {narrate}", file=sys.stderr)
        return 1
    lines = json.loads(timeline.read_text())
    unchecked = [(line["index"], line["text"]) for line in lines if not (line["file"] and is_checked(work / "voice" / line["file"]))]
    if unchecked:
        print(f"{unchecked_text(unchecked)}\n{narrate}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
