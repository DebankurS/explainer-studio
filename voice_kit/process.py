import csv
import difflib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent
SESSIONS = ROOT / "sessions"
CLEANED = ROOT / "cleaned"
CLIPS = ROOT / "clips"
DEEP_FILTER = ROOT / "tools" / "deep-filter"
WHISPER_MODEL = ROOT / "models" / "ggml-large-v3-turbo.bin"
MATCH_THRESHOLD = 0.6


def load_script(path):
    parts = {}
    part = None
    for line in path.read_text().splitlines():
        m = re.match(r"^## Part (\d+)", line)
        if m:
            part = int(m.group(1))
            continue
        m = re.match(r"^(\d+)\.\s+(.*)$", line)
        if m and part:
            parts.setdefault(part, []).append((int(m.group(1)), m.group(2).strip()))
    return parts


ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
SCALES = [(10**9, "billion"), (10**6, "million"), (1000, "thousand")]


def number_words(n):
    if n < 20:
        return [ONES[n]]
    if n < 100:
        return [TENS[n // 10]] + (number_words(n % 10) if n % 10 else [])
    if n < 1000:
        rest = n % 100
        return [ONES[n // 100], "hundred"] + (["and"] + number_words(rest) if rest else [])
    for size, name in SCALES:
        if n >= size:
            rest = n % size
            return number_words(n // size) + [name] + (number_words(rest) if rest else [])
    return [str(n)]


def norm_words(text):
    text = text.lower().replace("’", "'")
    text = re.sub(r"(?<=\d),(?=\d{3})", "", text)
    text = re.sub(r"[^a-z0-9' -]+", " ", text).replace("-", " ")
    out = []
    for w in text.split():
        w = w.strip("'")
        if not w:
            continue
        out.extend(number_words(int(w)) if w.isdigit() else [w])
    return out


def similarity(a_words, b_words):
    return difflib.SequenceMatcher(None, "".join(a_words), "".join(b_words), autojunk=False).ratio()


def denoise(src, dst):
    if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        f32 = Path(tmp) / src.name
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-c:a", "pcm_f32le", str(f32)], check=True)
        subprocess.run([str(DEEP_FILTER), "-o", str(Path(tmp) / "out"), str(f32)], check=True, capture_output=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(Path(tmp) / "out" / src.name), "-c:a", "pcm_s24le", str(dst)], check=True)


def transcribe_words(wav):
    with tempfile.TemporaryDirectory() as tmp:
        w16 = Path(tmp) / "a.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-ar", "16000", "-ac", "1", str(w16)], check=True)
        base = Path(tmp) / "out"
        subprocess.run(
            ["whisper-cli", "-m", str(WHISPER_MODEL), "-f", str(w16), "-l", "en", "-ml", "1", "-sow", "-oj", "-of", str(base)],
            check=True,
            capture_output=True,
        )
        data = json.loads((base.with_suffix(".json")).read_text())
    words = []
    for seg in data["transcription"]:
        for w in norm_words(seg["text"]):
            words.append({"w": w, "t0": seg["offsets"]["from"] / 1000, "t1": seg["offsets"]["to"] / 1000})
    return words


def transcribe_segments(wav):
    with tempfile.TemporaryDirectory() as tmp:
        w16 = Path(tmp) / "a.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-ar", "16000", "-ac", "1", str(w16)], check=True)
        base = Path(tmp) / "out"
        subprocess.run(
            ["whisper-cli", "-m", str(WHISPER_MODEL), "-f", str(w16), "-l", "en", "-oj", "-of", str(base)],
            check=True,
            capture_output=True,
        )
        data = json.loads(base.with_suffix(".json").read_text())
    return [
        {"text": s["text"].strip(), "t0": s["offsets"]["from"] / 1000, "t1": s["offsets"]["to"] / 1000}
        for s in data["transcription"]
        if s["text"].strip()
    ]


def snap_quiet(audio, sr, t, direction, window=0.35):
    hop = int(0.01 * sr)
    lo = max(0, int((t - window) * sr)) if direction < 0 else int(t * sr)
    hi = int(t * sr) if direction < 0 else min(len(audio), int((t + window) * sr))
    if hi - lo < 2 * hop:
        return t
    energies = [np.mean(audio[i : i + hop] ** 2) for i in range(lo, hi - hop, hop)]
    return (lo + int(np.argmin(energies)) * hop) / sr


