import csv
import io
import itertools
import json
import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CLEANED = ROOT / "cleaned"
CLIPS = ROOT / "clips"
COLUMNS = ["id", "session", "status", "score", "takes", "duration", "tone", "tone_db", "file", "text", "heard"]


def file_stat(path):
    try:
        info = path.stat()
    except OSError:
        return None
    return [info.st_size, info.st_mtime_ns]


def write_atomic(path, text):
    partial = path.with_name(f".{path.name}.partial")
    partial.write_text(text, encoding="utf-8", newline="")
    os.replace(partial, path)


def cleaned_folder(session):
    return CLEANED / session.name


def load_results(session):
    try:
        results = json.loads((cleaned_folder(session) / "rows.json").read_text(encoding="utf-8"))
        dicts = (results["key"], results["key"]["recordings"], results["cleaned"], results["clips"])
        files = {row["file"] for row in results["rows"] if set(row) == set(COLUMNS) and row["file"]}
        complete = all(set(row) == set(COLUMNS) for row in results["rows"]) and files == set(results["clips"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return results if complete and all(isinstance(d, dict) for d in dicts) else None


def clips_match(results):
    return all(file_stat(CLIPS / name) == stat for name, stat in results["clips"].items())


def save_results(session, key, cleaned, rows):
    results = dict(
        key=key,
        cleaned={path.name: file_stat(path) for path in cleaned},
        clips={row["file"]: file_stat(CLIPS / row["file"]) for row in rows if row["file"]},
        rows=rows,
    )
    write_atomic(cleaned_folder(session) / "rows.json", json.dumps(results, indent=1, ensure_ascii=False))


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


def saved_rows(session):
    results = load_results(session)
    return results["rows"] if results and clips_match(results) else []


def known_rows(sessions):
    rows, columns = read_manifest() or ([], [])
    if "session" not in columns:
        return {session.name: saved_rows(session) for session in sessions}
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
    retired = cleaned_folder(session) / "retired"
    retired.mkdir(exist_ok=True)
    path = Path(name)
    names = itertools.chain([name], (f"{path.stem}_{n}{path.suffix}" for n in itertools.count(2)))
    shutil.move(CLIPS / name, next(retired / n for n in names if not (retired / n).exists()))


def replace_clips(session, earlier, clips, known):
    old = {name for name, stat in earlier.items() if name not in clips and file_stat(CLIPS / name) == stat}
    replaced = old | set(clips)
    for name, rows in known.items():
        known[name] = [row for row in rows if row.get("file") not in replaced]
    drop_from_manifest(replaced)
    for name in sorted(old):
        retire_clip(session, name)
    for name, clip in clips.items():
        shutil.move(clip, CLIPS / name)
