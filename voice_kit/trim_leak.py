import json
import shutil
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from process import norm_words, similarity, transcribe_words


def leak_start(wav_path, text, probe=3, max_skip=12):
    words = transcribe_words(wav_path)
    target = norm_words(text)[:probe]
    best = (0.0, 0)
    for j in range(min(max_skip, len(words))):
        cand = [w["w"] for w in words[j : j + probe]]
        score = similarity(target, cand)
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


def main(items_path, src_dir, dst_dir):
    items = json.loads(Path(items_path).read_text())
    for item in items:
        src = Path(src_dir) / f"{item['key']}.wav"
        dst = Path(dst_dir) / f"{item['key']}.wav"
        shutil.copyfile(src, dst)
        start = leak_start(dst, item["text"])
        if start is None:
            print(f"kept     {item['text'][:60]}")
            continue
        trim(dst, start)
        print(f"trimmed {start:5.2f}s  {item['text'][:60]}")


if __name__ == "__main__":
    main(*sys.argv[1:4])
