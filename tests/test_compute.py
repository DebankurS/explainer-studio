import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from test_narrate import until

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "tests" / "compute_commands.txt"

pytestmark = pytest.mark.skipif(os.name != "posix", reason="needs bash")

STAND_IN = """
import os, shlex, sys
from pathlib import Path

name, args, root = Path(sys.argv[0]).name, sys.argv[1:], Path(os.environ["ROOT"])
if name == "bash" and not args[0].endswith("/setup.sh"):
    os.execv(os.environ["REAL_BASH"], ["bash", *args])
if name == "uname":
    sys.exit(print("Linux"))
if name == "git":
    sys.exit(print("c0ff1e"))
if name == "realpath":
    sys.exit(print(os.path.realpath(args[-1])))


def log(line):
    with open(os.environ["LOG"], "a") as f:
        f.write(line.replace("\\n", "\\n  ") + "\\n")


def fail_if_asked():
    part, _, code = os.environ.get("FAIL", "").partition("=")
    if name != "rsync" and part and part in " ".join([name, *args]):
        print("warning: about to stop", flush=True)
        sys.exit(int(code))


def read_input():
    if name == "python3":
        return
    if name == "ssh" and "worker_queue.py --lane" in args[-1]:
        return print("QUEUE started", flush=True)
    if name == "bash":
        return log(f"  < a script that ends with: {Path(args[0]).read_text().splitlines()[-1]}")
    if name == "ssh" or "made_by.py" in args:
        lines = [] if sys.stdin.isatty() else sys.stdin.read().splitlines()
        if lines:
            log("  < " + (lines[0] if len(lines) == 1 else f"a script that ends with: {lines[-1]}"))


def container():
    settings, options, folder = {}, [], None
    words = iter(args[1:])
    for word in words:
        if word == "-e":
            key, _, value = next(words).partition("=")
            settings[key] = value
        elif word in ("--gpus", "--user", "-v", "-w", "--name", "--cpu-shares"):
            options += [word, next(words)]
            if options[-1].endswith(":/workspace"):
                folder = options[-1].removesuffix(":/workspace")
        elif word.startswith("-"):
            options.append(word)
        else:
            break
    log(shlex.join(["docker", "run", *options, word]))
    command = [part.replace("/opt/vk/venv/bin/", "") for part in words]
    kept = {key: os.environ[key] for key in ("PATH", "ROOT", "LOG", "REAL_BASH", "FAIL") if key in os.environ}
    os.chdir(folder)
    os.execvpe(command[0], command, {**kept, **settings})


if name == "docker" and args[0] == "run":
    container()
if name == "ssh":
    log(shlex.join(["ssh", *args[:-1]]) + " " + args[-1])
elif name in ("rsync", "nvidia-smi", "bash", "docker"):
    log(shlex.join([name, *args]))
else:
    settings = [f"{key}={value}" for key, value in sorted(os.environ.items()) if key.startswith("VK_") or (key, value) == ("HOME", "/tmp")]
    program = os.path.relpath(os.path.abspath(sys.argv[0]), root) if name.endswith(".sh") else f"(in {os.path.relpath(os.getcwd(), root)}) {name}"
    log(" ".join([*settings, program, shlex.join(args)]))
read_input()
if name == "python3":
    os.execv(sys.executable, [sys.executable, *args])
fail_if_asked()
if name == "run_pending.sh":
    print("loading the model\\nPROGRESS generate 1 1", end="", flush=True)
if name in ("run_pending.sh", "check_pending.sh"):
    out = Path(args[1 if name == "run_pending.sh" else 2])
    out.mkdir(parents=True, exist_ok=True)
    (out / f"from_{name}.wav").touch()
if name == "nvidia-smi":
    print("7 %, 100 MiB, 16000 MiB")
if "format-args" in args:
    print("name=demo.vertical size=1080,1920 fps=30 media=1920p30 scale=1")
"""