def find_takes(sentence_words, words):
    n = len(sentence_words)
    best = []
    for start in range(len(words)):
        for length in range(max(1, n - 4), n + 6):
            end = start + length
            if end > len(words):
                break
            cand = [w["w"] for w in words[start:end]]
            score = similarity(sentence_words, cand)
            if score >= MATCH_THRESHOLD:
                best.append((score, start, end))
    best.sort(key=lambda b: (-b[0], -b[1]))
    takes = []
    for score, s, e in best:
        if all(e <= ts or s >= te for _, ts, te in takes):
            takes.append((score, s, e))
    return takes


def trim_clip(audio, sr, t0, t1):
    pad0, pad1 = int(0.30 * sr), int(0.8 * sr)
    a = max(0, int(t0 * sr) - pad0)
    b = min(len(audio), int(t1 * sr) + pad1)
    seg = audio[a:b]
    hop = int(0.01 * sr)
    frames = np.array([np.sqrt(np.mean(seg[i : i + hop] ** 2) + 1e-12) for i in range(0, max(1, len(seg) - hop), hop)])
    db = 20 * np.log10(frames)
    floor = np.percentile(db, 10)
    active = np.where(db > floor + 18)[0]
    if len(active) == 0:
        return seg
    s = max(0, active[0] * hop - int(0.08 * sr))
    e = min(len(seg), active[-1] * hop + hop + int(0.5 * sr))
    return seg[s:e]


def clip_prefix(session):
    return "" if session.name.startswith("01") else session.name.split("_")[0] + "_"


def process_session(session):
    prefix = clip_prefix(session)
    rows = []
    script = session / "script.md"
    for part, sentences in sorted(load_script(script).items()) if script.exists() else []:
        src = session / f"part{part}.wav"
        if not src.exists():
            print(f"{session.name}/part{part}.wav: not recorded yet")
            continue
        dst = CLEANED / session.name / src.name
        denoise(src, dst)
        audio, sr = sf.read(dst)
        words = transcribe_words(dst)
        for num, text in sentences:
            takes = find_takes(norm_words(text), words)
            if not takes:
                rows.append(
                    dict(
                        id=f"{prefix}s{num:02d}",
                        session=session.name,
                        status="MISSING",
                        score=0,
                        takes=0,
                        duration=0,
                        file="",
                        text=text,
                        heard="",
                    )
                )
                continue
            score, s, e = takes[0]
            heard = " ".join(w["w"] for w in words[s:e])
            clip = trim_clip(audio, sr, words[s]["t0"], words[e - 1]["t1"])
            name = f"{prefix}s{num:02d}.wav"
            sf.write(CLIPS / name, clip, sr, subtype="PCM_24")
            rows.append(
                dict(
                    id=name[:-4],
                    session=session.name,
                    status="OK" if score >= 0.95 else "CHECK",
                    score=round(score, 3),
                    takes=len(takes),
                    duration=round(len(clip) / sr, 2),
                    file=name,
                    text=text,
                    heard=heard,
                )
            )
    for free in sorted(f for f in session.glob("freetalk*.wav") if not f.stem.endswith(".prev")):
        dst = CLEANED / session.name / free.name
        denoise(free, dst)
        audio, sr = sf.read(dst)
        tag = free.stem.removeprefix("freetalk").strip("_")
        for k, seg in enumerate(transcribe_segments(dst), 1):
            t0, t1 = snap_quiet(audio, sr, seg["t0"], -1), snap_quiet(audio, sr, seg["t1"], 1)
            if not 2.0 <= t1 - t0 <= 12.0:
                continue
            name = f"{prefix}f{tag}{k:02d}.wav"
            sf.write(CLIPS / name, audio[int(t0 * sr) : int(t1 * sr)], sr, subtype="PCM_24")
            rows.append(
                dict(
                    id=name[:-4],
                    session=session.name,
                    status="FREE",
                    score=1.0,
                    takes=1,
                    duration=round(t1 - t0, 2),
                    file=name,
                    text=seg["text"],
                    heard=seg["text"],
                )
            )
    return rows


def main():
    CLIPS.mkdir(exist_ok=True)
    rows = []
    for session in sorted(p for p in SESSIONS.iterdir() if p.is_dir()):
        rows += process_session(session)
    with open(CLIPS / "manifest.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    for r in rows:
        print(f"{r['id']:<10} {r['status']:<7} score={r['score']:<5} takes={r['takes']} dur={r['duration']:>5}s  {r['text'][:55]}")
        if r["status"] not in ("OK", "FREE"):
            print(f"           heard: {r['heard']}")
    total = sum(float(r["duration"]) for r in rows)
    print(f"\n{len(rows)} clips, {total / 60:.1f} minutes, from {len({r['session'] for r in rows})} session(s)")


if __name__ == "__main__":
    sys.exit(main())
