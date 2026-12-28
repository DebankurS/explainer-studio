import argparse
import csv
import difflib
import functools
import hashlib
import io
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import downloads
import numpy as np
import soundfile as sf
import take_check
from take_check import TONE_ENFORCED, measure_tone

import explainer.words
from explainer.words import WHISPER_MODEL, heard_words, parse_text, run_whisper

ROOT = Path(__file__).resolve().parent
SESSIONS = ROOT / "sessions"
CLEANED = ROOT / "cleaned"
CLIPS = ROOT / "clips"
DEEP_FILTER = ROOT / "tools" / "deep-filter"
SOURCES = [Path(__file__), Path(take_check.__file__), Path(explainer.words.__file__)]
DENOISE_ATTEMPTS = 3
MATCH_THRESHOLD = 0.6
COLUMNS = ["id", "session", "status", "score", "takes", "duration", "tone", "tone_db", "file", "text", "heard"]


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


def source_record(cleaned):
    return cleaned.with_name(f"{cleaned.stem}.source.json")


def made_from(cleaned, recording):
    try:
        return json.loads(source_record(cleaned).read_text(encoding="utf-8")) == {"recording": recording, "cleaned": file_stat(cleaned)}
    except (OSError, ValueError):
        return False


def run_deep_filter(src, out):
    command = [str(DEEP_FILTER), "-D", "-o", str(out), str(src)]
    try:
        subprocess.run(command, check=True, capture_output=True)
    except FileNotFoundError:
        downloads.get("deep-filter", ROOT)
        subprocess.run(command, check=True, capture_output=True)


def denoise_once(src, partial):
    with tempfile.TemporaryDirectory() as tmp:
        f32 = Path(tmp) / src.name
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-c:a", "pcm_f32le", str(f32)], check=True)
        run_deep_filter(f32, Path(tmp) / "out")
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", str(Path(tmp) / "out" / src.name), "-c:a", "pcm_s24le", str(partial)], check=True
        )


def deep_filter_failure(error):
    printed = error.stderr.decode(errors="replace").strip()
    if printed:
        return f"deep-filter exited with code {error.returncode}: {printed}"
    return f"deep-filter printed nothing and exited with code {error.returncode}"


def denoise(src, dst):
    if dst.exists() and made_from(dst, file_stat(src)):
        return
    partial = dst.with_name(f"{dst.stem}.partial.wav")
    dst.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(DENOISE_ATTEMPTS):
        recording = file_stat(src)
        try:
            denoise_once(src, partial)
        except subprocess.CalledProcessError as e:
            partial.unlink(missing_ok=True)
            if file_stat(src) != recording:
                continue
            if e.cmd[0] != str(DEEP_FILTER):
                raise
            raise SystemExit(f"{src.parent.name}/{src.name}: couldn't be denoised: {deep_filter_failure(e)}") from e
        if file_stat(src) == recording:
            os.replace(partial, dst)
            write_atomic(source_record(dst), json.dumps({"recording": recording, "cleaned": file_stat(dst)}))
            return
        partial.unlink()
    raise SystemExit(f"{src.parent.name}/{src.name}: kept changing while it was being denoised")


def script_words(heard):
    words = []
    for text, t0, t1 in heard:
        words.extend({"w": w, "t0": t0, "t1": t1} for w in norm_words(text))
    return words


def free_sentences(heard):
    sentences, current = [], []
    for text, t0, t1 in heard:
        current.append((text, t0, t1))
        if text.rstrip("\"')").endswith((".", "?", "!")):
            sentences.append(current)
            current = []
    if current:
        sentences.append(current)
    return [{"text": " ".join(w[0] for w in words), "t0": words[0][1], "t1": words[-1][2]} for words in sentences]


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


def scripted_parts(session):
    script = session / "script.md"
    parts = sorted(load_script(script).items()) if script.exists() else []
    return [(session / f"part{part}.wav", sentences) for part, sentences in parts]


