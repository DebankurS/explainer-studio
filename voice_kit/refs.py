import csv
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from take_check import TONE_FIX, check_tone_file

ROOT = Path(__file__).resolve().parent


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


def build_ref(spec, clips="clips", out_dir=None, gap=0.35, tail=1.0):
    folder = ROOT / clips
    rows = {r["file"].removesuffix(".wav"): r for r in csv.DictReader(open(folder / "manifest.csv")) if r.get("file")}
    ids = spec.split("+")
    missing = [i for i in ids if i not in rows]
    if missing:
        raise ValueError(
            f"reference clip {', '.join(missing)} has no recorded file in {folder / 'manifest.csv'}; "
            "pick ids with a file (status OK or FREE) from that manifest"
        )
    warn_bad_tone(ids, rows, folder)
    if len(ids) == 1:
        return str(folder / rows[ids[0]]["file"]), rows[ids[0]]["text"]
    out = Path(out_dir or ROOT / "generated" / "refs")
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{clips}_{spec}.wav"
    parts, sr = [], None
    for i in ids:
        audio, sr = sf.read(folder / rows[i]["file"])
        parts += [audio, np.zeros(int(gap * sr))]
    parts[-1] = np.zeros(int(tail * sr))
    sf.write(path, np.concatenate(parts), sr, subtype="PCM_24")
    return str(path), " ".join(rows[i]["text"] for i in ids)
