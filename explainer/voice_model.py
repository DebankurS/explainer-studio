import csv
import json
import re
import signal
import subprocess
import sys

from explainer import config
from explainer.result import Result
from explainer.worker import TRAIN_NEXT, Failed, chosen_worker, compute, prepare, reported, stream

TAKE = re.compile(r"take id `([^`<>]+)`")
GPU = re.compile(r"^(\d+) %, (\d+) MiB, (\d+) MiB$", re.MULTILINE)
RUN = re.compile(r'^(\S+/\S+) has status "(?:KernelWorkerStatus\.)?(\w+)"', re.MULTILINE)
PROGRESS = {
    "epoch": (r"Epoch (\d+)/\d+", int),
    "epochs": (r"Epoch \d+/(\d+)", int),
    "update": (r"\bupdate=(\d+)", int),
    "loss": (r"\bloss=([\d.]+)", float),
}
USABLE = ("OK", "FREE")
DEFAULT_REFS = "s02+s05"


def kit():
    return config.ROOT / "voice_kit"


def python(script, *words):
    return stream([sys.executable, kit() / script, *words])


def record_command(session, take):
    return f"explainer voice record {session} {take}"


def takes_of(session):
    script = kit() / "sessions" / session / "script.md"
    if not script.is_file():
        raise Failed("no_such_session", f"There is no recording session called {session}.", f"explainer voice new {session}")
    return list(dict.fromkeys(TAKE.findall(script.read_text(encoding="utf-8"))))


def recorded(session, take):
    return (kit() / "sessions" / session / f"{take}.wav").exists()


def recorded_takes(session):
    folder = kit() / "sessions" / session
    if not folder.is_dir():
        takes_of(session)
    return sorted(path.stem for path in folder.glob("*.wav"))


def after_recording(session):
    if not (kit() / "sessions" / session / "script.md").is_file():
        return "explainer voice process"
    left = [take for take in takes_of(session) if not recorded(session, take)]
    return record_command(session, left[0]) if left else "explainer voice process"


@reported("voice new")
def new_session(name, packs=None, talk=None, prompts=None):
    options = [("--packs", packs), ("--talk", talk), ("--prompts", prompts)]
    code, said, last = python("new_session.py", name, *(word for option, value in options if value is not None for word in (option, value)))
    if code:
        raise Failed("session_not_made", f"The session {name} wasn't made: {last}.", problems=[{"problem": last}])
    takes = takes_of(name)
    return Result(
        True,
        "voice new",
        message=f"Made the session {name} with {len(takes)} takes to record. {last[0].upper()}{last[1:]}.",
        files=[str(kit() / "sessions" / name / "script.md")],
        next=after_recording(name),
        details={"session": name, "takes": takes},
    )


def run_recorder(*words):
    before = signal.signal(signal.SIGINT, lambda *_: None)
    try:
        return subprocess.run([sys.executable, str(kit() / "record.py"), *words], cwd=config.ROOT, stdout=2).returncode
    finally:
        signal.signal(signal.SIGINT, before)


def written(session, name):
    path = kit() / "sessions" / session / name
    return path.stat().st_mtime_ns if path.is_file() else None


def report_of(session, take):
    path = kit() / "sessions" / session / f"{take}.qc.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


@reported("voice record")
def record(session, take=None, choose_mic=False, person=False):
    takes = takes_of(session)
    if take and take not in takes:
        raise Failed("no_such_take", f"{session} has no take called {take}. Its takes are: {', '.join(takes)}.", after_recording(session))
    take = take or next((name for name in takes if not recorded(session, name)), None)
    if not take:
        message = f"Every take of {session} is recorded. To record one again, name it."
        return Result(True, "voice record", message=message, next="explainer voice process", details={"session": session, "take": None})
    again = record_command(session, take)
    if not person:
        raise Failed("needs_a_person", f"Recording {take} needs a person at the keyboard, in a terminal.", again)
    before = written(session, f"{take}.wav")
    code = run_recorder(session, take, *(["--choose-mic"] if choose_mic else []))
    if code and written(session, f"{take}.wav") == before:
        raise Failed("not_recorded", f"No new recording was kept as {take}. The reason is above.", again)
    return Result(
        True,
        "voice record",
        message=f"Recorded {take} of {session}.",
        files=[str(kit() / "sessions" / session / f"{take}.wav")],
        next=after_recording(session),
        details={"session": session, "take": take, "report": report_of(session, take)},
    )


