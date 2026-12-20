import csv
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from take_check import TONE_FIX, check_tone_file

ROOT = Path(__file__).resolve().parent
MIN_PART_SECONDS = 1.0


def warn_bad_tone(clip_ids, rows, folder):
    for cid in clip_ids:
        row = rows[cid]
        tone = row.get("tone")
        tone_db = row.get("tone_db")
        if not tone:
            info = check_tone_file(folder / row["file"])
            tone, tone_db = info["tone"], info["tone_db"]
        if tone == "block":
            db_note = f" ({float(tone_db):+.1f} dB)" if tone_db not in (None, "") else ""
            print(f"warning: reference clip {cid} failed the tone check{db_note}: {TONE_FIX}", file=sys.stderr)


def load_rows(folder):
    with open(folder / "manifest.csv") as f:
        return {r["file"].removesuffix(".wav"): r for r in csv.DictReader(f) if r.get("file")}


def clip_likeness(embed, clips="clips"):
    folder = ROOT / clips
    rows = load_rows(folder)
    verified = [i for i, cid in enumerate(rows) if rows[cid].get("status") in ("OK", "FREE")]
    if not verified:
        return {}
    vectors = np.asarray(embed([folder / r["file"] for r in rows.values()]))
    vectors = vectors / np.linalg.norm(vectors, axis=1, keepdims=True)
    centroid = vectors[verified].mean(axis=0)
    return dict(zip(rows, (vectors @ centroid).tolist()))


def join_clips(files, gap, tail, max_seconds):
    parts, used = [], 0
    for file in files:
        audio, sr = sf.read(file)
        pause = int(gap * sr) if parts else 0
        if max_seconds is not None:
            room = int(max_seconds * sr) - used - pause
            if parts and room < min(len(audio), int(MIN_PART_SECONDS * sr)):
                break
            audio = audio[:room]
        parts += [np.zeros(pause), audio]
        used += pause + len(audio)
    joined = np.concatenate([*parts, np.zeros(int(tail * sr))])
    return (joined if max_seconds is None else joined[: int(max_seconds * sr)]), sr


def build_ref(spec, clips="clips", out_dir=None, gap=0.35, tail=1.0, max_seconds=None, likeness=None):
    folder = ROOT / clips
    rows = load_rows(folder)
    ids = spec.split("+")
    missing = [i for i in ids if i not in rows]
    if missing:
        raise ValueError(
            f"reference clip {', '.join(missing)} has no recorded file in {folder / 'manifest.csv'}; "
            "pick ids with a file (status OK or FREE) from that manifest"
        )
    warn_bad_tone(ids, rows, folder)
    if likeness:
        ids = sorted(ids, key=lambda i: -likeness[i])
    text = " ".join(rows[i]["text"] for i in ids)
    files = [folder / rows[i]["file"] for i in ids]
    if len(files) == 1 and (max_seconds is None or sf.info(files[0]).duration <= max_seconds):
        return str(files[0]), text
    out = Path(out_dir or ROOT / "generated" / "refs")
    out.mkdir(parents=True, exist_ok=True)
    options = ("" if tail == 1.0 else f"_tail{tail:g}") + ("" if max_seconds is None else f"_max{max_seconds:g}")
    path = out / f"{clips}_{'+'.join(ids)}{options}.wav"
    audio, sr = join_clips(files, gap, tail, max_seconds)
    sf.write(path, audio, sr, subtype="PCM_24")
    return str(path), text
