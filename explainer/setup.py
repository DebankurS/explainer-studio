import os
import platform
import re
import shutil
import subprocess
from pathlib import Path

from explainer import config
from explainer.result import Result
from explainer.shortcut import shortcut
from voice_kit import downloads

AGAIN = "uv run explainer setup"
EVERY_VIDEO = "every video"
RECORDINGS = "voice recordings"
SHORTCUT = "typing just explainer"
MANIM = "Manim videos"
REMOTION = "Remotion videos"
MODELS = {"whisper": "Whisper", "kokoro": "Kokoro", "kokoro-voices": "Kokoro's voices"}
DENOISER = {"deep-filter": "The denoiser"}
TEX_FOLDER = "/Library/TeX/texbin"
WSL_FOLDER = "/usr/lib/wsl/lib"
KERNEL = Path("/proc/version")
NODE_VERSIONS = "20.19, 22.13, 24 or newer"
INSTALL = {
    "ffmpeg": {"brew": "brew install ffmpeg", "apt": "sudo apt install ffmpeg", "page": "https://ffmpeg.org/download.html"},
    "whisper-cli": {
        "brew": "brew install whisper.cpp",
        "apt": "sudo apt install git cmake build-essential"
        " && { [ -d ~/whisper.cpp ] || git clone --depth 1 --branch v1.9.6 https://github.com/ggml-org/whisper.cpp ~/whisper.cpp; }"
        " && cmake -S ~/whisper.cpp -B ~/whisper.cpp/build -DCMAKE_BUILD_TYPE=Release"
        " && cmake --build ~/whisper.cpp/build -j --target whisper-cli"
        " && sudo ln -sf ~/whisper.cpp/build/bin/whisper-cli /usr/local/bin/whisper-cli",
        "page": "https://github.com/ggml-org/whisper.cpp",
    },
    "LaTeX": {
        "brew": "brew install --cask mactex",
        "apt": "sudo apt install texlive-latex-extra texlive-fonts-extra dvisvgm",
        "page": "https://tug.org/texlive/",
    },
    "Node.js": {"brew": "brew install node", "page": "https://nodejs.org"},
}


def problem(what, needed_for, fix):
    return {"problem": what, "needed for": needed_for, "fix": fix}


def find(program, folder=None):
    return shutil.which(program, path=os.pathsep.join([os.environ.get("PATH", os.defpath), *([folder] if folder else [])]))


def how_to_install(tool):
    ways = INSTALL[tool]
    if platform.system() == "Darwin":
        first = "" if find("brew") else "install Homebrew from https://brew.sh, then "
        return f"{first}run: {ways['brew']}"
    if platform.system() == "Linux" and "apt" in ways and find("apt-get"):
        return f"run: {ways['apt']}"
    return f"install it from {ways['page']}"


def settings_file(check, again):
    if config.CONFIG_FILE.exists():
        return "config.env", []
    if check:
        return "none yet", [problem("config.env doesn't exist yet", EVERY_VIDEO, f"run: {again}")]
    shutil.copyfile(config.ROOT / "config.example.env", config.CONFIG_FILE)
    return "created config.env", []


def models(wanted, check, again):
    kit = config.ROOT / "voice_kit"
    ready, problems = [], []
    for name, label in wanted.items():
        needed_for = RECORDINGS if name in DENOISER else EVERY_VIDEO
        try:
            if not check:
                downloads.get(name, kit)
            elif not downloads.have(name, kit):
                problems.append(problem(f"{label} isn't downloaded yet", needed_for, f"run: {again}"))
                continue
            ready.append(label)
        except downloads.NotReady as error:
            problems.append(problem(error.problem, needed_for, error.fix))
    return ready, problems


