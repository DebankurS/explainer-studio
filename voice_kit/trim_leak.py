import json
import shutil
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from process import norm_words, similarity, transcribe_words


def leak_start(wav_path, texts, probe=3, max_skip=12):
    words = transcribe_words(wav_path)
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


def main(items_path, src_dir, dst_dir):
    items = json.loads(Path(items_path).read_text())
    for i, item in enumerate(items, 1):
        src = Path(src_dir) / f"{item['key']}.wav"
        dst = Path(dst_dir) / f"{item['key']}.wav"
        shutil.copyfile(src, dst)
        start = leak_start(dst, {item["text"], item.get("line", item["text"])})
        if start is not None:
            trim(dst, start)
        print(f"PROGRESS trim {i} {len(items)}", flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:4])
