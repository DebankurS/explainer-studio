import json
import os
import sys
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf
from f5_model import load
from heldout import normalise, split
from refs import build_ref
from resemblyzer import VoiceEncoder, preprocess_wav
from take_check import measure_tone
from training import load_records, trained_texts

ROOT = Path(__file__).resolve().parent
CLIPS = ROOT / "clips"
DATASET = os.environ.get("VK_DATASET", "mine")
CKPTS = ROOT / "ckpts" / DATASET
VOCAB = ROOT / "train_data" / f"{DATASET}_pinyin" / "vocab.txt"
OUT = ROOT / "generated" / "eval" / DATASET
REF_IDS = os.environ.get("VK_REFS", "s02+s05").split("+")
TUNED = {"nfe_step": 64, "cfg_strength": 1.5}
SEEDS = (42, 43, 44)
ZERO_SHOT = "zero-shot"


def pitch_spread(wav, sr):
    f0, voiced, _ = librosa.pyin(wav, fmin=60, fmax=400, sr=sr)
    f0 = f0[voiced & ~np.isnan(f0)]
    if len(f0) < 10:
        return 0.0
    semis = 12 * np.log2(f0 / np.median(f0))
    return float(np.std(semis))


def real_reference(encoder, clips_dir=None):
    clips_dir = clips_dir or CLIPS
    train, _ = split(clips_dir)
    scripted = [clips_dir / r["file"] for r in train if r["status"] == "OK"] or [clips_dir / r["file"] for r in train]
    if not scripted:
        sys.exit(f"no OK or FREE clips outside the held-out set in {clips_dir / 'manifest.csv'}")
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


def checkpoints(only):
    found = {p.stem: p for p in sorted(CKPTS.glob("trained_[0-9]*.pt"), key=lambda p: int(p.stem.split("_")[1]))}
    missing = [name for name in only if name not in found]
    if missing:
        sys.exit(f"not in {CKPTS}: {', '.join(missing)}")
    return [(ZERO_SHOT, None)] + [(name, path) for name, path in found.items() if not only or name in only]


def heldout_lines(refs):
    _, held = split(CLIPS)
    lines = [r for r in held if r["status"] == "OK"]
    if not lines:
        sys.exit(
            f"none of the sentences in heldout.txt have a verified recording in {CLIPS}; record some of them (they are in the core and numbers packs)"
        )
    taken = sorted({r["id"] for r in held} & set(refs))
    if taken:
        sys.exit(f"{', '.join(taken)} is held out for evaluation, so it can't be the reference; pick other clips")
    return lines


def lines_trained_on(records, lines):
    trained = trained_texts(records)
    return None if trained is None else [r["id"] for r in lines if normalise(r["text"]) in trained]


def seen_in_training(records, lines):
    seen = lines_trained_on(records, lines)
    if seen is None:
        print("warning: no complete run record for these checkpoints, so they may have been trained on the lines below, which favours them")
    if seen:
        print(f"warning: these checkpoints were trained on {len(seen)} of these lines ({', '.join(seen)}), which favours them")
    return seen


def by_seed(samples, key="similarity"):
    return {seed: float(np.mean([s[key] for s in samples if s["seed"] == seed])) for seed in SEEDS}


def compare(samples, baseline):
    base = {(s["clip"], s["seed"]): s["similarity"] for s in baseline}
    gains = [{"seed": s["seed"], "gain": s["similarity"] - base[s["clip"], s["seed"]]} for s in samples]
    return {
        "similarity": float(np.mean([g["gain"] for g in gains])),
        "by_seed": by_seed(gains, "gain"),
        "higher": sum(g["gain"] > 0 for g in gains),
        "samples": len(gains),
    }


def summarize(samples):
    tone_db, tone = summarize_tone(samples)
    return {
        "similarity": float(np.mean([s["similarity"] for s in samples])),
        "by_seed": by_seed(samples),
        "pitch_spread": float(np.mean([s["pitch_spread"] for s in samples])),
        "tone_db": tone_db,
        "tone": tone,
        "samples": samples,
    }


def print_voice(name, voice, real_pitch, real_tone):
    seeds = voice["by_seed"].values()
    print(
        f"{name:<14} similarity={voice['similarity']:.4f} (by seed {min(seeds):.4f} to {max(seeds):.4f}) "
        f"pitch_spread={voice['pitch_spread']:.2f} (real {real_pitch:.2f}) "
        f"tone={format_tone(voice['tone_db'], voice['tone'])} (real {format_tone(real_tone)})",
        flush=True,
    )
    if gain := voice.get("against_zero_shot"):
        seeds = gain["by_seed"].values()
        print(
            f"  against zero-shot: {gain['similarity']:+.4f} (by seed {min(seeds):+.4f} to {max(seeds):+.4f}), "
            f"higher on {gain['higher']} of {gain['samples']} samples",
            flush=True,
        )


def main():
    lines = heldout_lines(REF_IDS)
    voices = checkpoints(sys.argv[1:])
    records = load_records(CKPTS)
    seen = seen_in_training(records, lines)
    OUT.mkdir(parents=True, exist_ok=True)
    encoder = VoiceEncoder()
    centroid, real_pitch, real_tone = real_reference(encoder)
    ref_file, ref_text = build_ref("+".join(REF_IDS), out_dir=OUT)
    real = float(np.mean([score_sample(encoder, centroid, *sf.read(CLIPS / r["file"]))[0] for r in lines]))
    results = {
        "refs": REF_IDS,
        "seeds": list(SEEDS),
        "lines": [{"clip": r["id"], "text": r["text"]} for r in lines],
        "trained_on_heldout": seen,
        "runs": [r | {"dataset": {k: v for k, v in r["dataset"].items() if k != "clips"}} for r in records],
        "real_similarity": real,
        "real_pitch_spread": real_pitch,
        "real_tone_db": real_tone,
        "checkpoints": {},
    }
    print(f"{len(lines)} held-out lines, {len(SEEDS)} seeds each; your own recordings of them score similarity={real:.4f}", flush=True)
    for name, path in voices:
        tts = load(path, VOCAB) if path else load()
        samples = []
        for r in lines:
            for seed in SEEDS:
                wav, sr, _ = tts.infer(ref_file=ref_file, ref_text=ref_text, gen_text=r["text"], seed=seed, **TUNED)
                sf.write(OUT / f"{name}_{r['id']}_seed{seed}.wav", wav, sr, subtype="PCM_16")
                sim, spread, tone_info = score_sample(encoder, centroid, wav, sr)
                samples.append({"clip": r["id"], "seed": seed, "similarity": round(sim, 4), "pitch_spread": round(spread, 2), **tone_info})
        voice = results["checkpoints"][name] = summarize(samples)
        if name != ZERO_SHOT:
            voice["against_zero_shot"] = compare(samples, results["checkpoints"][ZERO_SHOT]["samples"])
        print_voice(name, voice, real_pitch, real_tone)
        (OUT / "results.json").write_text(json.dumps(results, indent=2))
        del tts


if __name__ == "__main__":
    main()