SSH = {"COMPUTE": "ssh", "GPU_HOST": "gpu"}
DOCKER = {"GPU_RUNTIME": "docker"}
WORKERS = {"ssh": SSH, "ssh-docker": {**SSH, **DOCKER}, "local": {"COMPUTE": "local"}, "local-docker": {"COMPUTE": "local", **DOCKER}}
BATCH, CHECKED = "{root}/work/batch.json", "{root}/voice_kit/generated/scene_raw/checked"
STEPS = {
    "info": ["info"],
    "setup": ["setup"],
    "narrate": ["narrate", "scene", BATCH, CHECKED],
    "narrate, with Kokoro": ["narrate", "scene", BATCH, CHECKED, "cpu", "2"],
    "made-by": ["made-by", BATCH],
    "train": ["train", "v2"],
    "status": ["status", "v2"],
    "versions": ["versions"],
    "eval": ["eval", "v2", "100", "200"],
    "fetch": ["fetch", "v2"],
    "compare": ["compare", "duel", "chatterbox:s02+s05", "kokoro:af_heart"],
    "render": ["render", "scene", "vertical", "1080"],
    "scene": ["scene", "draft", "scene", "{root}/work/made", "Scene", "-ql", "-r", "480,854"],
    "remotion-draft": ["remotion-draft", "draft", "scene", "{root}/work/made", '--props={{"format":"vertical"}}', "--frames=1-2"],
}
SETTINGS = {"VK_DEVICE": "cuda", "VK_REFS": "s01", "GPU_DIR": "~/kit", "GPU_IMAGE": "own:1"}
WITH_SETTINGS = ("info", "setup", "narrate", "made-by", "train", "eval", "compare")
FAILURES = {
    "setup": "/setup.sh =6",
    "narrate": "run_pending.sh=7",
    "made-by": "made_by.py=3",
    "train": "train.sh=9",
    "status": "nvidia-smi=9",
    "eval": "export_trained.py=5",
    "compare": "compare_voices.py=4",
    "scene": "worker_queue.py --lane=1",
    "remotion-draft": "worker_queue.py --lane=1",
}
SCENE_SETTINGS = {
    "EXPLAINER_VOICE": "kokoro:af_heart",
    "EXPLAINER_PUBLISH_VOICE": "chatterbox:s01",
    "EXPLAINER_VIDEO_VOICE": "it's",
    "EXPLAINER_DRAFT_LINES": "2-3",
    "EXPLAINER_FINAL_RENDER": "1",
}
CASES = {
    **{step: (step, {}) for step in STEPS},
    **{f"{step}, with settings": (step, SETTINGS) for step in WITH_SETTINGS},
    **{f"{step}, failing": (step, {"FAIL": failure}) for step, failure in FAILURES.items()},
    "narrate, failing in the check": ("narrate", {"FAIL": "check_pending.sh=8"}),
    "setup, without a GPU": ("setup", {"FAIL": "nvidia-smi=9"}),
    "train, for 100 epochs": ("train", {}),
    "scene, with settings": ("scene", SCENE_SETTINGS),
    "scene, without a connection": ("scene", {"FAIL": "worker_queue.py --lane=255"}),
}
SPACED = {
    "setup": ["setup"],
    "narrate": ["narrate", "two words", BATCH, "{root}/voice_kit/generated/two words_raw/checked"],
    "train": ["train", "v 2", "1 0"],
    "status": ["status", "v 2"],
    "eval": ["eval", "v 2", "1 0", "it's"],
    "compare": ["compare", "a duel", "chatterbox:s 2", "$HOME;*"],
}
SPACED_SETTINGS = {"VK_DEVICE": "a gpu", "VK_REFS": "s 1", "GPU_IMAGE": "own image"}
CASES |= {f"{step}, with spaces": (step, SPACED_SETTINGS) for step in SPACED}
RUNS = [(worker, case) for case in CASES for worker in WORKERS if worker.startswith("local") or "spaces" not in case]

