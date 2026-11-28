import csv
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent


def build_ref(spec, clips="clips", out_dir=None, gap=0.35, tail=1.0):
    folder = ROOT / clips
    rows = {r["file"].removesuffix(".wav"): r for r in csv.DictReader(open(folder / "manifest.csv"))}
    ids = spec.split("+")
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
