import hashlib
import json
import os
import re
import wave
from pathlib import Path

import numpy as np
import soundfile as sf

from explainer.checks import is_checked, unchecked_text
from explainer.config import WORK, load_config
from explainer.formats import video_settings
from explainer.words import estimate_words, load_words

ENGINES = ("kokoro", "mine", "chatterbox")
LOCAL_ENGINES = ("kokoro",)
STARTER_VOICE = "kokoro:af_heart"
WORDS_PER_SECOND = 2.6
SILENT_RATE = 24000
PAUSE = re.compile(r"^\[pause\s+([0-9.]+)\s*s?\]$", re.IGNORECASE)
CHAPTER = re.compile(r"^##\s+(.+?)(?:\s+#+)?$")
VIDEO_VOICE = "EXPLAINER_VIDEO_VOICE"
PRONUNCIATIONS_FILE = Path(__file__).resolve().with_name("pronunciations.json")


CONFIG = load_config()
VOICE_MINE = CONFIG.get("EXPLAINER_VOICE", STARTER_VOICE)
VOICE_PUBLISH = CONFIG.get("EXPLAINER_PUBLISH_VOICE", STARTER_VOICE)


def voice_item(voice):
    engine, *parts = voice.split(":")
    if engine not in ENGINES:
        raise ValueError(f"unknown voice {voice!r}; expected one of {ENGINES}")
    if engine == "kokoro":
        return {"engine": "kokoro", "voice": parts[0], "speed": float(parts[1]) if len(parts) > 1 else 1.0}
    if engine == "mine":
        model, ref, preset = parts if len(parts) == 3 else ("base", parts[0], "default")
        return {"engine": "f5", "model": model, "ref": ref, "preset": preset}
    return {"engine": engine, "ref": parts[0]}


def saved_voice(work):
    voice = video_settings(work).get("voice")
    if voice is not None:
        try:
            voice_item(voice)
        except (ValueError, IndexError, AttributeError):
            raise ValueError(f"{voice!r} isn't a voice") from None
    return voice


def save_voice(work, voice):
    path = Path(work) / "video.json"
    partial = path.with_name(f".{path.name}.partial")
    partial.write_text(json.dumps(video_settings(work) | {"voice": voice}) + "\n", encoding="utf-8", newline="\n")
    os.replace(partial, path)


DEFAULT_SEED = 42


def load_pronunciations(path=PRONUNCIATIONS_FILE):
    table = json.loads(Path(path).read_text()) if Path(path).exists() else {}
    return table


PRONUNCIATIONS = load_pronunciations()


JARGON = re.compile(
    r"(?<!\w)(?:[A-Z]{2,}[A-Za-z0-9]*|[a-z]+[A-Z][A-Za-z0-9]*|[A-Z][a-z]+[A-Z][A-Za-z0-9]*|[A-Za-z]+[0-9][A-Za-z0-9]*)(?!\w)"
)


def unlisted_terms(lines, table=None):
    table = PRONUNCIATIONS if table is None else table
    found = {}
    for line in lines:
        for term in JARGON.findall(line):
            if term not in table and term.removesuffix("s") not in table:
                found.setdefault(term, line)
    return found


def spoken_form(term, entry, voice=None):
    if isinstance(entry, str):
        return entry
    engine = voice.split(":")[0] if voice else None
    return entry.get(engine, entry.get("*", term))


def names_in(text, voice=None, table=None):
    table = PRONUNCIATIONS if table is None else table
    written = {form: term for term in table for form in (term, term[:1].upper() + term[1:])} | {term: term for term in table}
    found = {form: term for form, term in written.items() if re.search(rf"(?<!\w){re.escape(form)}s?(?!\w)", text)}
    listed = {form: spoken_form(term, table[term], voice) for form, term in found.items()}
    return listed | {term: term for term in unlisted_terms([text], table)}


def spoken_text(text, voice=None, table=None):
    table = PRONUNCIATIONS if table is None else table
    if not table:
        return text
    pattern = r"(?<!\w)(" + "|".join(re.escape(w) for w in sorted(table, key=len, reverse=True)) + r")(s?)(?!\w)"
    return re.sub(pattern, lambda m: spoken_form(m.group(1), table[m.group(1)], voice) + m.group(2), text)


def work_dir(video_dir):
    return WORK / Path(video_dir).resolve().name


def voice_dir_of(video_dir):
    return work_dir(video_dir) / "voice"


