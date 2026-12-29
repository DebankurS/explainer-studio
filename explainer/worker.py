import codecs
import csv
import os
import re
import subprocess
import sys
import threading

from explainer import config
from explainer.result import Result
from explainer.setup import find, worker

NO_WORKER = "set GPU_HOST in config.env (or COMPUTE=local or COMPUTE=kaggle), then run the command again"
TRAIN_NEXT = "choose a version that doesn't exist yet, then run: make train version=<version>"
CLEANUP_SECONDS = 10
BAR = 30
TRY_AGAIN = "correct what the text above names, then run the command again"


class Failed(Exception):
    def __init__(self, reason, message, next_step=TRY_AGAIN, problems=()):
        super().__init__(message)
        self.reason, self.next_step, self.problems = reason, next_step, list(problems)


def reported(command):
    def report(function):
        def run(*args, **options):
            try:
                return function(*args, **options)
            except Failed as error:
                return Result(False, command, reason=error.reason, message=str(error), problems=error.problems, next=error.next_step)

        return run

    return report


def last_line(text):
    lines = [line.strip() for line in text.replace("\r", "\n").splitlines()]
    return next((line for line in reversed(lines) if line), "")


class ProgressBars:
    def __init__(self):
        self.rest, self.unfinished = "", False

    def __call__(self, text):
        *lines, self.rest = (self.rest + text).split("\n")
        for line in lines:
            show(self.drawn(line))

    def drawn(self, line):
        found = re.fullmatch(r"PROGRESS (\S+) (\d+) (\d+)\s*", line)
        if found:
            done, total = int(found[2]), int(found[3])
            full = BAR * done // total if total else BAR
            self.unfinished = done < total
            return f"\r  {found[1]:<9} {'█' * full}{'░' * (BAR - full)} {done}/{total}" + ("" if self.unfinished else "\n")
        before = "\n" if self.unfinished else ""
        self.unfinished = False
        return f"{before}{line}\n"


def show(text):
    print(text, end="", file=sys.stderr, flush=True)


def copy(source, kept, shown):
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    while data := source.read1():
        text = decoder.decode(data)
        kept.append(text)
        if shown:
            shown(text)


def stream(command, env=None, quiet=False, shown=show):
    settings = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1", **(env or {})}
    settings.pop("VIRTUAL_ENV", None)
    process = subprocess.Popen(
        [str(part) for part in command],
        cwd=config.ROOT,
        env=settings,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE if quiet else subprocess.STDOUT,
    )
    said, errors = [], []
    readers = [threading.Thread(target=copy, args=(process.stdout, said, None if quiet else shown), daemon=True)]
    if quiet:
        readers.append(threading.Thread(target=copy, args=(process.stderr, errors, show), daemon=True))
    for reader in readers:
        reader.start()
    try:
        code = process.wait()
    except BaseException:
        try:
            process.wait(timeout=CLEANUP_SECONDS)
        except BaseException:
            process.terminate()
            process.wait()
        raise
    for reader in readers:
        reader.join(timeout=5)
    said = "".join(said)
    return code, said, last_line("".join(errors)) or last_line(said)


def compute(*words, env=None, quiet=False):
    return stream([find("bash"), config.ROOT / "scripts/compute.sh", *words], env, quiet)


def worker_kind():
    if os.name == "nt" or not find("bash"):
        fix = "install bash (on Windows, run this inside WSL2), then run the command again"
        raise Failed("bash_missing", "GPU work needs bash, and it isn't installed.", fix)
    shown, wrong = worker()
    if wrong:
        raise Failed(
            "worker_not_usable", f"The GPU worker can't be used: {wrong['problem']}.", f"{wrong['fix']}, then run the command again"
        )
    return shown.split()[0]


def chosen_worker():
    kind = worker_kind()
    if kind == "none":
        raise Failed("no_worker", "No GPU worker is set up.", NO_WORKER)
    return kind


def clips_on_this_computer():
    manifest = config.ROOT / "voice_kit/clips/manifest.csv"
    if not manifest.exists():
        return None
    with open(manifest, encoding="utf-8", newline="") as f:
        return sum(1 for row in csv.DictReader(f) if row.get("file"))


def replacements(kind):
    count = clips_on_this_computer()
    if kind == "local":
        return ["Training reads voice_kit/clips/ on this computer, so no clips are replaced."] * 2
    if kind == "kaggle":
        end = "a new version of your private Kaggle dataset (or its first one)"
        return f"The verified clips on this computer will become {end}.", f"The verified clips on this computer are now {end}."
    if count is None:
        return ["There are no voice clips on this computer, so the ones on the GPU worker stay as they are."] * 2
    end = f"replaced by the {count} on this computer (voice_kit/clips/)."
    return f"All voice clips on the GPU worker will be {end}", f"All voice clips on the GPU worker were {end}"


def prepare(kind):
    before, after = replacements(kind)
    print(before, file=sys.stderr, flush=True)
    code, _, last = compute("setup")
    if code:
        raise Failed("worker_setup_failed", "The GPU worker couldn't be set up. The reason is above.", problems=[{"problem": last}])
    return after, last


@reported("setup")
def setup_gpu():
    after, last = prepare(chosen_worker())
    return Result(True, "setup", message="\n".join(["The GPU worker is ready.", after, last]), next=TRAIN_NEXT)