SCRIPTS = """narrate.py refs.py device.py take_check.py export_trained.py eval_ckpts.py score_dir.py compare_voices.py voice_scale.py usage.py
train.sh run_pending.sh check_pending.sh process.py trim_leak.py verify.py heldout.py heldout.txt downloads.py training.py f5_model.py
made_by.py""".split()
USER = f"{os.getuid()}:{os.getgid()}" if os.name == "posix" else ""
SHORT = {
    "docker run --rm --gpus all --user $(id -u):$(id -g) -e HOME=/tmp"
    ' -v "$PWD:/workspace" -v explainer-hf-cache:/cache/huggingface -w /workspace': "[docker run on the host, with a GPU]",
    "docker run --rm $(PATH=$PATH:/usr/lib/wsl/lib nvidia-smi -L > /dev/null 2>&1 && echo --gpus all) --user $(id -u):$(id -g) -e HOME=/tmp"
    ' -v "$PWD:/workspace" -v explainer-hf-cache:/cache/huggingface -w /workspace': "[docker run on the host]",
    f"docker run --rm --gpus all --user {USER} -v 'REPO/voice_kit:/workspace'"
    " -v 'REPO/explainer:/workspace/explainer:ro' -v explainer-hf-cache:/cache/huggingface -w /workspace": "[docker run here]",
}


