import csv
import re
from pathlib import Path

LIST = Path(__file__).resolve().parent / "heldout.txt"
VERIFIED = ("OK", "FREE")


def normalise(text):
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def sentences():
    return [line.strip() for line in LIST.read_text(encoding="utf-8").splitlines() if line.strip()]


def split(clips_dir):
    held_out = {normalise(sentence) for sentence in sentences()}
    with open(Path(clips_dir) / "manifest.csv", encoding="utf-8", newline="") as f:
        usable = [r for r in csv.DictReader(f) if r.get("file") and r.get("status") in VERIFIED]
    train = [r for r in usable if normalise(r["text"]) not in held_out]
    held = [r for r in usable if normalise(r["text"]) in held_out]
    return train, held