def node_version():
    node = find("node")
    if not node:
        return ""
    shown = subprocess.run([node, "--version"], stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace").stdout
    return shown.strip().removeprefix("v")


def node_works(version):
    numbers = re.match(r"(\d+)\.(\d+)", version)
    if not numbers:
        return False
    major, minor = map(int, numbers.groups())
    return major >= 24 or (major, minor >= 19) == (20, True) or (major, minor >= 13) == (22, True)


def tools():
    ready, problems = [], []
    for tool, programs, folder, needed_for in (
        ("ffmpeg", ("ffmpeg", "ffprobe"), None, EVERY_VIDEO),
        ("whisper-cli", ("whisper-cli",), None, EVERY_VIDEO),
        ("LaTeX", ("latex", "dvisvgm"), TEX_FOLDER, MANIM),
        ("Node.js", ("node", "npm"), None, REMOTION),
    ):
        missing = [program for program in programs if not find(program, folder)]
        version = node_version() if tool == "Node.js" and not missing else ""
        if missing:
            detail = f" completely: {' and '.join(missing)} is missing" if len(missing) < len(programs) else ""
            problems.append(problem(f"{tool} isn't installed{detail}", needed_for, how_to_install(tool)))
        elif tool == "Node.js" and not node_works(version):
            what = f"Node.js {version or '(unknown version)'} doesn't work here; the version must be {NODE_VERSIONS}"
            problems.append(problem(what, needed_for, how_to_install(tool)))
        else:
            ready.append(f"{tool} {version}".strip())
    return ready, problems


def worker():
    bash = find("bash")
    if not bash:
        return "unknown, because bash isn't installed and GPU work needs it", None
    done = subprocess.run(
        [bash, str(config.ROOT / "scripts/compute.sh"), "info"],
        cwd=config.ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    if done.returncode:
        what = (done.stderr.strip().splitlines() or ["scripts/compute.sh info failed"])[-1]
        return "not usable", problem(what, "GPU work", "correct COMPUTE, GPU_HOST and GPU_RUNTIME in config.env")
    return done.stdout.strip().removeprefix("compute: "), None


def remote(worker_shown):
    try:
        on = config.always_remote(config.CONFIG_FILE)
    except ValueError as error:
        return False, [problem(str(error), EVERY_VIDEO, f"set {config.REMOTE} to yes or no in config.env")]
    if on and not worker_shown.startswith("ssh"):
        what = f"{config.REMOTE}=yes needs a GPU worker over SSH, and the worker is: {worker_shown.partition(' (')[0]}"
        return False, [problem(what, EVERY_VIDEO, f"set GPU_HOST in config.env, or {config.REMOTE}=no")]
    return on, []


def voices(worker_shown, always_there=False):
    from explainer.voice import LOCAL_ENGINES, STARTER_VOICE, voice_item

    settings = config.load_config(config.CONFIG_FILE)
    lines, problems = [], []
    for label, key, needed_for in (
        ("Voice", "EXPLAINER_VOICE", EVERY_VIDEO),
        ("Publish voice", "EXPLAINER_PUBLISH_VOICE", "the publish voice"),
    ):
        voice = settings.get(key, STARTER_VOICE)
        try:
            local = voice_item(voice)["engine"] in LOCAL_ENGINES
        except (ValueError, IndexError):
            lines.append(f"{label}: {voice} (not a voice)")
            problems.append(problem(f"{key}={voice} isn't a voice", needed_for, f"set it in config.env, for example {key}={STARTER_VOICE}"))
            continue
        lines.append(f"{label}: {voice} (runs on {'this computer' if local and not always_there else 'the GPU worker'})")
        if not local and not worker_shown.startswith(("ssh", "local")):
            fix = f"set GPU_HOST in config.env, or use a voice that runs here: {key}={STARTER_VOICE}"
            problems.append(problem(f"{voice} needs a GPU worker, and none is set up for narration", needed_for, fix))
    return lines, problems


def wsl2():
    if not KERNEL.exists() or "microsoft" not in KERNEL.read_text(encoding="utf-8", errors="replace").lower():
        return []
    card, program = "", find("nvidia-smi", WSL_FOLDER)
    if program:
        query = [program, "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"]
        done = subprocess.run(query, stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace")
        card = "" if done.returncode else done.stdout.strip().partition("\n")[0]
    lines = [f"WSL2: {card or 'no graphics card found (install the NVIDIA driver on Windows, not inside WSL)'}"]
    if config.ROOT.as_posix().startswith("/mnt/"):
        lines.append("WSL2: this repo is under /mnt/; it is faster in the WSL filesystem (~/...)")
    return lines


def headline(problems):
    needed = {found["needed for"] for found in problems}
    if needed & {EVERY_VIDEO, RECORDINGS}:
        return False, "This computer isn't ready yet."
    working = [style for style in (MANIM, REMOTION) if style not in needed]
    stopped = [style.removesuffix(" videos") for style in (MANIM, REMOTION) if style in needed]
    can = f"{', '.join(working)} and voice-overs" if working else "voice-overs"
    wont = f" {' and '.join(stopped)} videos won't work until the tools below are installed." if stopped else ""
    return True, f"This computer is ready to make {can}.{wont}"


def setup(check=False, training=False, models_only=False):
    again = f"{AGAIN}{' --training' if training else ''}"
    settings, problems = (None, []) if models_only else settings_file(check, again)
    ready, found = models({**MODELS, **(DENOISER if training else {})}, check, again)
    problems += found
    shown = f"{', '.join(ready) or 'none yet'}{' (in voice_kit/)' if ready else ''}"
    lines, start = [f"Models: {shown}"], "uv run explainer"
    if not models_only:
        installed, missing = tools()
        worker_shown, wrong = worker()
        always_there, wrong_setting = remote(worker_shown)
        voice_lines, unusable = voices(worker_shown, always_there)
        shortcut_shown, broken = shortcut(config.ROOT, again, check)
        problems += [*missing, *unusable, *wrong_setting, *([wrong] if wrong else [])]
        problems += [problem(broken[0], SHORTCUT, broken[1])] if broken else []
        start = start if broken or shortcut_shown.startswith("none") else "explainer"
        always = f", for every command that can use it ({config.REMOTE}=yes)" if always_there else ""
        lines = [f"Settings: {settings}", *lines, f"Tools: {', '.join(installed) or 'none yet'}"]
        lines += [*voice_lines, f"GPU worker: {worker_shown}{always}", *wsl2(), f"Shortcut: {shortcut_shown}"]
    ok, summary = headline(problems)
    if models_only:
        summary = "The models are ready." if ok else "Some models aren't ready."
    only_setup = all(found["fix"] == f"run: {again}" for found in problems)
    return Result(
        ok,
        "setup",
        reason=None if ok else "setup_incomplete",
        message="\n".join([summary, *lines]),
        problems=problems,
        next=f"{start} new <name>" if ok else again if only_setup else f"fix the listed problems, then run: {again}",
    )
