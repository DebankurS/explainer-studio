import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from script_text import norm_words, similarity

from explainer.words import cached_whisper, heard_words, transcribe_to_cache


def word_list(wav):
    return [{"w": w, "t0": t0, "t1": t1} for text, t0, t1 in heard_words(cached_whisper(wav), wav) for w in norm_words(text)]


def leak_start(words, texts, probe=3, max_skip=12):
    targets = [norm_words(t)[:probe] for t in texts]
    best = (0.0, 0)
    for j in range(min(max_skip, len(words))):
        cand = [w["w"] for w in words[j : j + probe]]
        score = max(similarity(target, cand) for target in targets)
        if score > best[0] + 1e-9:
            best = (score, j)
    score, j = best
    if j == 0 or score < 0.8:
        return None
    return max(0.0, words[j]["t0"] - 0.08)


def trim(wav_path, start, fade=0.01):
    audio, sr = sf.read(wav_path)
    cut = audio[int(start * sr) :].copy()
    n = int(fade * sr)
    cut[:n] *= np.linspace(0.0, 1.0, n)
    sf.write(wav_path, cut, sr, subtype="PCM_16")


def main(items_path, voice_dir):
    items = json.loads(Path(items_path).read_text())
    trimmed = []
    for i, item in enumerate(items, 1):
        wav = Path(voice_dir) / f"{item['key']}.wav"
        start = leak_start(word_list(wav), {item["text"], item.get("line", item["text"])})
        if start is not None:
            trim(wav, start)
            trimmed.append(wav)
        print(f"PROGRESS trim {i} {len(items)}", flush=True)
    if trimmed:
        transcribe_to_cache(trimmed)


if __name__ == "__main__":
    main(*sys.argv[1:3])
