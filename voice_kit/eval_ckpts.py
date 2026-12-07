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
from refs import build_ref
from resemblyzer import VoiceEncoder, preprocess_wav
from take_check import measure_tone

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


def pitch_spread(wav, sr):
    f0, voiced, _ = librosa.pyin(wav, fmin=60, fmax=400, sr=sr)
    f0 = f0[voiced & ~np.isnan(f0)]
    if len(f0) < 10:
        return 0.0
    semis = 12 * np.log2(f0 / np.median(f0))
    return float(np.std(semis))


def real_reference(encoder, clips_dir=None):
    clips_dir = clips_dir or CLIPS
    with open(clips_dir / "manifest.csv") as f:
        rows = list(csv.DictReader(f))
    scripted = [clips_dir / r["file"] for r in rows if r.get("file") and r.get("status") == "OK"]
    if not scripted:
        scripted = [clips_dir / r["file"] for r in rows if r.get("file") and r.get("status") in ("OK", "FREE")]
    if not scripted:
        sys.exit(f"no OK or FREE clips in {clips_dir / 'manifest.csv'}")
    real = [sf.read(p) for p in scripted]
    centroid = np.mean([encoder.embed_utterance(preprocess_wav(w, sr)) for w, sr in real], axis=0)
    centroid /= np.linalg.norm(centroid)
    real_pitch = float(np.median([pitch_spread(w, sr) for w, sr in real]))
    tone_dbs = [t["tone_db"] for w, sr in real if (t := measure_tone(w, sr))["tone_db"] is not None]
    real_tone = float(np.median(tone_dbs)) if tone_dbs else None
    return centroid, real_pitch, real_tone


def score_sample(encoder, centroid, wav, sr):
    emb = encoder.embed_utterance(preprocess_wav(wav, sr))
    sim = float(np.dot(emb, centroid) / np.linalg.norm(emb))
    spread = pitch_spread(wav, sr)
    tone_info = measure_tone(wav, sr)
    return sim, spread, tone_info


def format_tone(tone_db, tone=None):
    if tone_db is None:
        return "n/a"
    return f"{tone_db:+.1f} dB {tone}" if tone else f"{tone_db:+.1f} dB"


def summarize_tone(samples):
    dbs = [s["tone_db"] for s in samples if s["tone_db"] is not None]
    if not dbs:
        return None, "ok"
    verdict = "block" if any(s["tone"] == "block" for s in samples) else ("warn" if any(s["tone"] == "warn" for s in samples) else "ok")
    return float(np.mean(dbs)), verdict


def checkpoints():
    found = sorted(CKPTS.glob("trained_[0-9]*.pt"), key=lambda p: int(p.stem.split("_")[1]))
    pretrained = next(CKPTS.glob("pretrained_*"), None)
    return ([("pretrained", pretrained)] if pretrained else []) + [(p.stem, p) for p in found]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    encoder = VoiceEncoder()
    centroid, real_pitch, real_tone = real_reference(encoder)
    ref_file, ref_text = build_ref("+".join(REF_IDS), out_dir=OUT)
    results = {"real_pitch_spread": real_pitch, "real_tone_db": real_tone, "checkpoints": {}}
    only = set(sys.argv[1:])
    for name, path in checkpoints():
        if only and name not in only:
            continue
        kwargs = {"ckpt_file": str(path)}
        if name != "pretrained":
            kwargs["vocab_file"] = str(VOCAB)
        tts = F5TTS(model="F5TTS_v1_Base", device=pick_device(), **kwargs)
        sims, spreads, samples = [], [], []
        for i, line in enumerate(LINES):
            wav, sr, _ = tts.infer(ref_file=ref_file, ref_text=ref_text, gen_text=line, seed=42, **TUNED)
            sf.write(OUT / f"{name}_line{i}.wav", wav, sr, subtype="PCM_16")
            sim, spread, tone_info = score_sample(encoder, centroid, wav, sr)
            sims.append(sim)
            spreads.append(spread)
            samples.append({"line": i, "similarity": round(sim, 4), "pitch_spread": round(spread, 2), **tone_info})
        mean_tone_db, tone_verdict = summarize_tone(samples)
        results["checkpoints"][name] = {
            "similarity": float(np.mean(sims)),
            "pitch_spread": float(np.mean(spreads)),
            "tone_db": mean_tone_db,
            "tone": tone_verdict,
            "samples": samples,
        }
        print(
            f"{name:<14} similarity={np.mean(sims):.4f} pitch_spread={np.mean(spreads):.2f} (real {real_pitch:.2f}) "
            f"tone={format_tone(mean_tone_db, tone_verdict)} (real {format_tone(real_tone)})",
            flush=True,
        )
        for s in samples:
            print(
                f"  line{s['line']}: similarity={s['similarity']:.4f} pitch_spread={s['pitch_spread']:.2f} "
                f"tone={format_tone(s['tone_db'], s['tone'])}",
                flush=True,
            )
        del tts
    (OUT / "results.json").write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
