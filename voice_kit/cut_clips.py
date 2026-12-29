import functools
import itertools

import numpy as np
import soundfile as sf
from clip_store import COLUMNS
from script_text import norm_words, similarity
from take_check import TONE_ENFORCED, measure_tone

from explainer.line_match import matches
from explainer.voice import names_in
from explainer.words import heard_words, parse_text, run_whisper

MATCH_THRESHOLD = 0.6


def clip_prefix(session):
    return "" if session.name.startswith("01") else session.name.split("_")[0] + "_"


def clip_matches(expected, heard):
    return matches(expected, heard, names_in(expected))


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


def level_db(frames):
    return 10 * np.log10(np.mean(frames**2, axis=1) + 1e-12)


def longest_run(flags):
    best, start = None, None
    for i, flag in enumerate([*flags, False]):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            if best is None or i - start > best[1] - best[0]:
                best = (start, i)
            start = None
    return best


def quiet_gap(audio, sr, lo, hi):
    hop = int(0.01 * sr)
    a, b = max(0, int(lo * sr)), min(len(audio), int(hi * sr))
    if b - a < 3 * hop:
        return (lo + hi) / 2
    n = (b - a) // hop
    db = level_db(audio[a : a + n * hop].reshape(n, hop))
    start, end = longest_run(db < db.min() + 20)
    return (a + (start + end) / 2 * hop) / sr


def find_takes(sentence_words, words):
    n = len(sentence_words)
    found = []
    for start in range(len(words)):
        for end in range(start + max(1, n - 4), min(start + n + 5, len(words)) + 1):
            score = similarity(sentence_words, [w["w"] for w in words[start:end]])
            if score >= MATCH_THRESHOLD:
                found.append((score, start, end))
    found.sort(key=lambda take: (-take[0], -take[1]))
    takes = []
    for score, start, end in found:
        if all(end <= other_start or start >= other_end for _, other_start, other_end in takes):
            takes.append((score, start, end))
    return takes


def cut_take(audio, sr, words, s, e):
    duration = len(audio) / sr
    prev_end = words[s - 1]["t1"] if s > 0 else 0.0
    next_start = words[e]["t0"] if e < len(words) else duration
    t0, t1 = words[s]["t0"], words[e - 1]["t1"]
    left = quiet_gap(audio, sr, min(prev_end, t0) - 0.5, max(prev_end, t0) + 0.3)
    right = quiet_gap(audio, sr, min(t1, next_start) - 0.3, max(t1, next_start) + 0.5)
    return trim_quiet_ends(cut_span(audio, sr, max(0.0, left), min(duration, right)), sr)


def trim_quiet_ends(clip, sr):
    hop = int(0.01 * sr)
    levels = np.array([np.sqrt(np.mean(clip[i : i + hop] ** 2) + 1e-12) for i in range(0, max(1, len(clip) - hop), hop)])
    db = 20 * np.log10(levels)
    active = np.where(db > np.percentile(db, 10) + 18)[0]
    if len(active) == 0:
        return clip
    start = max(0, active[0] * hop - int(0.08 * sr))
    end = min(len(clip), active[-1] * hop + hop + int(0.5 * sr))
    return clip[start:end]


def cut_span(audio, sr, t0, t1):
    return audio[int(t0 * sr) : int(t1 * sr)]


def scripted_jobs(session, recording, sentences, heard):
    words = script_words(heard)
    for num, text in sentences:
        takes = find_takes(norm_words(text), words)
        yield dict(
            id=f"{clip_prefix(session)}s{num:02d}",
            text=text,
            recording=recording,
            takes=[(round(score, 3), functools.partial(cut_take, words=words, s=s, e=e)) for score, s, e in takes],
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
            status="FREE",
            duration=round(t1 - t0, 2),
        )


def find_jobs(session, recordings):
    jobs = []
    for (recording, sentences), data in zip(recordings, run_whisper([recording for recording, _ in recordings])):
        audio, sr = sf.read(recording)
        heard = heard_words(data, recording)
        if sentences is None:
            jobs += free_jobs(session, recording, audio, sr, heard)
        else:
            jobs += scripted_jobs(session, recording, sentences, heard)
    return jobs


def write_take(job, attempt, audio, sr, path):
    job["score"], cut = job["takes"][attempt]
    clip = cut(audio, sr)
    job["clip"] = path
    sf.write(path, clip, sr, subtype="PCM_24")
    job["seconds"] = round(len(clip) / sr, 2)
    job["tone"] = measure_tone(clip, sr)


def verify_takes(jobs, folder):
    for attempt in itertools.count():
        pending = [(i, job) for i, job in enumerate(jobs) if len(job["takes"]) > attempt and not job.get("matched")]
        if not pending:
            return
        for recording, group in itertools.groupby(pending, key=lambda item: item[1]["recording"]):
            audio, sr = sf.read(recording)
            for i, job in group:
                write_take(job, attempt, audio, sr, folder / f"{i:04d}_{attempt}.wav")
        for (_, job), data in zip(pending, run_whisper([job["clip"] for _, job in pending])):
            job["heard"] = parse_text(data)
            job["matched"] = clip_matches(job["text"], job["heard"])


def job_row(session, job):
    row = dict.fromkeys(COLUMNS) | dict(id=job["id"], session=session.name, takes=len(job["takes"]), text=job["text"])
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


def make_clips(session, recordings, folder):
    jobs = find_jobs(session, recordings)
    verify_takes(jobs, folder)
    rows = [job_row(session, job) for job in jobs]
    return rows, {row["file"]: job["clip"] for job, row in zip(jobs, rows) if row["file"]}
