import json
import sys
from pathlib import Path

from explainer.checks import discard_record, record_check
from explainer.line_match import differences
from explainer.words import cached_whisper, parse_text


def problems(item, heard):
    return differences(item.get("line", item["text"]), heard, item.get("names"))


def explained(script, heard):
    if not script:
        return f"extra words: {heard}"
    return f"script: {script} | heard: {heard or 'nothing'}"


def main(pending_path, audio_dir):
    items = json.loads(Path(pending_path).read_text())
    bad = []
    for i, item in enumerate(items, 1):
        wav = Path(audio_dir) / f"{item['key']}.wav"
        line = item.get("line", item["text"])
        discard_record(wav)
        if not wav.exists():
            print(f"NO AUDIO for this line: {line}", flush=True)
            bad.append(item["key"])
            continue
        wrong = problems(item, parse_text(cached_whisper(wav)))
        if wrong:
            print("\n".join([f"DIFFERENT WORDS in this line: {line}", *(f"  {explained(*pair)}" for pair in wrong)]), flush=True)
            bad.append(item["key"])
        else:
            record_check(wav)
        print(f"PROGRESS verify {i} {len(items)}", flush=True)
    print(json.dumps(bad))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