def program(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!{sys.executable} -IS\n{STAND_IN.strip()}\n")
    path.chmod(0o755)


def make_repo(root):
    for name in ("compute.sh", "config.sh", "timings.sh", "worker_queue.py"):
        (root / "scripts").mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / "scripts" / name, root / "scripts")
    for name in ("ssh", "scp", "rsync", "docker", "nvidia-smi", "uv", "uvx", "python", "python3", "bash", "uname", "git", "realpath"):
        program(root / "bin" / name)
    for name in ("run_pending.sh", "check_pending.sh", "train.sh"):
        program(root / "voice_kit" / name)
    for name in ("gpu/engines/chatterbox", "gpu/engines/dia", "gpu"):
        (root / name).mkdir(parents=True, exist_ok=True)
        (root / name / "pyproject.toml").touch()
        (root / name / "uv.lock").touch()
    for name in (
        "voice_kit/engines/chatterbox_gen.py",
        "voice_kit/engines/dia_gen.py",
        "voice_kit/clips/manifest.csv",
        "voice_kit/made_by.py",
    ):
        (root / name).parent.mkdir(exist_ok=True)
        (root / name).touch()
    (root / "voice_kit/generated/raw").mkdir(parents=True)
    (root / "voice_kit/generated/raw/old.wav").touch()
    for name in ("voice_kit/ckpts/mine_v2/trained_100.pt", "voice_kit/train_mine_v2.log"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("update=1\rupdate=100\n")
    for name in ("explainer/pronunciations.json", ".work/scene/scene.py"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).touch()
    (root / "work").mkdir()
    (root / "work/batch.json").write_text('[{"key": "a"}]\n')
    (root / "work/made_by.json").write_text('{"chatterbox:s02": {}}\n')


def files(root):
    shown = {}
    for path in sorted(p for part in ("voice_kit", "work", "output") for p in (root / part).rglob("*")):
        if path.is_symlink():
            shown[path] = f"{path.relative_to(root)} -> {os.readlink(path)}"
        elif path.is_file() or not any(path.iterdir()):
            shown[path] = str(path.relative_to(root)) + ("" if path.is_file() else "/")
    return set(shown.values())


def run(folder, worker, case):
    step, settings = CASES[case]
    root = folder / "my repo"
    make_repo(root)
    if "spaces" in case:
        for name in ("generated/two words/old.wav", "generated/two/keep.wav", "words/keep.wav", "ckpts/mine_v 2/trained_100.pt"):
            (root / "voice_kit" / name).parent.mkdir(parents=True)
            (root / "voice_kit" / name).touch()
        (root / "voice_kit/train_mine_v 2.log").write_text("update=7\n")
    if step == "render":
        for name in ("package.json", "public/timeline.json"):
            (root / ".work/scene" / name).parent.mkdir(exist_ok=True)
            (root / ".work/scene" / name).touch()
    before = files(root)
    env = {
        "PATH": f"{root / 'bin'}:/usr/bin:/bin",
        "HOME": str(folder),
        "ROOT": str(root),
        "LOG": str(folder / "log"),
        "REAL_BASH": shutil.which("bash"),
        "EXPLAINER_TIMINGS": str(folder / "timings"),
        "TIMINGS_LINES": "1",
        "WORKER_QUEUE_PROC": str(folder / "proc"),
        **WORKERS[worker],
        **settings,
    }
    (folder / "log").touch()
    words = [word.format(root=root) for word in (SPACED if "spaces" in case else STEPS)[step]] + (["100"] if "100 epochs" in case else [])
    done = subprocess.run(
        [env["REAL_BASH"], str(root / "scripts/compute.sh"), *words],
        cwd=folder,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if worker == "local-docker" and step == "train" and not done.returncode:
        assert until(lambda: "\ndocker wait " in (folder / "log").read_text())
    after = files(root)
    timings = (folder / "timings").read_text().splitlines() if (folder / "timings").exists() else []
    stages = [" ".join(filter(None, (line.split("\t")[0], line.split("\t")[2]))) for line in timings]
    lines = [
        *(f"$ {line}" if not line.startswith("  ") else line for line in (folder / "log").read_text().splitlines()),
        *(f"> {line}" for line in re.split(r"[\r\n]+", done.stdout) if line),
        *([f"stages: {', '.join(stages)}"] if stages else []),
        *(f"+ {name}" for name in sorted(after - before)),
        *(f"- {name}" for name in sorted(before - after)),
        *([f"exit code {done.returncode}"] if done.returncode else []),
    ]
    return shortened("\n".join(lines).replace(str(root), "REPO").replace(str(root).replace(" ", "\\ "), "REPO")).splitlines()


def shortened(text):
    text = re.sub(r"\d{8}-\d{6}-[0-9a-f]{8}\b", "TIME-RANDOM", text)
    text = re.sub(r"\d{8}-\d{6}-\d+", "TIME", text)
    text = re.sub(r"^\$ rsync -a 'REPO/voice_kit/narrate.py'.*", without_scripts, text, flags=re.M)
    for long, short in SHORT.items():
        text = text.replace(long, short)
    return text


def without_scripts(line):
    words = shlex.split(line[0])
    scripts = [word.removeprefix("REPO/voice_kit/") for word in words if word.startswith("REPO/voice_kit/")]
    assert set(SCRIPTS) <= set(scripts)
    return " ".join(["$ rsync -a [the scripts]", *words[3 + len(scripts) :]])


def commands(lines):
    return [line for line in lines if line.startswith(("$ ", "  "))]


def reference():
    found = {}
    for part in REFERENCE.read_text().split("\n== ")[1:]:
        title, *lines = part.rstrip().splitlines()
        case, workers = title.removesuffix("]").split(" [")
        found.update({(worker, case): lines for worker in workers.split()})
    return found


@pytest.mark.parametrize(("worker", "case"), RUNS)
def test_every_step_sends_the_recorded_commands(tmp_path, worker, case):
    recorded, lines = reference(), run(tmp_path.resolve(), worker, case)
    if "FAIL" in CASES[case][1]:
        sent = commands(lines)
        without_a_failure = iter(commands(recorded[worker, CASES[case][0]]))
        assert all(line in without_a_failure for line in sent)
        lines = [f"sent before it stopped: {sum(line.startswith('$') for line in sent)}", *(line for line in lines if line not in sent)]
    assert lines == recorded[worker, case]


@pytest.mark.parametrize("worker", ["ssh", "local"])
@pytest.mark.parametrize("words", [["unknown"], ["python"], []])
def test_an_unknown_step_shows_how_to_use_it(tmp_path, worker, words):
    make_repo(tmp_path)
    env = {"PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin", "HOME": str(tmp_path), "ROOT": str(tmp_path), "LOG": str(tmp_path / "log")}
    script = [shutil.which("bash"), str(tmp_path / "scripts/compute.sh")]
    done = subprocess.run([*script, *words], env={**env, **WORKERS[worker]}, capture_output=True, text=True)
    assert done.returncode == 1 and done.stdout.startswith("usage: scripts/compute.sh <verb>")
    assert not (tmp_path / "log").exists()
