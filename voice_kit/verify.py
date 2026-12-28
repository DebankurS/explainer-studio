import json
import sys
from pathlib import Path

from process import norm_words, similarity

from explainer.checks import discard_record, record_check
from explainer.words import cached_whisper, parse_text

THRESHOLD = 0.93


def score(texts, heard):
    return max(similarity(norm_words(t), norm_words(heard)) for t in texts)


def main(pending_path, audio_dir):
    items = json.loads(Path(pending_path).read_text())
    bad = []
    for i, item in enumerate(items, 1):
        wav = Path(audio_dir) / f"{item['key']}.wav"
        discard_record(wav)
        if not wav.exists():
            print(f"MISSING {i:>2} {item['text'][:60]}", flush=True)
            bad.append(item["key"])
            continue
        text = parse_text(cached_whisper(wav))
        similarity = score({item["text"], item.get("line", item["text"])}, text)
        if similarity < THRESHOLD:
            print(f"BAD {i:>2} {similarity:.3f}  {item['text'][:60]}\n      heard: {text}", flush=True)
            bad.append(item["key"])
        else:
            record_check(wav)
        print(f"PROGRESS verify {i} {len(items)}", flush=True)
    print(json.dumps(bad))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