def file_stat(path):
    try:
        info = path.stat()
    except OSError:
        return None
    return [info.st_size, info.st_mtime_ns]


def code_hash():
    return hashlib.sha256(b"".join(hashlib.sha256(path.read_bytes()).digest() for path in SOURCES)).hexdigest()


def session_key(session, code):
    script = session / "script.md"
    recordings = sorted([*session.glob("part*.wav"), *session.glob("freetalk*.wav")])
    return dict(
        code=code,
        model=WHISPER_MODEL.name,
        script=hashlib.sha256(script.read_bytes()).hexdigest() if script.exists() else None,
        recordings={path.name: file_stat(path) for path in recordings},
    )


def write_atomic(path, text):
    partial = path.with_name(f".{path.name}.partial")
    partial.write_text(text, encoding="utf-8", newline="")
    os.replace(partial, path)


def load_cache(session):
    try:
        cache = json.loads((CLEANED / session.name / "rows.json").read_text(encoding="utf-8"))
        dicts = (cache["key"], cache["key"]["recordings"], cache["cleaned"], cache["clips"])
        files = {row["file"] for row in cache["rows"] if set(row) == set(COLUMNS) and row["file"]}
        complete = all(set(row) == set(COLUMNS) for row in cache["rows"]) and files == set(cache["clips"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return cache if complete and all(isinstance(d, dict) for d in dicts) else None


def clips_match(cache):
    return all(file_stat(CLIPS / name) == stat for name, stat in cache["clips"].items())


def unchanged(session, cache, key):
    return (
        cache["key"] == key
        and all(file_stat(CLEANED / session.name / name) == stat for name, stat in cache["cleaned"].items())
        and all(made_from(CLEANED / session.name / name, file_stat(session / name)) for name in cache["cleaned"])
        and clips_match(cache)
    )


def scripted_jobs(session, recording, sentences, heard):
    words = script_words(heard)
    for num, text in sentences:
        takes = find_takes(norm_words(text), words)
        yield dict(
            id=f"{clip_prefix(session)}s{num:02d}",
            text=text,
            recording=recording,
            takes=[(round(score, 3), functools.partial(trim_clip, words=words, s=s, e=e)) for score, s, e in takes],
            threshold=0.95,
            status="OK",
        )


def free_jobs(session, recording, audio, sr, heard):
    tag = recording.stem.removeprefix("freetalk").strip("_")
    for k, seg in enumerate(free_sentences(heard), 1):
        t0 = quiet_gap(audio, sr, seg["t0"] - 0.2, seg["t0"] + 0.6)
        t1 = quiet_gap(audio, sr, seg["t1"] - 0.2, seg["t1"] + 0.5)
        if not 2.0 <= t1 - t0 <= 12.0:
            continue
        yield dict(
            id=f"{clip_prefix(session)}f{tag}{k:02d}",
            text=seg["text"],
            recording=recording,
            takes=[(1.0, functools.partial(cut_span, t0=t0, t1=t1))],
            threshold=0.9,
            status="FREE",
            duration=round(t1 - t0, 2),
        )


def cut_span(audio, sr, t0, t1):
    return audio[int(t0 * sr) : int(t1 * sr)]


def verify_takes(jobs, folder):
    for index, job in enumerate(jobs):
        job["index"] = index
    for attempt in itertools.count():
        pending = [job for job in jobs if len(job["takes"]) > attempt and not job.get("matched")]
        if not pending:
            return
        for recording, group in itertools.groupby(pending, key=lambda job: job["recording"]):
            audio, sr = sf.read(recording)
            for job in group:
                job["score"], cut = job["takes"][attempt]
                clip = cut(audio, sr)
                job["clip"] = folder / f"{job['index']:04d}_{attempt}.wav"
                sf.write(job["clip"], clip, sr, subtype="PCM_24")
                job["seconds"] = round(len(clip) / sr, 2)
                job["tone"] = measure_tone(clip, sr)
        for job, data in zip(pending, run_whisper([job["clip"] for job in pending])):
            job["heard"] = parse_text(data)
            job["matched"] = clip_matches(job["text"], job["heard"], job["threshold"])


def job_row(session, job):
    row = dict(id=job["id"], session=session.name, takes=len(job["takes"]), text=job["text"])
    if not job["takes"]:
        return row | dict(status="MISSING", score=0, duration=0, tone="", tone_db="", file="", heard="")
    tone, tone_db = job["tone"]["tone"], job["tone"]["tone_db"]
    boomy = TONE_ENFORCED and job["matched"] and tone == "block"
    return row | dict(
        status="TONE" if boomy else (job["status"] if job["matched"] else "CHECK"),
        score=job["score"],
        duration=job.get("duration", job["seconds"]),
        tone=tone,
        tone_db="" if tone_db is None else tone_db,
        file=f"{job['id']}.wav",
        heard=job["heard"],
    )


def write_manifest(rows, columns=COLUMNS):
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    write_atomic(CLIPS / "manifest.csv", out.getvalue())


def read_manifest():
    try:
        with open(CLIPS / "manifest.csv", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            return list(reader), reader.fieldnames or []
    except (FileNotFoundError, UnicodeDecodeError, csv.Error):
        return None


def set_aside_unreadable_manifest():
    path = CLIPS / "manifest.csv"
    if path.exists() and read_manifest() is None:
        aside = path.with_name("manifest.unreadable.csv")
        os.replace(path, aside)
        print(f"warning: couldn't read manifest.csv, so it's now {aside.name} and a new one is being written")


def drop_from_manifest(names):
    set_aside_unreadable_manifest()
    rows, columns = read_manifest() or ([], [])
    kept = [row for row in rows if row.get("file") not in names]
    if len(kept) < len(rows):
        write_manifest(kept, columns)


def cached_rows(session):
    cache = load_cache(session)
    return cache["rows"] if cache and clips_match(cache) else []


def known_rows(sessions):
    rows, columns = read_manifest() or ([], [])
    if "session" not in columns:
        return {session.name: cached_rows(session) for session in sessions}
    return {session.name: [row for row in rows if row["session"] == session.name] for session in sessions}


def manifest_cells(rows):
    return [["" if row.get(column) is None else str(row.get(column)) for column in COLUMNS] for row in rows]


def save_known_rows(known):
    set_aside_unreadable_manifest()
    saved, _ = read_manifest() or ([], [])
    rows = list(itertools.chain.from_iterable(known.values()))
    if manifest_cells(rows) != manifest_cells(row for row in saved if row.get("session") in known):
        write_manifest(rows)


def retire_clip(session, name):
    retired = CLEANED / session.name / "retired"
    retired.mkdir(exist_ok=True)
    path = Path(name)
    names = itertools.chain([name], (f"{path.stem}_{n}{path.suffix}" for n in itertools.count(2)))
    shutil.move(CLIPS / name, next(retired / n for n in names if not (retired / n).exists()))


def replace_clips(session, cache, clips, known):
    old = {name for name, stat in (cache["clips"] if cache else {}).items() if name not in clips and file_stat(CLIPS / name) == stat}
    replaced = old | set(clips)
    for name, rows in known.items():
        known[name] = [row for row in rows if row.get("file") not in replaced]
    drop_from_manifest(replaced)
    for name in sorted(old):
        retire_clip(session, name)
    for name, clip in clips.items():
        shutil.move(clip, CLIPS / name)


def build_session(session, key, cache, known):
    folder = CLEANED / session.name
    parts = [(src, sentences) for src, sentences in scripted_parts(session) if src.exists()]
    parts += [(src, None) for src in sorted(session.glob("freetalk*.wav")) if not src.stem.endswith(".prev")]
    cleaned = [folder / src.name for src, _ in parts]
    for (src, _), dst in zip(parts, cleaned):
        denoise(src, dst)
    takes = folder / ".takes"
    shutil.rmtree(takes, ignore_errors=True)
    takes.mkdir(parents=True)
    try:
        jobs = []
        for (_, sentences), dst, data in zip(parts, cleaned, run_whisper(cleaned)):
            audio, sr = sf.read(dst)
            heard = heard_words(data, dst)
            jobs += free_jobs(session, dst, audio, sr, heard) if sentences is None else scripted_jobs(session, dst, sentences, heard)
        verify_takes(jobs, takes)
        rows = [{column: row[column] for column in COLUMNS} for row in (job_row(session, job) for job in jobs)]
        replace_clips(session, cache, {row["file"]: job["clip"] for job, row in zip(jobs, rows) if row["file"]}, known)
    finally:
        shutil.rmtree(takes, ignore_errors=True)
    result = dict(
        key=key,
        cleaned={dst.name: file_stat(dst) for dst in cleaned},
        clips={row["file"]: file_stat(CLIPS / row["file"]) for row in rows if row["file"]},
        rows=rows,
    )
    write_atomic(folder / "rows.json", json.dumps(result, indent=1, ensure_ascii=False))
    return rows


def warn_shared_prefixes(sessions):
    for prefix, group in itertools.groupby(sorted(sessions, key=clip_prefix), key=clip_prefix):
        names = [session.name for session in group]
        if len(names) > 1:
            print(
                f"warning: {' and '.join(names)} write the same clip names ({prefix}s01.wav, ...), so manifest rows of the earlier one point at the later one's audio; give each session its own number"
            )


def process_sessions(sessions, code, fresh, known):
    rows = []
    for session in sessions:
        for src, _ in scripted_parts(session):
            if not src.exists():
                print(f"{session.name}/{src.name}: not recorded yet")
        key = session_key(session, code)
        cache = load_cache(session)
        if cache and not fresh and unchanged(session, cache, key):
            count = sum(1 for row in cache["rows"] if row["file"])
            clips, them = ("clip", "it") if count == 1 else ("clips", "them")
            print(f"{session.name}: unchanged, {count} {clips} reused (fresh=1 rebuilds {them})")
            known[session.name] = cache["rows"]
        else:
            known[session.name] = build_session(session, key, cache, known)
            save_known_rows(known)
        rows += known[session.name]
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description="Turn recording sessions into verified training clips")
    parser.add_argument("--fresh", action="store_true", help="rebuild every session, even unchanged ones")
    args = parser.parse_args(argv)
    CLIPS.mkdir(exist_ok=True)
    sessions = sorted(p for p in SESSIONS.iterdir() if p.is_dir())
    warn_shared_prefixes(sessions)
    code = code_hash()
    known = known_rows(sessions)
    try:
        rows = process_sessions(sessions, code, args.fresh, known)
    except BaseException:
        save_known_rows(known)
        raise
    if not rows:
        print("no clips found")
        return 0
    write_manifest(rows)
    for r in rows:
        tone_note = f"tone={r['tone']}" + (f"({r['tone_db']:+}dB)" if r["tone_db"] != "" else "") if r["tone"] else ""
        print(
            f"{r['id']:<10} {r['status']:<7} score={r['score']:<5} takes={r['takes']} dur={r['duration']:>5}s  {tone_note:<17} {r['text'][:55]}"
        )
        if r["status"] not in ("OK", "FREE") and r["status"] != "TONE":
            print(f"           heard: {r['heard']}")
    made = sum(1 for r in rows if r["file"])
    usable = [r for r in rows if r["status"] in ("OK", "FREE")]
    tone_failed = sum(1 for r in rows if r["tone"] == "block")
    total = sum(float(r["duration"]) for r in usable)
    print(
        f"\n{len(usable)} of {made} clips verified for training, {total / 60:.1f} minutes, "
        f"from {len({r['session'] for r in rows})} session(s); {tone_failed} sound boomy"
        + ("" if TONE_ENFORCED else " (reported only; the tone check doesn't exclude clips until it's calibrated on real recordings)")
    )


if __name__ == "__main__":
    sys.exit(main())
