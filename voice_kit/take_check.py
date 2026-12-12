import csv
import json
import sys

import numpy as np
import soundfile as sf
from scipy import integrate, signal

RATE = 48000
FRAME = 0.05
ROOM_TONE = (0.3, 1.8)
SPEECH_ABOVE_FLOOR = 12
SNR_CLEAN = 35
SNR_MIN = 15
PEAK_TARGET = -12
PEAK_HIGH = -3
PEAK_LOW = -18
MIN_SECONDS = 5
ROOM_TONE_SPREAD = 6
CLIP_LEVEL = 0.999
CLIP_RUN = 3
TONE_ABOVE = 15

TONE_LOW_MID = (200, 500)
TONE_PRESENCE = (2000, 8000)
TONE_PITCH_ANCHOR = 150.0
TONE_PITCH_SLOPE = 3.5
TONE_WARN_DB = 14.5
TONE_BLOCK_DB = 18.0
TONE_TRAIN_FAIL_SHARE = 0.5
TONE_ENFORCED = False
TONE_FIX = (
    "move back from the mic (a hand-span or more), angle it slightly off-axis, "
    "move away from walls and corners, and use the mic's low-cut if it has one"
)


def db(x):
    return float(10 * np.log10(x + 1e-12))


def frame_db(audio, sr):
    hop = int(sr * FRAME)
    n = len(audio) // hop
    if n == 0:
        return np.array([-120.0])
    frames = audio[: n * hop].reshape(n, hop)
    return 10 * np.log10(np.mean(frames**2, axis=1) + 1e-12)


def clipped_runs(audio):
    hot = np.abs(audio) >= CLIP_LEVEL
    if not hot.any():
        return 0
    edges = np.diff(np.concatenate(([0], hot.astype(np.int8), [0])))
    starts, ends = np.where(edges == 1)[0], np.where(edges == -1)[0]
    return int(np.sum(ends - starts >= CLIP_RUN))


def tones(room, sr):
    if len(room) < sr // 2:
        return []
    spectrum = 10 * np.log10(np.abs(np.fft.rfft(room * np.hanning(len(room)))) ** 2 + 1e-20)
    freqs = np.fft.rfftfreq(len(room), 1 / sr)
    found = []
    for i in np.where((freqs >= 40) & (freqs <= 500))[0]:
        near = np.abs(freqs - freqs[i])
        if spectrum[i] < spectrum[near <= 3].max():
            continue
        if spectrum[i] - np.median(spectrum[(near > 5) & (near <= 25)]) > TONE_ABOVE:
            found.append(int(round(freqs[i])))
    return found[:4]


def isolated_bursts(levels, floor):
    active = levels > floor + 10
    gap = int(0.5 / FRAME)
    bursts, i = 0, 0
    while i < len(active):
        if not active[i]:
            i += 1
            continue
        j = i
        while j < len(active) and active[j]:
            j += 1
        before = active[max(0, i - gap) : i]
        after = active[j : j + gap]
        if j - i <= 4 and not before.any() and not after.any():
            bursts += 1
        i = j
    return bursts


def room_tone(levels, rough_floor):
    start, end = int(ROOM_TONE[0] / FRAME), int(ROOM_TONE[1] / FRAME)
    head = levels[start:end]
    first = int(0.5 / FRAME)
    if len(head) < first:
        return None, 0
    base = float(np.median(head[:first]))
    if base > rough_floor + 6:
        return None, 0
    active = head > base + 10
    stop = len(head)
    for i in range(len(head)):
        if active[i : i + 5].sum() >= 4:
            stop = i
            break
    room = head[:stop]
    if len(room) < first:
        return None, 0
    clicks = int(np.sum(np.diff(np.concatenate(([0], (room > base + 10).astype(np.int8)))) == 1))
    return room[room <= base + 10], clicks


def _estimate_pitch_hz(frames, sr):
    lo, hi = int(sr / 350), int(sr / 70)
    f0s = []
    for frame in frames:
        f = frame - np.mean(frame)
        if np.sqrt(np.mean(f**2)) < 1e-4 or len(f) <= hi:
            continue
        n = len(f)
        spectrum = np.fft.rfft(f, 2 * n)
        acf = np.fft.irfft(spectrum * np.conj(spectrum), 2 * n)[:n]
        cum = np.cumsum(f**2)
        denom = cum[-1] + np.concatenate(([cum[-1]], cum[-1] - cum[:-1]))[:n]
        nsdf = np.where(denom > 1e-12, 2.0 * acf / denom, 0.0)
        seg = nsdf[lo : hi + 1]
        peak = float(np.max(seg))
        if peak < 0.5:
            continue
        thresh = max(0.5, 0.8 * peak)
        lag = None
        for i in range(1, len(seg) - 1):
            if seg[i] >= thresh and seg[i] >= seg[i - 1] and seg[i] >= seg[i + 1]:
                lag = lo + i
                break
        if lag is None:
            lag = lo + int(np.argmax(seg))
        f0s.append(sr / lag)
    return float(np.median(f0s)) if len(f0s) >= 3 else None


