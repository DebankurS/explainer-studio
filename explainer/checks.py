import json
import os
import shutil
import sys
from pathlib import Path

from explainer.words import whisper_path, words_path

CHECK_VERSION = 1
FINAL_RENDER = "EXPLAINER_FINAL_RENDER"


def record_path(wav):
    wav = Path(wav)
    return wav.with_name(wav.stem + ".check.json")


def passed_version(wav):
    try:
        record = json.loads(record_path(wav).read_text())
    except (OSError, ValueError):
        return None
    return record.get("version") if isinstance(record, dict) else None


def is_checked(wav):
    return Path(wav).exists() and passed_version(wav) == CHECK_VERSION


def record_check(wav):
    path = record_path(wav)
    partial = path.with_name(f".{path.name}.partial")
    partial.write_text(json.dumps({"version": CHECK_VERSION}))
    os.replace(partial, path)


def discard_record(wav):
    record_path(wav).unlink(missing_ok=True)


def line_files(wav):
    return [Path(wav), whisper_path(wav), words_path(wav), record_path(wav)]


def discard(wav):
    for path in reversed(line_files(wav)):
        path.unlink(missing_ok=True)


def accept(items, staged, voice_dir, failed):
    staged, voice_dir = Path(staged), Path(voice_dir)
    voice_dir.mkdir(parents=True, exist_ok=True)
    keys = [item["key"] for item in items]
    passed = [key for key in keys if key not in failed]
    if not all(is_checked(staged / f"{key}.wav") for key in passed):
        raise SystemExit(
            "the machine that made this narration checks it with a different version of this project, so nothing was saved:"
            " run make deploy-gpu to update it, then narrate again"
        )
    for key in keys:
        discard(voice_dir / f"{key}.wav")
    for key in passed:
        for path in line_files(staged / f"{key}.wav"):
            if path.exists():
                shutil.move(path, voice_dir / path.name)
    return passed


def unchecked_text(lines):
    count = f"{len(lines)} narration line{' has' if len(lines) == 1 else 's have'} no checked audio:"
    return "\n".join([count, *(f"  line {number}: {text}" for number, text in lines)])


def main(argv=None):
    work = Path((argv or sys.argv[1:])[0])
    narrate = f"Run make voiceover video={work.name} (with publish=1 if you used it before), then render again."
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
