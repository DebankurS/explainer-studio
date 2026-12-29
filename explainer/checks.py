import json
import os
import shutil
from pathlib import Path

from explainer.words import whisper_path, words_path

CHECK_VERSION = 2
FINAL_RENDER = "EXPLAINER_FINAL_RENDER"


def record_path(wav):
    wav = Path(wav)
    return wav.with_name(wav.stem + ".check.json")


def read_record(wav):
    try:
        record = json.loads(record_path(wav).read_text())
    except (OSError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}


def made_by(wav):
    parts = read_record(wav).get("made_by")
    return parts if isinstance(parts, dict) else {}


def is_checked(wav):
    return Path(wav).exists() and read_record(wav).get("version") == CHECK_VERSION


def record_check(wav, made_by=None):
    path = record_path(wav)
    partial = path.with_name(f".{path.name}.partial")
    partial.write_text(json.dumps({"version": CHECK_VERSION} | ({"made_by": made_by} if made_by else {})))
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
            " run explainer setup --gpu to update it, then narrate again"
        )
    for item in items:
        if item["key"] in passed and item.get("made_by"):
            record_check(staged / f"{item['key']}.wav", item["made_by"])
    for key in keys:
        (discard if key in passed else discard_record)(voice_dir / f"{key}.wav")
    for key in passed:
        for path in line_files(staged / f"{key}.wav"):
            if path.exists():
                shutil.move(path, voice_dir / path.name)
    return passed


def unchecked_text(lines):
    count = f"{len(lines)} narration line{' has' if len(lines) == 1 else 's have'} no checked audio:"
    return "\n".join([count, *(f"  line {number}: {text}" for number, text in lines)])
