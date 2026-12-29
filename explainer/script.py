import json
import re
import shutil
from pathlib import Path

import numpy as np
import soundfile as sf

from explainer import config
from explainer.checks import is_checked, unchecked_text
from explainer.result import Failed
from explainer.voice import estimated_seconds, line_paths, tts, voice_item
from explainer.words import estimate_words, load_words

SILENT_RATE = 24000
PAUSE = re.compile(r"^\[pause\s+([0-9.]+)\s*s?\]$", re.IGNORECASE)
CHAPTER = re.compile(r"^##\s+(.+?)(?:\s+#+)?$")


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


def spoken_lines(entries):
    return [entry["text"] for entry in entries if "text" in entry]


def script_lines(video, work, voice):
    script = work / "script.md"
    try:
        voice_item(voice)
    except (ValueError, IndexError):
        fix = "correct EXPLAINER_VOICE or EXPLAINER_PUBLISH_VOICE in config.env, then run the command again"
        raise Failed("bad_voice", f"{voice!r} isn't a voice.", fix) from None
    texts = spoken_lines(parse_script(script)) if script.is_file() else []
    if not texts:
        fix = f"write .work/{video}/script.md, one paragraph for each line, then run the command again"
        raise Failed("no_lines", f"{video} has no lines to narrate yet.", fix)
    return [{"index": number, "text": text, "voice": voice} for number, text in enumerate(texts, 1)]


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


def captions(timeline):
    out = []
    for entry in timeline:
        for i, w in enumerate(entry["words"]):
            ms = (round(w["start"] * 1000), round(w["end"] * 1000))
            out.append({"text": (" " if i else "") + w["text"], "startMs": ms[0], "endMs": ms[1], "timestampMs": ms[0], "confidence": None})
        if out:
            out[-1]["pageBreakAfter"] = True
    return out


def timeline_entry(index, start, duration, text, path, words):
    return {
        "index": index,
        "start": round(start, 3),
        "end": round(start + duration, 3),
        "text": text,
        "file": Path(path).name if path else None,
        "words": [{**w, "start": round(start + w["start"], 3), "end": round(start + w["end"], 3)} for w in words],
    }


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


def assemble(script, voice, voice_dir, out_dir, gap=0.6, lead=0.5):
    entries = parse_script(script)
    texts = spoken_lines(entries)
    paths = line_paths(texts, voice, voice_dir)
    unchecked = [(number, text) for number, (text, path) in enumerate(zip(texts, paths), 1) if not is_checked(path)]
    if unchecked:
        raise FileNotFoundError(unchecked_text(unchecked))
    if not texts:
        raise ValueError("script has no narration lines")
    timeline, seconds = write_track(entries, paths, out_dir, gap, lead)
    return Path(out_dir), len(timeline), seconds


def build_track(work, folder, voice, fonts=False):
    _, _, seconds = assemble(work / "script.md", voice, work / "voice", folder)
    if fonts:
        (folder / "fonts").mkdir(exist_ok=True)
        for font in (config.ROOT / "explainer/fonts").glob("*.[ot]tf"):
            shutil.copy(font, folder / "fonts")
    return seconds


def assembled_paths(texts, timeline, voice_dir):
    try:
        lines = json.loads(Path(timeline).read_text())
    except (OSError, ValueError):
        lines = []
    files = {line["text"]: Path(voice_dir) / line["file"] for line in lines if line["file"]}
    return [files.get(text) for text in texts]


def draft_track(script, voices, voice_dir, out_dir, saved=None):
    entries = parse_script(script)
    texts = spoken_lines(entries)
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
