import json
import re
from pathlib import Path

import numpy as np
import soundfile as sf

from explainer.voice import go_back_to_takes, load_takes
from explainer.words import align, cached_whisper, heard_words, parse_words

FRAME = 0.01
SILENCE_DB = -40.0
PAUSE_IN_SENTENCE = 1.2
PAUSE_BETWEEN_SENTENCES = 2.5
PACE = (1.2, 5.5)
PACE_WORDS = 8
TAIL = 0.45
TAIL_AFTER_NUMBER = 1.5
CUT_OFF_DB = -20.0
SENTENCE_END = re.compile(r"[.?!:;…][\"'”’)\]]*$")


def loudness(wav):
    audio, rate = sf.read(str(wav), dtype="float32", always_2d=True)
    size = round(rate * FRAME)
    count = len(audio) // size
    if not count or not audio.any():
        return np.full(count, -np.inf)
    frames = audio.mean(axis=1)[-count * size :].reshape(count, size)
    rms = np.sqrt(np.mean(frames**2, axis=1))
    return 20 * np.log10(np.maximum(rms, 1e-9) / max(np.percentile(rms, 95), 1e-9))


def silences(sound):
    loud = np.nonzero(sound)[0]
    return [((a + 1) * FRAME, b * FRAME) for a, b in zip(loud, loud[1:]) if b - a > 1]


def pause_problem(start, end, words):
    length = end - start
    before = [word["text"] for word in words if word["end"] <= end]
    if not before:
        return None
    between = bool(SENTENCE_END.search(before[-1]))
    limit = PAUSE_BETWEEN_SENTENCES if between else PAUSE_IN_SENTENCE
    if length <= limit:
        return None
    place = "between sentences" if between else "inside a sentence"
    return f'long pause: {length:.1f} s {place}, after "{before[-1].strip(".,?!:;…")}" (limit {limit} s)'


def pace_problem(count, seconds):
    pace = count / seconds
    if count < PACE_WORDS or PACE[0] <= pace <= PACE[1]:
        return None
    return f"too {'slow' if pace < PACE[0] else 'fast'}: {pace:.1f} words per second (normal is {PACE[0]} to {PACE[1]})"


def ending_problem(last_word, last_sound, end_level):
    word, end = last_word
    limit = TAIL_AFTER_NUMBER if any(letter.isdigit() for letter in word) else TAIL
    if last_sound - end > limit:
        return f"sound after the last word: it goes on for {last_sound - end:.1f} s (limit {limit} s)"
    if end_level > CUT_OFF_DB:
        return "last word cut off: the audio stops while it is still being said"
    return None


def delivery_problems(wav, line):
    levels, heard = loudness(wav), cached_whisper(wav)
    sound = levels > SILENCE_DB
    spoken = parse_words(heard)
    if not sound.any() or not spoken:
        return []
    words = align(line, heard_words(heard, wav), sf.info(str(wav)).duration)
    gaps = silences(sound)
    pauses = [pause_problem(start, end, words) for start, end in gaps]
    speaking = sound.sum() * FRAME + sum(min(end - start, PAUSE_IN_SENTENCE) for start, end in gaps)
    last_sound = (np.nonzero(sound)[0][-1] + 1) * FRAME
    found = [*pauses, pace_problem(len(words), speaking), ending_problem(spoken[-1], last_sound, levels[-1])]
    return [problem for problem in found if problem]


def delivery_path(folder):
    return Path(folder) / "delivery.json"


def read_delivery(folder):
    path = delivery_path(folder)
    return json.loads(path.read_text()) if path.exists() else {}


def write_delivery(folder, delivery):
    delivery_path(folder).write_text(json.dumps(delivery, indent=1, ensure_ascii=False))


def written(item):
    return item.get("line", item["text"])


def save_notes(voice_dir, noted):
    if noted:
        write_delivery(voice_dir, noted)
    else:
        delivery_path(voice_dir).unlink(missing_ok=True)


def forget_old_notes(voice_dir, keys, accepted):
    noted = read_delivery(voice_dir)
    save_notes(voice_dir, {line: note for line, note in noted.items() if note.get("key") in keys and not (accepted and note.get("shown"))})


def mark_as_shown(voice_dir):
    save_notes(voice_dir, {line: {**note, "shown": True} for line, note in read_delivery(voice_dir).items()})


def note_delivery(items, staged, voice_dir, passed):
    found, noted, takes = read_delivery(staged), read_delivery(voice_dir), load_takes(voice_dir)
    for item in items:
        if item["key"] in passed or noted.get(written(item), {}).get("key") == item["key"]:
            noted.pop(written(item), None)
        if item["key"] in found:
            noted[written(item)] = {
                "key": item["key"],
                "take": takes.get(written(item), 0),
                "engine": item["engine"],
                "problems": found[item["key"]],
            }
    save_notes(voice_dir, noted)
    return [item["key"] for item in items if item["key"] in found and item["engine"] != "kokoro"]


def keep_right_words(voice_dir, items=(), failed=()):
    noted = read_delivery(voice_dir)
    go_back_to_takes(voice_dir, {line: note["take"] for line, note in noted.items()})
    return [item["key"] for item in items if item["key"] in failed and written(item) not in noted]


def delivery_warnings(voice_dir, numbers):
    noted = read_delivery(voice_dir)
    found = [
        {"line": numbers[line], "warning": "; ".join(note["problems"]), "text": line} for line, note in noted.items() if line in numbers
    ]
    return sorted(found, key=lambda warning: warning["line"])


def delivery_advice(voice_dir, name):
    noted = read_delivery(voice_dir)
    if next(iter(noted.values()))["engine"] == "kokoro":
        advice = "reword it or change its punctuation, then narrate again: Kokoro says the same text the same way every time."
    else:
        advice = f'give it a new take with make redo video={name} match="<words from the line>", or reword it.'
    return "\n".join(
        [
            f"{len(noted)} line{' has' if len(noted) == 1 else 's have'} the right words but may not sound right. The audio was kept, so you can go on.",
            f"If a line sounds wrong when you listen to it, {advice}",
            f"Fixing a line needs the working files in .work/{name}/. The final render deletes them unless you add keep=1.",
        ]
    )
