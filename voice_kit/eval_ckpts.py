import csv
import json
import os
import sys
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf
from device import pick_device
from f5_tts.api import F5TTS
from resemblyzer import VoiceEncoder, preprocess_wav

ROOT = Path(__file__).resolve().parent
CLIPS = ROOT / "clips"
DATASET = os.environ.get("VK_DATASET", "mine")
CKPTS = ROOT / "ckpts" / DATASET
VOCAB = ROOT / "train_data" / f"{DATASET}_pinyin" / "vocab.txt"
OUT = ROOT / "generated" / "eval" / DATASET
REF_IDS = os.environ.get("VK_REFS", "s02+s05").split("+")
TUNED = {"nfe_step": 64, "cfg_strength": 1.5}
LINES = [
    "Each token's embedding gets multiplied by a matrix, called the query matrix, W Q. "
    "Its entries aren't designed by hand. They're learned during training.",
    "But how does creature know which words are worth listening to? That's where queries and keys come in.",
    "And that's attention. Queries ask. Keys answer. And values deliver.",
]


def build_ref():
    rows = {r["file"].removesuffix(".wav"): r for r in csv.DictReader(open(CLIPS / "manifest.csv"))}
    parts, sr = [], None
    for i in REF_IDS:
        audio, sr = sf.read(CLIPS / rows[i]["file"])
        parts += [audio, np.zeros(int(0.35 * sr))]
    path = OUT / "ref.wav"
    sf.write(path, np.concatenate(parts), sr, subtype="PCM_24")
    return str(path), " ".join(rows[i]["text"] for i in REF_IDS)


def pitch_spread(wav, sr):
    f0, voiced, _ = librosa.pyin(wav, fmin=60, fmax=400, sr=sr)
    f0 = f0[voiced & ~np.isnan(f0)]
    if len(f0) < 10:
        return 0.0
    semis = 12 * np.log2(f0 / np.median(f0))
    return float(np.std(semis))


def checkpoints():
    found = sorted(CKPTS.glob("trained_[0-9]*.pt"), key=lambda p: int(p.stem.split("_")[1]))
    pretrained = next(CKPTS.glob("pretrained_*"), None)
    return ([("pretrained", pretrained)] if pretrained else []) + [(p.stem, p) for p in found]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    encoder = VoiceEncoder()
    scripted = [CLIPS / r["file"] for r in csv.DictReader(open(CLIPS / "manifest.csv")) if r["status"] == "OK"]
    real = [sf.read(p)[0] for p in scripted]
    real_sr = sf.info(scripted[0]).samplerate
    centroid = np.mean([encoder.embed_utterance(preprocess_wav(w, real_sr)) for w in real], axis=0)
    centroid /= np.linalg.norm(centroid)
    real_pitch = float(np.median([pitch_spread(w, real_sr) for w in real]))
    ref_file, ref_text = build_ref()
    results = {"real_pitch_spread": real_pitch, "checkpoints": {}}
    only = set(sys.argv[1:])
    for name, path in checkpoints():
        if only and name not in only:
            continue
        kwargs = {"ckpt_file": str(path)}
        if name != "pretrained":
            kwargs["vocab_file"] = str(VOCAB)
        tts = F5TTS(model="F5TTS_v1_Base", device=pick_device(), **kwargs)
        sims, spreads = [], []
        for i, line in enumerate(LINES):
            wav, sr, _ = tts.infer(ref_file=ref_file, ref_text=ref_text, gen_text=line, seed=42, **TUNED)
            sf.write(OUT / f"{name}_line{i}.wav", wav, sr, subtype="PCM_16")
            emb = encoder.embed_utterance(preprocess_wav(wav, sr))
            sims.append(float(np.dot(emb, centroid) / np.linalg.norm(emb)))
            spreads.append(pitch_spread(wav, sr))
        results["checkpoints"][name] = {"similarity": float(np.mean(sims)), "pitch_spread": float(np.mean(spreads))}
        print(f"{name:<14} similarity={np.mean(sims):.4f} pitch_spread={np.mean(spreads):.2f} (real {real_pitch:.2f})", flush=True)
        del tts
    (OUT / "results.json").write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
