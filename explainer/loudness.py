import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import pyloudnorm
import soundfile as sf

TARGET_LUFS = -16.0
CEILING_DBFS = -1.5
TOLERANCE_LU = 1.0


def measure(wav):
    audio, sr = sf.read(str(wav))
    if len(audio) < int(0.4 * sr):
        return None, None
    loudness = pyloudnorm.Meter(sr).integrated_loudness(audio)
    if not np.isfinite(loudness):
        return None, None
    return loudness, 20 * np.log10(max(float(np.max(np.abs(audio))), 1e-9))


def level_line(wav, target=TARGET_LUFS, ceiling=CEILING_DBFS):
    loudness, peak = measure(wav)
    if loudness is None or (abs(loudness - target) < TOLERANCE_LU and peak <= ceiling + 0.5):
        return None
    sr = sf.info(str(wav)).samplerate
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "levelled.wav"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-i",
                str(wav),
                "-af",
                f"loudnorm=I={target}:TP={ceiling}:LRA=11",
                "-ar",
                str(sr),
                "-c:a",
                "pcm_s16le",
                str(out),
            ],
            check=True,
        )
        out.replace(wav)
    return measure(wav)[0]


def level_dir(voice_dir):
    index_path = Path(voice_dir) / "index.json"
    index = json.loads(index_path.read_text()) if index_path.exists() else {}
    levelled = []
    for key in index:
        wav = Path(voice_dir) / f"{key}.wav"
        if wav.exists() and (result := level_line(wav)) is not None:
            levelled.append((key, result))
    return levelled
