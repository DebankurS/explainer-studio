import csv
import difflib
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf
from take_check import TONE_ENFORCED, measure_tone

from explainer.words import WHISPER_MODEL
from explainer.words import transcribe as transcribe_timed

ROOT = Path(__file__).resolve().parent
SESSIONS = ROOT / "sessions"
CLEANED = ROOT / "cleaned"
CLIPS = ROOT / "clips"
DEEP_FILTER = ROOT / "tools" / "deep-filter"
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


ORDINALS = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}
ABBREVIATIONS = {"dr": "doctor", "prof": "professor", "mr": "mister", "vs": "versus", "oh": "zero"}
SPELLINGS = {"meter": "metre", "meters": "metres", "kilometer": "kilometre", "kilometers": "kilometres"}
SPOKEN_FORMS = [
    (r"\$(\d+)\.(\d\d)\b", r"\1 dollars and \2 cents"),
    (r"\$(\d+)", r"\1 dollars"),
    (r"(\d)\s*%", r"\1 percent"),
    (r"\b(\d{1,2}):(\d{2})\b", r"\1 \2"),
    (r"\b(\d+):(\d+)\b", r"\1 to \2"),
    (r"(?<![\w.])-(?=\d)", "minus "),
    (r"\+", " plus "),
    (r"(\d)\s*km\b", r"\1 kilometres"),
    (r"(\d)\s*m\b", r"\1 metres"),
]


def ordinal_words(n):
    words = number_words(n)
    last = words[-1]
    words[-1] = ORDINALS.get(last) or (last[:-1] + "ieth" if last.endswith("y") else last + "th")
    return words


def year_words(n):
    century, rest = divmod(n, 100)
    return number_words(century) + (["zero"] if rest < 10 else []) + number_words(rest)


def is_year(n):
    return 1100 <= n <= 2099 and n % 100 and not 2000 <= n <= 2009


def norm_words(text):
    text = text.lower().replace("’", "'")
    text = re.sub(r"(?<=\d),(?=\d{3})", "", text)
    for pattern, spoken in SPOKEN_FORMS:
        text = re.sub(pattern, spoken, text)
    text = re.sub(r"(\d+)\.(\d+)", lambda m: m.group(1) + " point " + " ".join(m.group(2)), text)
    text = re.sub(r"[^a-z0-9' -]+", " ", text).replace("-", " ")
    out = []
    for w in text.split():
        w = w.strip("'")
        if not w:
            continue
        ordinal = re.fullmatch(r"(\d+)(st|nd|rd|th)", w)
        if ordinal:
            out.extend(ordinal_words(int(ordinal.group(1))))
        elif w.isdigit():
            n = int(w)
            out.extend(year_words(n) if len(w) == 4 and is_year(n) else number_words(n))
        else:
            out.append(SPELLINGS.get(ABBREVIATIONS.get(w, w), ABBREVIATIONS.get(w, w)))
    return out


def similarity(a_words, b_words):
    return difflib.SequenceMatcher(None, "".join(a_words), "".join(b_words), autojunk=False).ratio()


FUNCTION_WORDS = {"the", "of", "and", "a", "an"}
NUMBER_WORDS = set(ONES) | set(TENS[2:]) | {"hundred", "thousand", "million", "billion", "point", "minus", "percent"}


def clip_words(text):
    return [w for w in norm_words(text) if w not in FUNCTION_WORDS]


def readings(text):
    digit_by_digit = re.sub(r"\d{3,}", lambda m: " ".join(m.group(0)), text)
    return {tuple(clip_words(text)), tuple(clip_words(digit_by_digit))}


def clip_matches(expected, heard, threshold=0.95):
    want = clip_words(expected)
    for got in readings(heard):
        got = list(got)
        if got == want:
            return True
        if not got or not want or got[0] != want[0] or got[-1] != want[-1]:
            continue
        numbers_equal = sorted(w for w in got if w in NUMBER_WORDS) == sorted(w for w in want if w in NUMBER_WORDS)
        if numbers_equal and similarity(want, got) >= threshold:
            return True
    return False


def denoise(src, dst):
    if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        f32 = Path(tmp) / src.name
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-c:a", "pcm_f32le", str(f32)], check=True)
        subprocess.run([str(DEEP_FILTER), "-D", "-o", str(Path(tmp) / "out"), str(f32)], check=True, capture_output=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(Path(tmp) / "out" / src.name), "-c:a", "pcm_s24le", str(dst)], check=True)


def transcribe_words(wav):
    words = []
    for text, t0, t1 in transcribe_timed(wav):
        words.extend({"w": w, "t0": t0, "t1": t1} for w in norm_words(text))
    return words


def free_sentences(wav):
    sentences, current = [], []
    for text, t0, t1 in transcribe_timed(wav):
        current.append((text, t0, t1))
        if text.rstrip("\"')").endswith((".", "?", "!")):
            sentences.append(current)
            current = []
    if current:
        sentences.append(current)
    return [{"text": " ".join(w[0] for w in words), "t0": words[0][1], "t1": words[-1][2]} for words in sentences]


