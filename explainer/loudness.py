import json
import os
from concurrent.futures import ProcessPoolExecutor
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


def needs_level(wav, target=TARGET_LUFS, ceiling=CEILING_DBFS):
    loudness, peak = measure(wav)
    return loudness is not None and not on_target(loudness, peak, target, ceiling)


def level_line(wav, target=TARGET_LUFS, ceiling=CEILING_DBFS):
    if not needs_level(wav, target, ceiling):
        return None
    audio, sr = sf.read(str(wav))
    sf.write(str(wav), correct(audio, sr, target, ceiling), sr, subtype="PCM_16")
    return measure(wav)[0]


def workers(count):
    if count < 4:
        return 1
    return min(8, max(1, int(0.8 * (os.cpu_count() or 1))))


def level_dir(voice_dir):
    index_path = Path(voice_dir) / "index.json"
    index = json.loads(index_path.read_text()) if index_path.exists() else {}
    todo = [(key, wav) for key in index if (wav := Path(voice_dir) / f"{key}.wav").exists() and needs_level(wav)]
    count = workers(len(todo))
    wavs = [wav for _, wav in todo]
    if count == 1:
        results = [level_line(wav) for wav in wavs]
    else:
        with ProcessPoolExecutor(count) as pool:
            results = list(pool.map(level_line, wavs))
    return [(key, result) for (key, _), result in zip(todo, results) if result is not None]
