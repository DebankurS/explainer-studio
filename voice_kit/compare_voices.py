import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf
from engines.kokoro_gen import MODELS as KOKORO
from eval_ckpts import SEEDS, heldout_lines, lines_trained_on, real_reference, score_sample, summarize_tone
from heldout import split
from made_by import finetuned
from resemblyzer import VoiceEncoder
from training import load_records
from voice_scale import check_ends, decibels, mel_distance, on_scale, shortlist, ties

from explainer.checks import is_checked
from explainer.voice import batch_item, voice_item

ROOT = Path(__file__).resolve().parent
CLIPS = ROOT / "clips"
CKPTS = ROOT / "ckpts"
EVAL = ROOT / "generated" / "eval"
ONE_AT_A_TIME = {"KOKORO_JOBS": "1"}
OTHER_SPEAKERS = ("af_bella", "af_sarah", "am_adam", "am_michael", "bf_emma", "bf_isabella", "bm_george", "bm_lewis")
MEASURES = ("similarity", "mel_db")
RATE = 24000
MEL = {"n_fft": 1024, "hop_length": 256, "n_mels": 80, "fmin": 50, "fmax": 8000}


def ref_ids(item):
    return item.get("ref", "").split("+") if item.get("ref") else []


def checkpoint_problem(model):
    if model == "base":
        return None
    dataset, update = finetuned(model)
    if (CKPTS / dataset / f"trained_{update}.pt").is_file():
        return None
    version = dataset.removeprefix("mine_")
    fix = f"; make it with: explainer voice eval {version} --checkpoints {update}" if version != dataset else ""
    return f"there is no exported checkpoint trained_{update}.pt in ckpts/{dataset}/{fix}"


def voice_problem(item, clips, stock):
    if item["engine"] == "kokoro":
        return None if item["voice"] in stock else f"Kokoro has no voice called {item['voice']}"
    unknown = [clip for clip in ref_ids(item) if clip not in clips]
    if unknown:
        return f"there is no verified clip called {', '.join(unknown)}"
    return checkpoint_problem(item["model"]) if item["engine"] == "f5" else None


def check_voices(voices):
    train, held = split(CLIPS)
    if not (KOKORO / "voices-v1.0.bin").is_file():
        sys.exit("Kokoro, which provides the other speakers, isn't installed here; run: explainer setup --gpu")
    with np.load(KOKORO / "voices-v1.0.bin") as voices_file:
        stock = set(voices_file.files)
    clips = {row["id"] for row in train + held}
    for voice in voices:
        if problem := voice_problem(voice_item(voice), clips, stock):
            sys.exit(f"{voice} can't be compared: {problem}")


def run(script, *paths, log, settings=None):
    env = {**os.environ, **(settings or {})}
    env.pop("VIRTUAL_ENV", None)
    with open(log, "a") as f:
        code = subprocess.run([ROOT / script, *paths], stdout=f, stderr=subprocess.STDOUT, env=env).returncode
    if code:
        print("\n".join(log.read_text(errors="replace").splitlines()[-20:]), file=sys.stderr)
        sys.exit(f"{script} failed; its last output is above, and all of it is in {log}")


def generate(items, folder, settings=None):
    folder.mkdir(parents=True)
    (folder / "lines.json").write_text(json.dumps(items))
    run("run_pending.sh", folder / "lines.json", folder / "raw", log=folder / "log.txt", settings=settings)
    return folder / "raw"


def speak_lines(voice, lines, folder):
    seeds = SEEDS[:1] if voice_item(voice)["engine"] == "kokoro" else SEEDS
    takes = [(line["id"], take, seed) for line in lines for take, seed in enumerate(seeds, 1)]
    texts = {line["id"]: line["text"] for line in lines}
    items = [batch_item(f"{clip}_take{take}", texts[clip], voice, seed) for clip, take, seed in takes]
    raw = generate(items, folder, ONE_AT_A_TIME)
    run("check_pending.sh", folder / "lines.json", raw, folder / "samples", log=folder / "log.txt")
    usage = json.loads((raw / "usage.json").read_text())
    shutil.rmtree(raw)
    return [{"clip": clip, "take": take, "file": folder / "samples" / f"{clip}_take{take}.wav"} for clip, take, _ in takes], usage


