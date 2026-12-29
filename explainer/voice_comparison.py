import json
from datetime import datetime

from explainer.result import Result
from explainer.voice_model import kit
from explainer.worker import Failed, chosen_worker, compute, reported

MEASURES = {"similarity": "similarity", "mel_db": "mel match"}
HEADINGS = ("", "similarity", "raw", "mel match", "raw", "pitch", "tone", "words", "speed", "GPU memory")


def scaled(score):
    middle, low, high = (round(score[key]) for key in ("points", "low", "high"))
    return str(middle) if low == high else f"{middle} ({low} to {high})"


def spent(found):
    if "speed" not in found:
        return ["", "", ""]
    memory = found["peak_gpu_mib"]
    used = "not measured" if memory is None else f"{memory / 1024:.1f} GB" if memory else "none (CPU)"
    return [f"{found['lines_right']} of {found['lines_read']}", f"{found['speed']:.1f}x", used]


def row(name, found):
    similarity, mel = found["similarity"], found["mel_db"]
    tone = "n/a" if found["tone_db"] is None else f"{found['tone_db']:+.1f} dB {found['tone']}"
    measured = [scaled(similarity), f"{similarity['raw']:.3f}", scaled(mel), f"{mel['raw']:.1f} dB"]
    return [name, *measured, f"{found['pitch_spread']:.1f}", tone, *spent(found)]


def table(report):
    voices = [row(name, found) for name, found in report["voices"].items()]
    rows = [list(HEADINGS), row("your recordings", report["your_recordings"]), *voices, row("other speakers", report["other_speakers"])]
    widths = [max(map(len, column)) for column in zip(*rows)]
    return ["  ".join(cell.ljust(width) for cell, width in zip(cells, widths)).rstrip() for cells in rows]


def tie_line(report, measure):
    pairs = [f"{a} and {b}" for a, b in report["ties"][measure]]
    return f"Ties on {MEASURES[measure]} (the difference is within the spread between takes): {'; '.join(pairs) or 'none'}."


def training_lines(report):
    for voice, found in report["voices"].items():
        if found.get("trained_on"):
            yield f"{voice} was trained on {', '.join(found['trained_on'])}, which favours it."
        elif "trained_on" in found and found["trained_on"] is None:
            yield f"{voice} has no complete run record, so it may have been trained on these lines, which would favour it."


def describe(report):
    return "\n".join(
        [
            f"Compared {len(report['voices'])} voices on {len(report['lines'])} held-out lines. 0 is other speakers, 100 is your own recordings.",
            "",
            *table(report),
            "",
            *(tie_line(report, measure) for measure in MEASURES),
            *training_lines(report),
            f"Worth a listen: {', '.join(report['shortlist'])}.",
            "The scores only make this shortlist. Choose by ear.",
        ]
    )


@reported("voice eval")
def compare(voices):
    chosen_worker()
    name = f"compare-{datetime.now():%Y%m%d-%H%M%S}"
    code, _, last = compute("compare", name, *voices)
    results = kit() / "generated/eval" / name / "results.json"
    if code or not results.is_file():
        raise Failed("eval_failed", "The voices couldn't be compared. The reason is above.", problems=[{"problem": last}])
    report = json.loads(results.read_text(encoding="utf-8"))
    del report["samples"]
    return Result(
        True,
        "voice eval",
        message=describe(report),
        files=[str(results)],
        next=f"listen to the samples in voice_kit/generated/eval/{name}/, then set EXPLAINER_VOICE=<voice> in config.env",
        details=report,
    )