def load_takes(voice_dir):
    path = Path(voice_dir) / "retakes.json"
    return json.loads(path.read_text()) if path.exists() else {}


def save_takes(voice_dir, takes):
    Path(voice_dir).mkdir(parents=True, exist_ok=True)
    (Path(voice_dir) / "retakes.json").write_text(json.dumps(takes, indent=1, ensure_ascii=False))


def line_key(text, voice, take=0):
    base = f"{voice}|{text}" + (f"|take{take}" if take else "")
    return hashlib.md5(base.encode()).hexdigest()[:12]


def record_key(voice_dir, key, text):
    path = Path(voice_dir) / "index.json"
    index = json.loads(path.read_text()) if path.exists() else {}
    if index.get(key) != text:
        index[key] = text
        path.write_text(json.dumps(index, indent=1, ensure_ascii=False))


def estimated_seconds(text):
    return max(1.0, len(text.split()) / WORDS_PER_SECOND)


def batch_item(key, text, voice, seed=None):
    spoken = spoken_text(text, voice)
    item = {"key": key, "text": spoken, **voice_item(voice)}
    if spoken != text:
        item["line"] = text
    if names := names_in(text, voice):
        item["names"] = names
    if seed is not None:
        item["seed"] = seed
    return item


def tts(text, voice, voice_dir, queue_all=False):
    voice_dir = Path(voice_dir)
    voice_dir.mkdir(parents=True, exist_ok=True)
    take = load_takes(voice_dir).get(text, 0)
    spoken = spoken_text(text, voice)
    key = line_key(spoken, voice, take)
    record_key(voice_dir, key, text)
    path = voice_dir / f"{key}.wav"
    checked = is_checked(path)
    if not checked or queue_all:
        queue(voice_dir, key, text, voice, take)
    if not checked:
        return None, estimated_seconds(text)
    with wave.open(str(path)) as w:
        return str(path), w.getnframes() / w.getframerate()


def queue(voice_dir, key, text, voice, take):
    pending = voice_dir / "pending.json"
    items = json.loads(pending.read_text()) if pending.exists() else []
    if all(item["key"] != key for item in items):
        items.append(batch_item(key, text, voice, DEFAULT_SEED + take if take else None))
        pending.write_text(json.dumps(items, indent=1))


def skipped_takes(voice_dir):
    path = Path(voice_dir) / "skipped.json"
    return json.loads(path.read_text()) if path.exists() else {}


def go_back_to_takes(voice_dir, earlier):
    takes = load_takes(voice_dir)
    skipped = {text: takes[text] for text, take in earlier.items() if takes.get(text, 0) > take}
    if skipped:
        (Path(voice_dir) / "skipped.json").write_text(json.dumps(skipped_takes(voice_dir) | skipped, indent=1, ensure_ascii=False))
        save_takes(voice_dir, takes | {text: earlier[text] for text in skipped})


def new_takes(voice_dir, texts):
    takes, skipped = load_takes(voice_dir), skipped_takes(voice_dir)
    for text in texts:
        takes[text] = max(takes.get(text, 0), skipped.get(text, 0)) + 1
    if texts:
        save_takes(voice_dir, takes)
    return takes


def retake(voice_dir, match, lines):
    needle = match.lower()
    hits = [t for t in lines if needle in t.lower()]
    takes = new_takes(voice_dir, hits)
    return [(t, takes[t]) for t in hits]


def retake_keys(voice_dir, items, keys):
    texts = [item.get("line", item["text"]) for item in items if item["key"] in keys]
    new_takes(voice_dir, texts)
    return texts


def parse_script(path):
    entries, paragraph = [], []

    def flush():
        if paragraph:
            entries.append({"text": " ".join(paragraph)})
            paragraph.clear()

    in_comment = False
    for raw in Path(path).read_text().splitlines():
        line = raw.strip()
        if in_comment or line.startswith("<!--"):
            in_comment = "-->" not in line
            continue
        if not line or line.startswith("#"):
            flush()
            chapter = CHAPTER.match(line)
            if chapter:
                entries.append({"heading": chapter.group(1)})
            continue
        pause = PAUSE.match(line)
        if pause:
            flush()
            entries.append({"pause": float(pause.group(1))})
            continue
        paragraph.append(line)
    flush()
    return entries


def collect(script, voice, voice_dir):
    entries = parse_script(script)
    missing = 0
    for entry in entries:
        if "text" in entry and tts(entry["text"], voice, voice_dir)[0] is None:
            missing += 1
    return entries, missing