def speak_as_others(lines, folder):
    items = [batch_item(f"{name}_{line['id']}", line["text"], f"kokoro:{name}") for name in OTHER_SPEAKERS for line in lines]
    raw = generate(items, folder)
    return [{"clip": line["id"], "take": name, "file": raw / f"{name}_{line['id']}.wav"} for name in OTHER_SPEAKERS for line in lines]


def mel_of(wav, sr):
    speech, _ = librosa.effects.trim(librosa.resample(wav, orig_sr=sr, target_sr=RATE), top_db=40)
    return decibels(librosa.feature.melspectrogram(y=speech, sr=RATE, **MEL))


class Scorer:
    def __init__(self, lines):
        self.encoder = VoiceEncoder()
        self.centroid = real_reference(self.encoder, CLIPS)[0]
        self.recordings = {line["id"]: mel_of(*sf.read(CLIPS / line["file"])) for line in lines}

    def score(self, samples):
        return [sample | self.measure(sample["file"], sample["clip"]) for sample in samples]

    def measure(self, path, clip):
        wav, sr = sf.read(path)
        similarity, pitch, tone = score_sample(self.encoder, self.centroid, wav, sr)
        distance = mel_distance(mel_of(wav, sr), self.recordings[clip])
        return {"similarity": similarity, "mel_db": distance, "pitch_spread": pitch, **tone}


def average(samples, key):
    return float(np.mean([sample[key] for sample in samples]))


def by_take(samples, key):
    return [average([s for s in samples if s["take"] == take], key) for take in dict.fromkeys(s["take"] for s in samples)]


def summary(samples, ends):
    tone_db, tone = summarize_tone(samples)
    scores = {key: on_scale(by_take(samples, key), *ends[key]) for key in MEASURES}
    return scores | {"pitch_spread": average(samples, "pitch_spread"), "tone_db": tone_db, "tone": tone}


def costs(samples, usage):
    audio = sum(sf.info(sample["file"]).duration for sample in samples)
    return {
        "lines_right": sum(is_checked(sample["file"]) for sample in samples),
        "lines_read": len(samples),
        "speed": audio / sum(usage["seconds"].values()),
        "peak_gpu_mib": usage["peak_gpu_mib"],
    }


def training_overlap(voice, lines):
    model = finetuned(voice_item(voice).get("model", ""))
    return {"trained_on": lines_trained_on(load_records(CKPTS / model[0]), lines)} if model else {}


def shown(samples, folder):
    return [sample | {"file": sample["file"].relative_to(folder).as_posix()} for sample in samples]


def main(name, voices):
    voices = list(dict.fromkeys(voices))
    lines = heldout_lines([clip for voice in voices for clip in ref_ids(voice_item(voice))])
    check_voices(voices)
    folder = EVAL / name
    print(f"comparing {len(voices)} voices on {len(lines)} held-out lines", flush=True)
    print("generating the other speakers", flush=True)
    others = speak_as_others(lines, folder / "other_speakers")
    spoken = {}
    for number, voice in enumerate(voices, 1):
        print(f"generating voice {number} of {len(voices)}: {voice}", flush=True)
        spoken[voice] = speak_lines(voice, lines, folder / voice.replace(":", "_"))
    print("scoring", flush=True)
    scorer = Scorer(lines)
    others = scorer.score(others)
    real = scorer.score([{"clip": line["id"], "take": line["id"], "file": CLIPS / line["file"]} for line in lines])
    ends = {key: (average(others, key), average(real, key)) for key in MEASURES}
    try:
        check_ends(*ends["similarity"])
    except ValueError as error:
        sys.exit(str(error))
    scored = {voice: scorer.score(samples) for voice, (samples, _) in spoken.items()}
    results = {
        voice: summary(scored[voice], ends) | costs(samples, usage) | training_overlap(voice, lines)
        for voice, (samples, usage) in spoken.items()
    }
    results = dict(sorted(results.items(), key=lambda found: -found[1]["similarity"]["points"]))
    measures = [{voice: found[key] for voice, found in results.items()} for key in MEASURES]
    report = {
        "lines": [{"clip": line["id"], "text": line["text"]} for line in lines],
        "seeds": list(SEEDS),
        "your_recordings": summary(real, ends),
        "voices": results,
        "other_speakers": summary(others, ends) | {"speakers": list(OTHER_SPEAKERS)},
        "ties": dict(zip(MEASURES, map(ties, measures))),
        "shortlist": shortlist(measures),
        "samples": {voice: shown(samples, folder) for voice, samples in scored.items()},
    }
    (folder / "results.json").write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
