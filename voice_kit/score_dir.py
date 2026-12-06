import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from eval_ckpts import format_tone, real_reference, score_sample, summarize_tone
from resemblyzer import VoiceEncoder


def main(folders):
    encoder = VoiceEncoder()
    centroid, real_pitch, real_tone = real_reference(encoder)
    for folder in folders:
        sims, spreads, samples = [], [], []
        for f in sorted(Path(folder).glob("*.wav")):
            wav, sr = sf.read(f)
            sim, spread, tone_info = score_sample(encoder, centroid, wav, sr)
            sims.append(sim)
            spreads.append(spread)
            samples.append({"name": f.name, "similarity": sim, "pitch_spread": spread, **tone_info})
        if not samples:
            print(f"{Path(folder).name:<14} no wav files", flush=True)
            continue
        mean_tone_db, tone_verdict = summarize_tone(samples)
        print(
            f"{Path(folder).name:<14} similarity={np.mean(sims):.4f} pitch_spread={np.mean(spreads):.2f} "
            f"(real {real_pitch:.2f}) tone={format_tone(mean_tone_db, tone_verdict)} (real {format_tone(real_tone)})",
            flush=True,
        )
        for s in samples:
            print(
                f"  {s['name']:<20} similarity={s['similarity']:.4f} pitch_spread={s['pitch_spread']:.2f} "
                f"tone={format_tone(s['tone_db'], s['tone'])}",
                flush=True,
            )


if __name__ == "__main__":
    main(sys.argv[1:])