def srt_time(t):
    ms = round(t * 1000)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def srt_text(timeline):
    return "\n".join(f"{e['index']}\n{srt_time(e['start'])} --> {srt_time(e['end'])}\n{e['text']}\n" for e in timeline)


def timeline_entry(index, start, duration, text, path, words):
    return {
        "index": index,
        "start": round(start, 3),
        "end": round(start + duration, 3),
        "text": text,
        "file": Path(path).name if path else None,
        "words": [{**w, "start": round(start + w["start"], 3), "end": round(start + w["end"], 3)} for w in words],
    }


def line_paths(texts, voice, voice_dir):
    takes = load_takes(voice_dir)
    return [Path(voice_dir) / f"{line_key(spoken_text(text, voice), voice, takes.get(text, 0))}.wav" for text in texts]


def assembled_paths(texts, timeline, voice_dir):
    try:
        lines = json.loads(Path(timeline).read_text())
    except (OSError, ValueError):
        lines = []
    files = {line["text"]: Path(voice_dir) / line["file"] for line in lines if line["file"]}
    return [files.get(text) for text in texts]


def assemble(script, voice, voice_dir, out_dir, gap=0.6, lead=0.5):
    entries = parse_script(script)
    texts = [entry["text"] for entry in entries if "text" in entry]
    paths = line_paths(texts, voice, voice_dir)
    unchecked = [(number, text) for number, (text, path) in enumerate(zip(texts, paths), 1) if not is_checked(path)]
    if unchecked:
        raise FileNotFoundError(unchecked_text(unchecked))
    if not texts:
        raise ValueError("script has no narration lines")
    timeline, seconds = write_track(entries, paths, out_dir, gap, lead)
    return Path(out_dir), len(timeline), seconds


def draft_track(script, voices, voice_dir, out_dir, saved=None):
    entries = parse_script(script)
    texts = [entry["text"] for entry in entries if "text" in entry]
    if not texts:
        return []
    if saved:
        sources = [line_paths(texts, saved, voice_dir)]
    else:
        sources = [assembled_paths(texts, Path(out_dir) / "timeline.json", voice_dir), *(line_paths(texts, v, voice_dir) for v in voices)]
    narrated = [[path if path and is_checked(path) else None for path in paths] for paths in sources]
    in_use = {path for path in narrated[0] if path}
    best = max(narrated, key=lambda paths: (sum(path in in_use for path in paths), len(paths) - paths.count(None)))
    return write_track(entries, best, out_dir)[0]


def write_track(entries, paths, out_dir, gap=0.6, lead=0.5):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sr = next((sf.info(str(path)).samplerate for path in paths if path), SILENT_RATE)
    silence = lambda seconds: np.zeros(int(seconds * sr), dtype="float32")
    parts, timeline, t = [silence(lead)], [], lead
    for entry in entries:
        if "pause" in entry:
            t += entry["pause"]
            parts.append(silence(entry["pause"]))
        if "text" not in entry:
            continue
        path = paths[len(timeline)]
        audio, rate = sf.read(path, dtype="float32") if path else (silence(estimated_seconds(entry["text"])), sr)
        if rate != sr:
            raise ValueError(f"mixed sample rates ({rate} vs {sr}); use one voice per script")
        duration = len(audio) / sr
        words = (load_words(path) if path else None) or estimate_words(entry["text"], duration)
        timeline.append(timeline_entry(len(timeline) + 1, t, duration, entry["text"], path, words))
        parts += [audio, silence(gap)]
        t += duration + gap
    track = np.concatenate(parts)
    sf.write(out_dir / "voiceover.wav", track, sr, subtype="PCM_16")
    (out_dir / "timeline.json").write_text(json.dumps(timeline, indent=1))
    (out_dir / "subtitles.srt").write_text(srt_text(timeline))
    (out_dir / "captions.json").write_text(json.dumps(captions(timeline), indent=1, ensure_ascii=False))
    return timeline, len(track) / sr


def captions(timeline):
    out = []
    for entry in timeline:
        for i, w in enumerate(entry["words"]):
            ms = (round(w["start"] * 1000), round(w["end"] * 1000))
            out.append({"text": (" " if i else "") + w["text"], "startMs": ms[0], "endMs": ms[1], "timestampMs": ms[0], "confidence": None})
        if out:
            out[-1]["pageBreakAfter"] = True
    return out
