import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

from made_by import every_voice, voice_id

from explainer.checks import is_checked, made_by
from explainer.voice import LOCAL_ENGINES

COMPUTE_SH = Path(__file__).resolve().parents[1] / "scripts" / "compute.sh"
UNREACHABLE = 255
OLD_VERSION = 3
OFF = "the GPU worker is off"
NO_ANSWER = "the GPU worker couldn't answer"
NO_WORKER = "no GPU worker is set up"
NO_BASH = "asking the GPU worker needs bash, which isn't available here"
MISSING = "a file is missing"
WHAT_TO_DO = {
    OFF: "turn the machine on",
    NO_ANSWER: "fix the problem shown above",
    NO_WORKER: "set one up",
    NO_BASH: "install it (on Windows, use WSL2)",
    MISSING: "put the file back",
}
TRAINED = "the trained voice"
NAMES = {
    "checkpoint": TRAINED,
    "vocab": TRAINED,
    "script": "the script of the voice engine",
    "lock": "the list of packages of the voice engine",
    "model": "the voice model",
    "voices": "the file with Kokoro's voices",
    "kokoro-onnx": "the version of kokoro-onnx",
    "onnxruntime": "the version of onnxruntime",
}


def plain(part):
    kind, _, clip = part.partition(":")
    if clip:
        return f"the reference clip {clip}" if kind == "clip" else f"the text of the reference clip {clip}"
    return NAMES.get(part, part)


def listed(names):
    *rest, last = dict.fromkeys(plain(name) for name in names)
    return f"{', '.join(rest)} and {last}" if rest else last


def ask_worker(pending, compute):
    if compute not in ("ssh", "local"):
        return None, NO_BASH if compute == "no-bash" else NO_WORKER
    run = subprocess.run(["bash", str(COMPUTE_SH), "made-by", str(pending)], stdout=subprocess.PIPE, text=True)
    if compute == "ssh" and run.returncode == UNREACHABLE:
        return None, OFF
    if run.returncode == OLD_VERSION:
        sys.exit(
            "The GPU worker isn't set up for narration, or has an older version of this project."
            " Run explainer setup --gpu, then narrate again. Nothing was narrated."
        )
    try:
        return json.loads(run.stdout.splitlines()[-1]), MISSING
    except (IndexError, ValueError):
        return None, NO_ANSWER


def stop_if_worker_is_behind(here, there):
    behind = [part for voice in here for part, value in here[voice].items() if there[voice].get(part) != value]
    if behind:
        sys.exit(
            f"Changed on this computer, but not yet on the GPU worker: {listed(behind)}."
            " Run explainer setup --gpu, then narrate again. Nothing was narrated."
        )


def compare(items, voice_dir, now):
    todo, reasons, unknown = [], Counter(), []
    for item in items:
        wav, current = Path(voice_dir) / f"{item['key']}.wav", now[voice_id(item)]
        if not is_checked(wav):
            todo.append(item)
            continue
        before = made_by(wav)
        changed = [part for part, value in current.items() if before.get(part) != value]
        if not before:
            reasons["there is no note yet of what made them"] += 1
        elif changed:
            reasons[f"{listed(changed)} changed"] += 1
        else:
            unknown += [part for part in before if part not in current]
            continue
        todo.append(item)
    return todo, reasons, unknown


def couldnt_check(unknown, why):
    what = listed(unknown)
    did = "retrained it" if what == TRAINED else "changed them" if " and " in what else "changed it"
    return f"Couldn't check whether {what} changed, because {why}. If you {did}, {WHAT_TO_DO[why]} and narrate again."


def main(pending_path, voice_dir, worker="", fresh="", here=""):
    pending = Path(pending_path)
    items = json.loads(pending.read_text())
    now, why = every_voice(items, repo=True), MISSING
    if worker:
        there, why = ask_worker(pending, worker)
        if there:
            stop_if_worker_is_behind(now, there)
            now = there
    todo, reasons, unknown = (items, {}, []) if fresh else compare(items, voice_dir, now)
    for reason, count in reasons.items():
        print(f"{count} line{'' if count == 1 else 's'} again: {reason}", flush=True)
    if todo and why in (OFF, NO_ANSWER):
        instead = f"make it on this computer once: {here}." if here else "leave out --remote to make it on this computer."
        instead = f" Or {instead}" if items[0]["engine"] in LOCAL_ENGINES else ""
        sys.exit(f"New audio is needed, but {why}. {WHAT_TO_DO[why].capitalize()}, then narrate again.{instead} Nothing was narrated.")
    if unknown:
        print(couldnt_check(unknown, why), flush=True)
    (Path(voice_dir) / "made_by.json").write_text(json.dumps(now, indent=1))
    if todo:
        pending.write_text(json.dumps(todo, indent=1))
    else:
        pending.unlink()


if __name__ == "__main__":
    main(*sys.argv[1:6])