def transcribe_text(wav):
    with tempfile.TemporaryDirectory() as tmp:
        w16 = Path(tmp) / "a.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-ar", "16000", "-ac", "1", str(w16)], check=True)
        out = subprocess.run(
            ["whisper-cli", "-m", str(WHISPER_MODEL), "-f", str(w16), "-l", "en", "-nf", "-nt", "-np"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    return " ".join(out.split())


def quiet_gap(audio, sr, lo, hi):
    hop = int(0.01 * sr)
    a, b = max(0, int(lo * sr)), min(len(audio), int(hi * sr))
    if b - a < 3 * hop:
        return (lo + hi) / 2
    seg = audio[a:b]
    n = len(seg) // hop
    db = 10 * np.log10(np.mean(seg[: n * hop].reshape(n, hop) ** 2, axis=1) + 1e-12)
    quiet = db < db.min() + 20
    best, run_start, best_run = (int(np.argmin(db)), int(np.argmin(db)) + 1), None, 0
    for i, q in enumerate(np.append(quiet, False)):
        if q and run_start is None:
            run_start = i
        elif not q and run_start is not None:
            if i - run_start > best_run:
                best, best_run = (run_start, i), i - run_start
            run_start = None
    return (a + (best[0] + best[1]) / 2 * hop) / sr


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


def trim_clip(audio, sr, words, s, e):
    duration = len(audio) / sr
    prev_end = words[s - 1]["t1"] if s > 0 else 0.0
    next_start = words[e]["t0"] if e < len(words) else duration
    t0, t1 = words[s]["t0"], words[e - 1]["t1"]
    left = quiet_gap(audio, sr, min(prev_end, t0) - 0.5, max(prev_end, t0) + 0.3)
    right = quiet_gap(audio, sr, min(t1, next_start) - 0.3, max(t1, next_start) + 0.5)
    seg = audio[int(max(0.0, left) * sr) : int(min(duration, right) * sr)]
    hop = int(0.01 * sr)
    frames = np.array([np.sqrt(np.mean(seg[i : i + hop] ** 2) + 1e-12) for i in range(0, max(1, len(seg) - hop), hop)])
    db = 20 * np.log10(frames)
    floor = np.percentile(db, 10)
    active = np.where(db > floor + 18)[0]
    if len(active) == 0:
        return seg
    a = max(0, active[0] * hop - int(0.08 * sr))
    b = min(len(seg), active[-1] * hop + hop + int(0.5 * sr))
    return seg[a:b]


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
                        tone="",
                        tone_db="",
                        file="",
                        text=text,
                        heard="",
                    )
                )
                continue
            name = f"{prefix}s{num:02d}.wav"
            for take in takes:
                score, s, e = take
                clip = trim_clip(audio, sr, words, s, e)
                sf.write(CLIPS / name, clip, sr, subtype="PCM_24")
                heard = transcribe_text(CLIPS / name)
                if clip_matches(text, heard):
                    break
            tone_info = measure_tone(clip, sr)
            words_ok = clip_matches(text, heard)
            status = "TONE" if TONE_ENFORCED and words_ok and tone_info["tone"] == "block" else ("OK" if words_ok else "CHECK")
            rows.append(
                dict(
                    id=name[:-4],
                    session=session.name,
                    status=status,
                    score=round(score, 3),
                    takes=len(takes),
                    duration=round(len(clip) / sr, 2),
                    tone=tone_info["tone"],
                    tone_db="" if tone_info["tone_db"] is None else tone_info["tone_db"],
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
        for k, seg in enumerate(free_sentences(dst), 1):
            t0 = quiet_gap(audio, sr, seg["t0"] - 0.2, seg["t0"] + 0.6)
            t1 = quiet_gap(audio, sr, seg["t1"] - 0.2, seg["t1"] + 0.5)
            if not 2.0 <= t1 - t0 <= 12.0:
                continue
            name = f"{prefix}f{tag}{k:02d}.wav"
            clip = audio[int(t0 * sr) : int(t1 * sr)]
            sf.write(CLIPS / name, clip, sr, subtype="PCM_24")
            heard = transcribe_text(CLIPS / name)
            tone_info = measure_tone(clip, sr)
            words_ok = clip_matches(seg["text"], heard, threshold=0.9)
            status = "TONE" if TONE_ENFORCED and words_ok and tone_info["tone"] == "block" else ("FREE" if words_ok else "CHECK")
            rows.append(
                dict(
                    id=name[:-4],
                    session=session.name,
                    status=status,
                    score=1.0,
                    takes=1,
                    duration=round(t1 - t0, 2),
                    tone=tone_info["tone"],
                    tone_db="" if tone_info["tone_db"] is None else tone_info["tone_db"],
                    file=name,
                    text=seg["text"],
                    heard=heard,
                )
            )
    return rows


def main():
    CLIPS.mkdir(exist_ok=True)
    rows = []
    for session in sorted(p for p in SESSIONS.iterdir() if p.is_dir()):
        rows += process_session(session)
    if not rows:
        print("no clips found")
        return 0
    with open(CLIPS / "manifest.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    for r in rows:
        tone_note = f"tone={r['tone']}" + (f"({r['tone_db']:+}dB)" if r["tone_db"] != "" else "") if r["tone"] else ""
        print(
            f"{r['id']:<10} {r['status']:<7} score={r['score']:<5} takes={r['takes']} dur={r['duration']:>5}s  {tone_note:<17} {r['text'][:55]}"
        )
        if r["status"] not in ("OK", "FREE") and r["status"] != "TONE":
            print(f"           heard: {r['heard']}")
    usable = [r for r in rows if r["status"] in ("OK", "FREE")]
    tone_failed = sum(1 for r in rows if r["tone"] == "block")
    total = sum(float(r["duration"]) for r in usable)
    print(
        f"\n{len(usable)} of {len(rows)} clips verified for training, {total / 60:.1f} minutes, "
        f"from {len({r['session'] for r in rows})} session(s); {tone_failed} sound boomy"
        + ("" if TONE_ENFORCED else " (reported only; the tone check doesn't exclude clips until it's calibrated on real recordings)")
    )


if __name__ == "__main__":
    sys.exit(main())
