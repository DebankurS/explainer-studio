import difflib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

DTW_PRESET = "large.v3.turbo"
WHISPER_MODEL = Path(
    os.environ.get("EXPLAINER_WHISPER_MODEL") or Path(__file__).resolve().parents[1] / "voice_kit" / "models" / "ggml-large-v3-turbo.bin"
)


def norm(token):
    return re.sub(r"[^a-z0-9]+", "", token.lower().replace("’", "'"))


def words_path(wav):
    wav = Path(wav)
    return wav.with_name(wav.stem + ".words.json")


def whisper_available():
    return shutil.which("whisper-cli") is not None and shutil.which("ffmpeg") is not None and WHISPER_MODEL.exists()


def speech_onset(wav, floor_db=-50.0, hop=0.01):
    audio, sr = sf.read(str(wav), dtype="float32", always_2d=True)
    mono = audio.mean(axis=1)
    n = max(1, int(sr * hop))
    frames = len(mono) // n
    if frames == 0:
        return 0.0
    rms = np.sqrt(np.mean(mono[: frames * n].reshape(frames, n) ** 2, axis=1))
    loud = np.nonzero(20 * np.log10(rms + 1e-9) > floor_db)[0]
    return float(loud[0] * hop) if len(loud) else 0.0


def whisper_path(wav):
    wav = Path(wav)
    return wav.with_name(wav.stem + ".whisper.json")


def whisper_call(wavs, saved):
    outs = [Path(f"{wav}.json") for wav in wavs]
    for out in outs:
        out.unlink(missing_ok=True)
    cmd = ["whisper-cli", "-m", str(WHISPER_MODEL), *(a for wav in wavs for a in ("-f", str(wav)))]
    cmd += ["-l", "en", "-nf", "-ojf", "-np", "-nfa", "-dtw", DTW_PRESET]
    log = []
    with subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True) as proc:
        for line in proc.stderr:
            log = [*log[-19:], line]
            if "output_json: saving output to" in line:
                saved()
    results = []
    for out in outs:
        try:
            results.append(json.loads(out.read_text()))
        except (OSError, ValueError):
            results.append(None)
        out.unlink(missing_ok=True)
    return results, proc.returncode, cmd, "".join(log)


def run_whisper(wavs, progress=None):
    wavs = [Path(w) for w in wavs]
    missing = [str(w) for w in wavs if not w.is_file()]
    if missing:
        raise FileNotFoundError(f"no audio to transcribe: {', '.join(missing)}")
    done = 0

    def report(count):
        nonlocal done
        done = max(done, min(count, len(wavs)))
        if progress:
            progress(done, len(wavs))

    results = whisper_call(wavs, lambda: report(done + 1))[0] if wavs else []
    for i, wav in enumerate(wavs):
        if results[i] is None:
            (results[i],), code, cmd, log = whisper_call([wav], lambda: None)
            if results[i] is None or code:
                raise subprocess.CalledProcessError(code or 1, cmd, stderr=log)
            report(sum(r is not None for r in results))
    return results


def parse_words(data):
    words = []
    for seg in data["transcription"]:
        for tok in seg.get("tokens", []):
            text, end = tok["text"], tok.get("t_dtw", -1) / 100
            if text.startswith("[_") or end < 0:
                continue
            if text.startswith(" ") or not words or not norm(text):
                if norm(text) or not words:
                    words.append([text.strip(), end])
                    continue
            words[-1][0] += text.strip()
            words[-1][1] = end
    return [(w, end) for w, end in words if norm(w)]


def parse_text(data):
    return " ".join(" ".join(seg["text"].split()) for seg in data["transcription"] if seg["text"].strip())


def heard_words(data, wav):
    heard, start = [], speech_onset(wav)
    for w, end in parse_words(data):
        end = max(end, start)
        heard.append((w, start, end))
        start = end
    return heard


def transcribe(wav):
    return heard_words(run_whisper([wav])[0], wav)


def transcribe_to_cache(wavs, progress=None):
    wavs = [Path(w) for w in wavs]
    results = run_whisper(wavs, progress)
    for wav, data in zip(wavs, results):
        whisper_path(wav).write_text(json.dumps(data, ensure_ascii=False))
        words_path(wav).unlink(missing_ok=True)
    return results


def cached_whisper(wav):
    path = whisper_path(wav)
    if path.exists():
        return json.loads(path.read_text())
    return transcribe_to_cache([wav])[0]


def transcribe_new(items, raw_dir, voice_dir, progress=None):
    wavs = [Path(voice_dir) / f"{item['key']}.wav" for item in items]
    for wav in wavs:
        shutil.copyfile(Path(raw_dir) / wav.name, wav)
    transcribe_to_cache(wavs, progress)


def spread(tokens, start, end):
    weights = [max(1, len(norm(t))) for t in tokens]
    total, t, out = sum(weights), start, []
    for token, w in zip(tokens, weights):
        step = (end - start) * w / total
        out.append({"text": token, "start": round(t, 3), "end": round(t + step, 3)})
        t += step
    return out


def align(text, heard, duration):
    tokens = text.split()
    if not heard:
        return spread(tokens, 0.0, duration)
    a, b = [norm(t) for t in tokens], [norm(w) for w, _, _ in heard]
    times = [None] * len(tokens)
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal" or (tag == "replace" and i2 - i1 == j2 - j1):
            for k in range(i2 - i1):
                times[i1 + k] = heard[j1 + k][1:]
        elif tag == "replace":
            for k, w in enumerate(spread(tokens[i1:i2], heard[j1][1], heard[j2 - 1][2])):
                times[i1 + k] = (w["start"], w["end"])
    out, i = [], 0
    while i < len(tokens):
        if times[i] is not None:
            out.append({"text": tokens[i], "start": round(times[i][0], 3), "end": round(times[i][1], 3)})
            i += 1
            continue
        j = i
        while j < len(tokens) and times[j] is None:
            j += 1
        lo = out[-1]["end"] if out else 0.0
        hi = times[j][0] if j < len(tokens) else duration
        out += spread(tokens[i:j], lo, max(lo, hi))
        i = j
    return out


def load_words(wav):
    path = words_path(wav)
    return json.loads(path.read_text()) if path.exists() else None


def ensure_words(wav, text, duration):
    cached = load_words(wav)
    if cached is not None:
        return cached
    words = align(text, heard_words(cached_whisper(wav), wav), duration)
    words_path(wav).write_text(json.dumps(words, indent=1, ensure_ascii=False))
    return words


def estimate_words(text, duration):
    return spread(text.split(), 0.0, duration)
