import json
import subprocess
import sys
import tempfile
from pathlib import Path

from process import WHISPER_MODEL, norm_words, similarity

THRESHOLD = 0.93


def heard(wav):
    with tempfile.TemporaryDirectory() as d:
        w = Path(d) / "a.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-ar", "16000", "-ac", "1", str(w)], check=True)
        out = subprocess.run(["whisper-cli", "-m", str(WHISPER_MODEL), "-f", str(w), "-l", "en", "-nt"], capture_output=True, text=True)
    return " ".join(out.stdout.split())


def main(pending_path, audio_dir):
    items = json.loads(Path(pending_path).read_text())
    bad = []
    for i, item in enumerate(items, 1):
        wav = Path(audio_dir) / f"{item['key']}.wav"
        if not wav.exists():
            print(f"MISSING {i:>2} {item['text'][:60]}", flush=True)
            bad.append(item["key"])
            continue
        text = heard(wav)
        score = max(similarity(norm_words(t), norm_words(text)) for t in {item["text"], item.get("line", item["text"])})
        ok = score >= THRESHOLD
        if not ok:
            print(f"BAD {i:>2} {score:.3f}  {item['text'][:60]}\n      heard: {text}", flush=True)
            bad.append(item["key"])
        print(f"PROGRESS verify {i} {len(items)}", flush=True)
    print(json.dumps(bad))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