@reported("voice record")
def check_take(session, take, choose):
    take = take or choose(recorded_takes(session))
    folder = kit() / "sessions" / session
    if not (folder / f"{take}.wav").exists():
        raise Failed("no_such_take", f"There is no recording called {take} in {session}.", record_command(session, take))
    before = written(session, f"{take}.qc.json")
    code, said, last = python("record.py", session, take, "--check")
    if written(session, f"{take}.qc.json") == before:
        raise Failed("check_failed", f"{take} couldn't be checked: {last}.", problems=[{"problem": last}])
    report = report_of(session, take)
    return Result(
        not code,
        "voice record",
        reason="take_blocked" if code else None,
        message=f"{take} of {session}: {said.strip()}",
        problems=[{"problem": blocked} for blocked in report["block"]],
        files=[str(folder / f"{take}.wav")],
        next=record_command(session, take) if code else after_recording(session),
        details={"session": session, "take": take, "report": report},
    )


@reported("voice process")
def process(fresh=False):
    code, said, last = python("process.py", *(["--fresh"] if fresh else []))
    if code:
        raise Failed("process_failed", "The recordings weren't all processed. The reason is above.", problems=[{"problem": last}])
    manifest = kit() / "clips/manifest.csv"
    if last == "no clips found" or not manifest.exists():
        return Result(
            True,
            "voice process",
            message="No clips were made: nothing is recorded yet, or no sentence could be used.",
            next="record a take, then run: explainer voice process",
        )
    with open(manifest, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    made, usable = [row for row in rows if row["file"]], [row for row in rows if row["status"] in USABLE]
    problems = [
        {"clip": row["id"], "status": row["status"], "text": row["text"], "heard": row["heard"]}
        for row in rows
        if row["status"] not in USABLE
    ]
    minutes = round(sum(float(row["duration"]) for row in usable) / 60, 1)
    message = f"{len(usable)} of {len(made)} clips are ready for training, {minutes} minutes."
    if problems:
        message += " These sentences aren't used; record them again to add them:"
    return Result(
        True,
        "voice process",
        message=message,
        problems=problems,
        files=[str(manifest)],
        next=TRAIN_NEXT,
        details={
            "clips": len(made),
            "usable": len(usable),
            "minutes": minutes,
            "boomy": sum(1 for row in rows if row.get("tone") == "block"),
        },
    )


@reported("voice train")
def train(version, epochs=300):
    kind = chosen_worker()
    manifest = kit() / "clips/manifest.csv"
    if manifest.exists():
        code, _, last = python("take_check.py", "--check-manifest", manifest)
        if code:
            raise Failed("clips_refused", "The clips can't be used for training. The reason is above.", problems=[{"problem": last}])
    after, _ = prepare(kind)
    code, _, last = compute("train", version, epochs)
    if code:
        raise Failed("training_failed", f"Training {version} didn't start. The reason is above.", problems=[{"problem": last}])
    return Result(
        True,
        "voice train",
        message="\n".join([f"Training {version} has started. It goes on in the background.", after, last]),
        next=f"explainer voice status {version}",
        details={"version": version, "epochs": epochs},
    )


def eval_command(version, checkpoints):
    return f"explainer voice eval {version} --checkpoints {' '.join(map(str, checkpoints[-3:]))}"


def ask_worker(verb, *words):
    code, said, last = compute(verb, *words, quiet=True)
    if code:
        raise Failed("status_failed", "The GPU worker didn't answer. The reason is above.", problems=[{"problem": last}])
    return said


def newest_version():
    versions = ask_worker("versions").split()
    if not versions:
        raise Failed("nothing_trained", "No voice has been trained on this GPU worker yet.", "explainer voice train v2")
    return versions[0]


def numbered(kind, names):
    return sorted({int(found[1]) for name in names if (found := re.fullmatch(rf"{kind}_(\d+)\.pt", name.strip()))})


def training_progress(version):
    said = ask_worker("status", version)
    gpus = [dict(zip(("busy_percent", "memory_used_mib", "memory_total_mib"), map(int, found))) for found in GPU.findall(said)]
    progress = {key: kind(found[1]) for key, (pattern, kind) in PROGRESS.items() if (found := re.search(pattern, said))}
    names = said.splitlines()
    saved = {"checkpoints": numbered("model", names), "exported": numbered("trained", names)}
    return {"version": version, "gpus": gpus, **progress, **saved}


def describe_training(details):
    version, saved = details["version"], details["checkpoints"]
    parts = [f"epoch {details['epoch']} of {details['epochs']}"] if "epoch" in details else []
    parts += [f"{name} {details[name]}" for name in ("update", "loss") if name in details]
    lines = [f"{version}: {', '.join(parts) or 'no progress to show yet'}."]
    for gpu in details["gpus"]:
        used, total = (gpu[key] / 1024 for key in ("memory_used_mib", "memory_total_mib"))
        lines.append(f"GPU: {gpu['busy_percent']}% busy, {used:.1f} of {total:.1f} GB in use.")
    if parts and details["gpus"] and not any(gpu["busy_percent"] for gpu in details["gpus"]):
        lines.append("The GPU was idle just now, which usually means that training has ended.")
    if saved or not details["exported"]:
        lines.append(f"Checkpoints: {', '.join(map(str, saved)) or 'none saved yet'}.")
    if details["exported"]:
        lines.append(f"Exported, ready to narrate with: {', '.join(map(str, details['exported']))}.")
    return "\n".join(lines)


def kaggle_runs(said):
    runs = []
    for line in filter(None, map(str.strip, said.splitlines())):
        if found := RUN.match(line):
            runs.append({"run": found[1], "status": found[2].lower()})
        elif runs:
            runs[-1]["reason"] = " ".join(filter(None, [runs[-1].get("reason"), line]))
    return runs


def finished(details):
    if details["gpus"]:
        ended = not any(gpu["busy_percent"] for gpu in details["gpus"])
    else:
        ended = "epoch" in details and details["epoch"] == details["epochs"]
    return ended and bool(details["checkpoints"])


@reported("voice status")
def status(version=None):
    kind = chosen_worker()
    version = version or newest_version()
    following = f"explainer voice status {version}"
    if kind == "kaggle":
        runs = kaggle_runs(ask_worker("status", version))
        shown = [f"{version} on Kaggle:", *(f"  {run['run']}: {', '.join(list(run.values())[1:])}" for run in runs)]
        message = "\n".join(shown) if runs else f"{version} has no runs on Kaggle yet."
        if any(run["status"] == "complete" for run in runs):
            following = f"explainer voice eval {version}"
        return Result(True, "voice status", message=message, next=following, details={"version": version, "runs": runs})
    details = training_progress(version)
    if finished(details):
        following = eval_command(version, details["checkpoints"])
    return Result(True, "voice status", message=describe_training(details), next=following, details=details)


def saved_checkpoints(kind, version):
    if kind != "kaggle":
        return training_progress(version)["checkpoints"]
    print("Downloading the checkpoints of the finished Kaggle runs, to list them.", file=sys.stderr, flush=True)
    code, _, last = compute("fetch", version)
    if code:
        raise Failed("status_failed", "The checkpoints couldn't be downloaded. The reason is above.", problems=[{"problem": last}])
    return numbered("trained", [path.name for path in (kit() / "ckpts" / f"mine_{version}").glob("*.pt")])


def list_checkpoints(kind, version):
    saved = saved_checkpoints(kind, version)
    if not saved:
        raise Failed("no_checkpoints", f"{version} has no saved checkpoints yet.", f"explainer voice status {version}")
    return Result(
        True,
        "voice eval",
        message=f"Nothing was scored yet. {version} has these checkpoints: {', '.join(map(str, saved))}.\nChoose the ones to score, for example the last ones as shown below. Each one takes a while.",
        next=eval_command(version, saved),
        details={"version": version, "checkpoints": saved},
    )


def scores_in(path):
    if not path.is_file():
        return {}
    checkpoints = json.loads(path.read_text(encoding="utf-8"))["checkpoints"]
    return {name: {key: value for key, value in found.items() if key != "samples"} for name, found in checkpoints.items()}


@reported("voice eval")
def evaluate(version, checkpoints=None, refs=None):
    kind = chosen_worker()
    if not checkpoints:
        return list_checkpoints(kind, version)
    for words, env in ((("eval", version, *checkpoints), {"VK_REFS": refs} if refs else None), (("fetch", version), None)):
        code, _, last = compute(*words, env=env)
        if code:
            raise Failed("eval_failed", f"{version} couldn't be scored. The reason is above.", problems=[{"problem": last}])
    results = kit() / "generated/eval" / f"mine_{version}" / "results.json"
    scores = scores_in(results)
    lines = [f"  {name}: similarity {score['similarity']:.4f}" for name, score in scores.items()]
    return Result(
        True,
        "voice eval",
        message="\n".join([f"Scored {version}. The samples are in voice_kit/generated/eval/mine_{version}/.", *lines]),
        files=[str(results)] if scores else [],
        next=f"listen to the samples, then set EXPLAINER_VOICE=mine:ft{version}-<N>:{refs or DEFAULT_REFS}:tuned in config.env",
        details={"version": version, "scores": scores},
    )
