import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from eval_ckpts import CLIPS, pitch_spread
from resemblyzer import VoiceEncoder, preprocess_wav


def main(folders):
    encoder = VoiceEncoder()
    real = [sf.read(p) for p in sorted(CLIPS.glob("s*.wav"))]
    centroid = np.mean([encoder.embed_utterance(preprocess_wav(w, sr)) for w, sr in real], axis=0)
    centroid /= np.linalg.norm(centroid)
    for folder in folders:
        sims, spreads = [], []
        for f in sorted(Path(folder).glob("*.wav")):
            wav, sr = sf.read(f)
            emb = encoder.embed_utterance(preprocess_wav(wav, sr))
            sims.append(float(np.dot(emb, centroid) / np.linalg.norm(emb)))
            spreads.append(pitch_spread(wav, sr))
        print(f"{Path(folder).name:<14} similarity={np.mean(sims):.4f} pitch_spread={np.mean(spreads):.2f}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
