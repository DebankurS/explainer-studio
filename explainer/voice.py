import hashlib
import json
import os
import re
import wave
from pathlib import Path

import numpy as np
import soundfile as sf

CONFIG_FILE = Path(__file__).resolve().parents[1] / "config.env"
ENGINES = ("kokoro", "mine", "chatterbox")
LOCAL_ENGINES = ("kokoro",)
STARTER_VOICE = "kokoro:af_heart"
WORDS_PER_SECOND = 2.6
PAUSE = re.compile(r"^\[pause\s+([0-9.]+)\s*s?\]$", re.IGNORECASE)


def load_config():
    values = {}
    if CONFIG_FILE.exists():
        for line in CONFIG_FILE.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip()
    return {**values, **{k: v for k, v in os.environ.items() if k.startswith(("EXPLAINER_", "GPU_"))}}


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


def line_key(text, voice):
    return hashlib.md5(f"{voice}|{text}".encode()).hexdigest()[:12]


def tts(text, voice, voice_dir):
    voice_dir = Path(voice_dir)
    voice_dir.mkdir(exist_ok=True)
    key = line_key(text, voice)
    path = voice_dir / f"{key}.wav"
    if path.exists():
        with wave.open(str(path)) as w:
            return str(path), w.getnframes() / w.getframerate()
    pending = voice_dir / "pending.json"
    items = json.loads(pending.read_text()) if pending.exists() else []
    if all(item["key"] != key for item in items):
        items.append({"key": key, "text": text, **voice_item(voice)})
        pending.write_text(json.dumps(items, indent=1))
    return None, max(1.0, len(text.split()) / WORDS_PER_SECOND)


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


def assemble(script, voice, voice_dir, out_dir, gap=0.6, lead=0.5):
    entries = parse_script(script)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    chunks, timeline, sr, t = [], [], None, lead
    for entry in entries:
        if "pause" in entry:
            t += entry["pause"]
            chunks.append(("pause", entry["pause"]))
            continue
        path = Path(voice_dir) / f"{line_key(entry['text'], voice)}.wav"
        if not path.exists():
            raise FileNotFoundError(f"no audio for line: {entry['text'][:60]!r}; run scripts/narrate.sh first")
        audio, rate = sf.read(path, dtype="float32")
        if sr is None:
            sr = rate
        if rate != sr:
            raise ValueError(f"mixed sample rates ({rate} vs {sr}); use one voice per script")
        duration = len(audio) / sr
        timeline.append(
            {"index": len(timeline) + 1, "start": round(t, 3), "end": round(t + duration, 3), "text": entry["text"], "file": path.name}
        )
        chunks.append(("audio", audio))
        t += duration + gap
    if sr is None:
        raise ValueError("script has no narration lines")
    parts = [np.zeros(int(lead * sr), dtype="float32")]
    for kind, value in chunks:
        if kind == "pause":
            parts.append(np.zeros(int(value * sr), dtype="float32"))
        else:
            parts += [value, np.zeros(int(gap * sr), dtype="float32")]
    track = np.concatenate(parts)
    sf.write(out_dir / "voiceover.wav", track, sr, subtype="PCM_16")
    (out_dir / "timeline.json").write_text(json.dumps(timeline, indent=1))
    srt = [f"{e['index']}\n{srt_time(e['start'])} --> {srt_time(e['end'])}\n{e['text']}\n" for e in timeline]
    (out_dir / "subtitles.srt").write_text("\n".join(srt))
    return out_dir, len(timeline), len(track) / sr