def measure_tone(audio, sr, speech_mask=None):
    if audio.ndim > 1:
        audio = audio[:, 0]
    audio = np.asarray(audio, dtype=np.float64)
    hop = int(sr * FRAME)
    n = len(audio) // hop
    if n == 0 or len(audio) < int(0.4 * sr):
        return dict(tone="ok", tone_db=None, pitch_hz=None)
    frames = audio[: n * hop].reshape(n, hop)
    if speech_mask is None or len(speech_mask) != n:
        levels = 10 * np.log10(np.mean(frames**2, axis=1) + 1e-12)
        speech_mask = (levels > float(np.percentile(levels, 95)) - 20) & (levels > -60)
    if not np.any(speech_mask):
        return dict(tone="ok", tone_db=None, pitch_hz=None)
    speech = frames[speech_mask].reshape(-1)
    if len(speech) < int(0.4 * sr):
        return dict(tone="ok", tone_db=None, pitch_hz=None)
    nperseg = min(max(256, int(2 ** np.floor(np.log2(0.05 * sr)))), len(speech))
    freqs, psd = signal.welch(speech, fs=sr, nperseg=nperseg, noverlap=nperseg // 2)
    lm_mask = (freqs >= TONE_LOW_MID[0]) & (freqs <= TONE_LOW_MID[1])
    pr_hi = min(TONE_PRESENCE[1], sr / 2.0)
    pr_mask = (freqs >= TONE_PRESENCE[0]) & (freqs <= pr_hi)
    if not np.any(lm_mask) or not np.any(pr_mask):
        return dict(tone="ok", tone_db=None, pitch_hz=None)
    low_mid = float(integrate.trapezoid(psd[lm_mask], freqs[lm_mask]))
    presence = float(integrate.trapezoid(psd[pr_mask], freqs[pr_mask]))
    tone_db = round(float(10 * np.log10((low_mid + 1e-18) / (presence + 1e-18))), 2)
    pitch_hz = _estimate_pitch_hz(frames[speech_mask], sr)
    ref_pitch = float(np.clip(pitch_hz, 75.0, 300.0)) if pitch_hz else TONE_PITCH_ANCHOR
    adj = TONE_PITCH_SLOPE * float(np.log2(ref_pitch / TONE_PITCH_ANCHOR))
    warn_limit = TONE_WARN_DB + adj
    block_limit = TONE_BLOCK_DB + adj
    tone = "block" if tone_db > block_limit else ("warn" if tone_db > warn_limit else "ok")
    return dict(tone=tone, tone_db=tone_db, pitch_hz=round(pitch_hz, 1) if pitch_hz else None)


def check_tone_file(path):
    audio, sr = sf.read(str(path), dtype="float32", always_2d=False)
    return measure_tone(audio, sr)


def validate_training_manifest(manifest_path):
    rows = list(csv.DictReader(open(manifest_path)))
    recorded = [r for r in rows if r.get("file")]
    failed = [r for r in recorded if r.get("tone") == "block"]
    usable = [r for r in recorded if r.get("status") in ("OK", "FREE")]
    if not failed:
        return
    sessions = ", ".join(sorted({r["session"] for r in failed}))
    if not TONE_ENFORCED:
        print(
            f"note: {len(failed)} of {len(recorded)} clips sound boomy (sessions: {sessions}); they are still trained on. "
            f"For the next session: {TONE_FIX}.",
            file=sys.stderr,
        )
        return
    if len(failed) >= len(recorded) * TONE_TRAIN_FAIL_SHARE or not usable:
        sys.exit(
            f"training refused: {len(failed)} of {len(recorded)} clips failed the tone check "
            f"(sessions: {sessions}). {TONE_FIX.capitalize()}, re-record, and run make voice-process."
        )
    print(
        f"warning: {len(failed)} of {len(recorded)} clips failed the tone check and were skipped (sessions: {sessions})",
        file=sys.stderr,
    )


def analyse(audio, sr, overflows=0):
    if audio.ndim > 1:
        audio = audio[:, 0]
    seconds = len(audio) / sr
    peak_lin = float(np.max(np.abs(audio))) if len(audio) else 0.0
    peak = 20 * np.log10(peak_lin + 1e-9)
    levels = frame_db(audio, sr)
    rough_floor = float(np.percentile(levels, 5))
    room_levels, clicks = room_tone(levels, rough_floor)
    room_tone_ok = room_levels is not None
    floor = float(np.median(room_levels)) if room_tone_ok else rough_floor
    spread = float(np.percentile(room_levels, 90) - np.percentile(room_levels, 10)) if room_tone_ok else 0.0
    speech_mask = levels > floor + SPEECH_ABOVE_FLOOR
    speech = levels[speech_mask]
    speech_level = db(np.mean(10 ** (speech / 10))) if len(speech) else floor
    snr = speech_level - floor
    room = audio[int(ROOM_TONE[0] * sr) : int(ROOM_TONE[0] * sr) + len(room_levels) * int(sr * FRAME)] if room_tone_ok else np.array([])
    tone_info = measure_tone(audio, sr, speech_mask) if peak >= -60 and len(speech) else dict(tone="ok", tone_db=None, pitch_hz=None)
    report = dict(
        seconds=round(seconds, 2),
        peak_db=round(peak, 1),
        speech_db=round(speech_level, 1),
        floor_db=round(floor, 1),
        snr_db=round(snr, 1),
        tone=tone_info["tone"],
        tone_db=tone_info["tone_db"],
        pitch_hz=tone_info["pitch_hz"],
        room_tone=room_tone_ok,
        room_tone_spread_db=round(spread, 1),
        room_tone_clicks=clicks,
        clipped=clipped_runs(audio),
        dc=round(float(np.mean(audio)), 5) if len(audio) else 0.0,
        tones_hz=tones(room, sr) if len(room) else [],
        bursts=isolated_bursts(levels, floor),
        overflows=overflows,
    )
    block, warn = [], []
    if peak < -60:
        block.append("the mic sent silence (on macOS: allow your terminal app under System Settings > Privacy & Security > Microphone)")
    elif seconds < MIN_SECONDS:
        block.append("very short; did it record?")
    if report["clipped"]:
        block.append(f"clipping ({report['clipped']}x): lower the input volume")
    if overflows:
        block.append(f"audio dropouts ({overflows}x): close other audio apps and retake")
    if spread > ROOM_TONE_SPREAD:
        block.append(f"the background noise wanders by {spread:.0f} dB in the opening silence; cleaning only removes steady noise")
    if not block and not len(speech):
        block.append("no speech found, or the voice is buried in background noise")
    elif not block and snr < SNR_MIN:
        block.append(f"voice only {snr:.0f} dB above the background (need {SNR_MIN}+): too noisy to clean; move closer or quieten the room")
    if not block:
        if peak > PEAK_HIGH:
            warn.append(f"peaks at {peak:.0f} dB are close to clipping; aim for {PEAK_TARGET}")
        elif peak < PEAK_LOW:
            warn.append(f"quiet: peaks at {peak:.0f} dB; aim for {PEAK_TARGET}")
        if not room_tone_ok:
            warn.append("no clear 2 s of silence at the start; stay silent first so the background can be measured")
        if clicks:
            warn.append(f"{clicks} click(s) in the opening silence")
        if report["bursts"]:
            warn.append(f"{report['bursts']} short noise(s) in the pauses (clicks, taps?)")
        if abs(report["dc"]) > 0.005:
            warn.append("DC offset: the mic or interface may be faulty")
        if report["tones_hz"]:
            warn.append(f"steady hum at {', '.join(map(str, report['tones_hz']))} Hz (cleaning removes steady hum)")
        if tone_info["tone"] == "block":
            (block if TONE_ENFORCED else warn).append(f"boomy tone (low-mid {tone_info['tone_db']:+.1f} dB vs presence): {TONE_FIX}")
        elif tone_info["tone"] == "warn":
            warn.append(f"slightly boomy tone (low-mid {tone_info['tone_db']:+.1f} dB vs presence): {TONE_FIX}")
    report["verdict"] = "block" if block else ("ok" if snr >= SNR_CLEAN else "clean")
    report["block"] = block
    report["warn"] = warn
    return report


def check_format(path):
    info = sf.info(str(path))
    problems = []
    if info.channels != 1:
        problems.append(f"{info.channels} channels; record mono")
    if info.samplerate != RATE:
        problems.append(f"{info.samplerate} Hz; record at {RATE} Hz")
    if info.format != "WAV" or info.subtype not in ("PCM_24", "FLOAT"):
        problems.append(f"{info.format} {info.subtype}; save as WAV, 24-bit PCM")
    return problems


VERDICTS = {
    "ok": "OK: clean recording",
    "clean": "OK, will be cleaned: steady background noise that make voice-process removes",
    "block": "BLOCKED",
}


def describe(report):
    tone_part = f" | tone {report['tone']} ({report['tone_db']:+.1f} dB)" if report.get("tone_db") is not None else ""
    lines = [
        f"{report['seconds']:.1f}s | peak {report['peak_db']:.1f} dB | voice {report['speech_db']:.1f} dB | "
        f"background {report['floor_db']:.1f} dB | voice above background {report['snr_db']:.0f} dB{tone_part}",
        VERDICTS[report["verdict"]],
    ]
    lines += [f"  - {b}" for b in report["block"]]
    lines += [f"  note: {w}" for w in report["warn"]]
    return "\n".join(lines)


def check_file(path, overflows=0):
    problems = check_format(path)
    audio, sr = sf.read(str(path), dtype="float32", always_2d=False)
    report = analyse(audio, sr, overflows)
    if problems:
        report["block"] = [f"format: {p}" for p in problems] + report["block"]
        report["verdict"] = "block"
    return report


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "--check-manifest":
        validate_training_manifest(sys.argv[2])
        return 0
    report = check_file(sys.argv[1])
    print(json.dumps(report, indent=2) if "--json" in sys.argv else describe(report))
    return 1 if report["verdict"] == "block" else 0


if __name__ == "__main__":
    sys.exit(main())
