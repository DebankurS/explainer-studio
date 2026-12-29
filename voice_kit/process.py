import argparse
import hashlib
import itertools
import re
import shutil
import sys
from pathlib import Path

import clip_store
from clip_store import (
    cleaned_folder,
    clips_match,
    file_stat,
    known_rows,
    load_results,
    replace_clips,
    save_known_rows,
    save_results,
    write_manifest,
)
from cut_clips import clip_prefix, make_clips
from denoiser import denoise, made_from
from take_check import TONE_ENFORCED

import explainer
from explainer.voice import names_in
from explainer.words import WHISPER_MODEL

ROOT = Path(__file__).resolve().parent
SESSIONS = ROOT / "sessions"
SOURCES = [
    *(ROOT / f"{name}.py" for name in ("process", "clip_store", "cut_clips", "denoiser", "script_text", "take_check")),
    *(Path(explainer.__file__).with_name(f"{name}.py") for name in ("words", "line_match", "line_tokens", "sounds", "spoken_numbers")),
]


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


def scripted_parts(session):
    script = session / "script.md"
    parts = sorted(load_script(script).items()) if script.exists() else []
    return [(session / f"part{part}.wav", sentences) for part, sentences in parts]


def recorded_parts(session):
    scripted = [(src, sentences) for src, sentences in scripted_parts(session) if src.exists()]
    free = [(src, None) for src in sorted(session.glob("freetalk*.wav")) if not src.stem.endswith(".prev")]
    return scripted + free


def code_hash():
    return hashlib.sha256(b"".join(hashlib.sha256(path.read_bytes()).digest() for path in SOURCES)).hexdigest()


def session_key(session, code):
    script = session / "script.md"
    recordings = sorted([*session.glob("part*.wav"), *session.glob("freetalk*.wav")])
    return dict(
        code=code,
        model=WHISPER_MODEL.name,
        script=hashlib.sha256(script.read_bytes()).hexdigest() if script.exists() else None,
        names=names_in(script.read_text(encoding="utf-8")) if script.exists() else {},
        recordings={path.name: file_stat(path) for path in recordings},
    )


def unchanged(session, results, key):
    folder = cleaned_folder(session)
    return (
        results["key"] == key
        and all(file_stat(folder / name) == stat for name, stat in results["cleaned"].items())
        and all(made_from(folder / name, file_stat(session / name)) for name in results["cleaned"])
        and clips_match(results)
    )


def build_session(session, key, results, known):
    parts = recorded_parts(session)
    folder = cleaned_folder(session)
    cleaned = [folder / src.name for src, _ in parts]
    for (src, _), dst in zip(parts, cleaned):
        denoise(src, dst)
    takes = folder / ".takes"
    shutil.rmtree(takes, ignore_errors=True)
    takes.mkdir(parents=True)
    try:
        rows, clips = make_clips(session, [(dst, sentences) for dst, (_, sentences) in zip(cleaned, parts)], takes)
        replace_clips(session, results["clips"] if results else {}, clips, known)
    finally:
        shutil.rmtree(takes, ignore_errors=True)
    save_results(session, key, cleaned, rows)
    return rows


def warn_shared_prefixes(sessions):
    for prefix, group in itertools.groupby(sorted(sessions, key=clip_prefix), key=clip_prefix):
        names = [session.name for session in group]
        if len(names) > 1:
            print(
                f"warning: {' and '.join(names)} write the same clip names ({prefix}s01.wav, ...), so manifest rows of the earlier one point at the later one's audio; give each session its own number"
            )


def report_unrecorded(session):
    for src, _ in scripted_parts(session):
        if not src.exists():
            print(f"{session.name}/{src.name}: not recorded yet")


def report_reused(session, rows):
    count = sum(1 for row in rows if row["file"])
    clips, them = ("clip", "it") if count == 1 else ("clips", "them")
    print(f"{session.name}: unchanged, {count} {clips} reused (fresh=1 rebuilds {them})")


def process_sessions(sessions, code, fresh, known):
    rows = []
    for session in sessions:
        report_unrecorded(session)
        key = session_key(session, code)
        results = load_results(session)
        if results and not fresh and unchanged(session, results, key):
            report_reused(session, results["rows"])
            known[session.name] = results["rows"]
        else:
            known[session.name] = build_session(session, key, results, known)
            save_known_rows(known)
        rows += known[session.name]
    return rows


def print_row(row):
    tone_db = f"({row['tone_db']:+}dB)" if row["tone_db"] != "" else ""
    tone_note = f"tone={row['tone']}{tone_db}" if row["tone"] else ""
    print(
        f"{row['id']:<10} {row['status']:<7} score={row['score']:<5} takes={row['takes']} dur={row['duration']:>5}s  {tone_note:<17} {row['text'][:55]}"
    )
    if row["status"] not in ("OK", "FREE", "TONE"):
        print(f"           heard: {row['heard']}")


def print_summary(rows):
    made = sum(1 for r in rows if r["file"])
    usable = [r for r in rows if r["status"] in ("OK", "FREE")]
    tone_failed = sum(1 for r in rows if r["tone"] == "block")
    total = sum(float(r["duration"]) for r in usable)
    print(
        f"\n{len(usable)} of {made} clips verified for training, {total / 60:.1f} minutes, "
        f"from {len({r['session'] for r in rows})} session(s); {tone_failed} sound boomy"
        + ("" if TONE_ENFORCED else " (reported only; the tone check doesn't exclude clips until it's calibrated on real recordings)")
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description="Turn recording sessions into verified training clips")
    parser.add_argument("--fresh", action="store_true", help="rebuild every session, even unchanged ones")
    args = parser.parse_args(argv)
    clip_store.CLIPS.mkdir(exist_ok=True)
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
    for row in rows:
        print_row(row)
    print_summary(rows)


if __name__ == "__main__":
    sys.exit(main())
