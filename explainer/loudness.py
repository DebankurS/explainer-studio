import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pyloudnorm
import soundfile as sf
from scipy.ndimage import minimum_filter1d
from scipy.signal import resample_poly

TARGET_LUFS = -16.0
CEILING_DBFS = -1.5
TOLERANCE_LU = 1.0
CORRECTION_PASSES = 4
STOP_WITHIN_LU = 0.1
LIMITER_HEADROOM_DB = 0.2
LIMITER_WINDOW_S = 0.005
OVERSAMPLE = 4


def true_peak(audio):
    mono = audio if audio.ndim == 1 else np.max(np.abs(audio), axis=1)
    upsampled = np.abs(resample_poly(mono, OVERSAMPLE, 1))
    pad = (-len(upsampled)) % OVERSAMPLE
    return np.pad(upsampled, (0, pad)).reshape(-1, OVERSAMPLE).max(axis=1)[: len(mono)]


def true_peak_db(audio):
    return 20 * np.log10(max(float(np.max(true_peak(audio))), 1e-9))


def loudness_of(audio, sr):
    if len(audio) < int(0.4 * sr):
        return None
    value = pyloudnorm.Meter(sr).integrated_loudness(audio)
    return value if np.isfinite(value) else None


def measure(wav):
    audio, sr = sf.read(str(wav))
    loudness = loudness_of(audio, sr)
    if loudness is None:
        return None, None
    return loudness, true_peak_db(audio)


def limit(audio, sr, ceiling):
    peaks = true_peak(audio)
    gain = np.minimum(1.0, 10 ** (ceiling / 20) / np.maximum(peaks, 1e-9))
    if gain.min() >= 1.0:
        return audio
    radius = max(1, int(LIMITER_WINDOW_S * sr))
    gain = minimum_filter1d(gain, 2 * radius + 1, mode="nearest")
    kernel = np.hanning(2 * radius + 3)[1:-1]
    gain = np.convolve(np.pad(gain, radius, mode="edge"), kernel / kernel.sum(), mode="valid")
    return audio * (gain if audio.ndim == 1 else gain[:, None])


def correct(audio, sr, target, ceiling):
    for _ in range(CORRECTION_PASSES):
        loudness = loudness_of(audio, sr)
        if loudness is None:
            break
        if abs(loudness - target) < STOP_WITHIN_LU and true_peak_db(audio) <= ceiling:
            break
        audio = limit(audio * 10 ** ((target - loudness) / 20), sr, ceiling - LIMITER_HEADROOM_DB)
    return audio


def on_target(loudness, peak, target, ceiling):
    return abs(loudness - target) < TOLERANCE_LU and peak <= ceiling


def level_measured(wav, loudness, peak, target=TARGET_LUFS, ceiling=CEILING_DBFS):
    if loudness is None or on_target(loudness, peak, target, ceiling):
        return None
    audio, sr = sf.read(str(wav))
    partial = Path(wav).with_name(f".{Path(wav).stem}.partial.wav")
    sf.write(str(partial), correct(audio, sr, target, ceiling), sr, subtype="PCM_16")
    os.replace(partial, wav)
    return loudness_of(*sf.read(str(wav)))


def level_line(wav, target=TARGET_LUFS, ceiling=CEILING_DBFS):
    return level_measured(wav, *measure(wav), target, ceiling)


def workers(count):
    if count < 4:
        return 1
    return min(8, max(1, int(0.8 * (os.cpu_count() or 1))))


def level_dir(voice_dir):
    index_path = Path(voice_dir) / "index.json"
    index = json.loads(index_path.read_text()) if index_path.exists() else {}
    measured = [(key, wav, *measure(wav)) for key in index if (wav := Path(voice_dir) / f"{key}.wav").exists()]
    todo = [
        (key, wav, loud, peak)
        for key, wav, loud, peak in measured
        if loud is not None and not on_target(loud, peak, TARGET_LUFS, CEILING_DBFS)
    ]
    count = workers(len(todo))
    if count == 1:
        results = [level_measured(wav, loud, peak) for _, wav, loud, peak in todo]
    else:
        with ThreadPoolExecutor(count) as pool:
            results = list(pool.map(lambda line: level_measured(*line[1:]), todo))
    return [(line[0], result) for line, result in zip(todo, results) if result is not None]
