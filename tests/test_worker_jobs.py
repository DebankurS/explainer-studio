import json
import os
import re
import shutil
import signal
import subprocess
import sys
from pathlib import Path

import pytest
from test_narrate import RSYNC, SSH_ONLY, SSH_WITH_A_SESSION, UV, WHISPER, Project, alive, lane_in_use, program, until, write_clip

ROOT = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.skipif(os.name != "posix" or shutil.which("rsync") is None, reason="needs bash and rsync")

TRAINING_UV = """
import os, sys, time
from pathlib import Path
state, words = Path(os.environ["STATE"]), " ".join(sys.argv[1:])
if "training.py finetune" in words:
    (state / "training").write_text(str(os.getpid()))
    time.sleep(60)
if "training.py metadata" in words and os.environ.get("STOP") == "preparing":
    (state / "preparing").write_text(str(os.getpid()))
    time.sleep(60)
if words.startswith("sync") or "training.py" in words or "device.py" in words or "downloads.py" in words:
    if words.startswith("sync") and (state / "slow").exists():
        (state / "installing").touch()
        while (state / "slow").exists():
            time.sleep(0.1)
    sys.exit(print("device: cuda" if "device.py" in words else ""))
if "purelib" in words:
    (state / "lib").mkdir(exist_ok=True)
    sys.exit(print(state / "lib"))
if "prepare_csv_wavs" in words:
    sys.exit(print("prepare.py"))
if "prepare.py" in words:
    sys.exit(print("For mine_v2_pinyin, sample count: 1"))
"""

DOCKER = """
import os, sys, time
from pathlib import Path
state, words = Path(os.environ["STATE"]), sys.argv[1:]
running = state / "container"
with open(state / "docker", "a") as f:
    f.write(words[0] + "\\n")
if words[0] == "run":
    running.touch()
    print("0123456789ab")
elif words[0] == "wait":
    while running.exists():
        time.sleep(0.1)
elif words[0] == "kill":
    running.unlink()
elif words[0] == "inspect":
    print(str(running.exists()).lower())
"""


@pytest.fixture
def project(tmp_path, request):
    project = Project(tmp_path, request.param)
    kit = project.repo / "voice_kit"
    shutil.copytree(ROOT / "voice_kit/engines", kit / "engines", dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("train.sh", "heldout.txt"):
        shutil.copy(ROOT / "voice_kit" / name, kit)
        shutil.copy(ROOT / "voice_kit" / name, project.host / "voice_kit")
    program(tmp_path / "bin/uv", f"{TRAINING_UV}\n{UV}")
    program(tmp_path / "bin/ssh", SSH_WITH_A_SESSION)
    worker = project.host / "voice_kit" if project.env["COMPUTE"] == "ssh" else kit
    built = worker / "whisper.cpp/build"
    program(built / "bin/whisper-cli", WHISPER)
    commit = re.search(r"WHISPER_CPP_COMMIT=(\w+)", (ROOT / "scripts/compute.sh").read_text())[1]
    (built / "built-commit").write_text(commit)
    yield project
    pid = project.logged("training")
    if pid and alive(pid[0]):
        os.kill(int(pid[0]), signal.SIGKILL)
    (project.state / "container").unlink(missing_ok=True)


def start(project, *words, **env):
    shown = (project.state / f"shown-{words[0]}").open("w")
    job = subprocess.Popen(
        ["bash", project.repo / "scripts/compute.sh", *words],
        cwd=project.repo,
        env={**project.env, **env},
        stdin=subprocess.DEVNULL,
        stdout=shown,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    shown.close()
    job.said = Path(shown.name).read_text
    return job


def narrating(project):
    shown = (project.state / "shown-narration").open("w")
    job = subprocess.Popen(
        [sys.executable, "-m", "explainer.app", "narrate", "demo", "--json"],
        cwd=project.repo,
        env=project.env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=shown,
        text=True,
    )
    shown.close()
    job.said = Path(shown.name).read_text
    return job


def waits(job, what):
    assert until(lambda: f"1 job ahead ({what}" in job.said()), job.said()


def lane(project, name):
    started = lane_in_use(project, name)
    assert started.stdout.readline().startswith("QUEUE started")
    return started


@SSH_ONLY
def test_training_keeps_its_place_after_its_session_has_ended(project):
    training = start(project, "train", "v2")
    assert training.wait(timeout=30) == 0, training.said()
    assert "training mine_v2 in background" in training.said().splitlines()[-1]
    assert until(lambda: project.logged("training"))
    [pid] = project.logged("training")
    project.write("The first line.")
    narration = narrating(project)
    waits(narration, "training of v2, running for less than a minute")
    assert alive(pid) and not project.logged("spoken")
    os.kill(int(pid), signal.SIGKILL)
    result = json.loads(narration.communicate(timeout=60)[0])
    assert result["ok"], narration.said()
    assert [path.name for path in (project.host / "voice_kit/generated").iterdir()] in ([], ["hashes.json"])


@SSH_ONLY
def test_training_in_a_container_keeps_its_place_after_its_session_has_ended(project, tmp_path):
    program(tmp_path / "bin/docker", DOCKER)
    training = start(project, "train", "v2", GPU_RUNTIME="docker")
    assert training.wait(timeout=30) == 0, training.said()
    assert "training mine_v2 in container explainer_train_mine_v2" in training.said().splitlines()[-1]
    again = start(project, "train", "v2", GPU_RUNTIME="docker")
    waits(again, "training of v2, running for less than a minute")
    os.killpg(again.pid, signal.SIGINT)
    assert again.wait(timeout=30) != 0
    scoring = start(project, "eval", "v2", "300", GPU_RUNTIME="docker")
    waits(scoring, "training of v2, running for less than a minute")
    assert "kill" not in project.logged("docker") and project.logged("docker").count("run") == 1
    (project.state / "container").unlink()
    assert scoring.wait(timeout=30) == 0, scoring.said()


@SSH_ONLY
def test_stopping_a_training_that_still_prepares_frees_the_worker(project):
    training = start(project, "train", "v2", STOP="preparing")
    assert until(lambda: project.logged("preparing"))
    os.killpg(training.pid, signal.SIGINT)
    assert training.wait(timeout=30) != 0
    assert until(lambda: not alive(project.logged("preparing")[0]))
    assert not project.logged("training")
    assert lane(project, "gpu").communicate() is not None


@SSH_ONLY
def test_setup_copies_nothing_before_the_running_jobs_are_done(project):
    write_clip(project.repo / "voice_kit", "s02", b"another sound")
    clip = project.host / "voice_kit/clips/s02.wav"
    before = [lane(project, name) for name in ("cpu", "gpu")]
    setup = start(project, "setup")
    for count, running in enumerate(before, 1):
        assert until(lambda wanted=count: setup.said().count("waiting on the worker") == wanted), setup.said()
        assert clip.read_bytes() == b"sound"
        running.communicate()
    assert setup.wait(timeout=60) == 0, setup.said()
    assert clip.read_bytes() == b"another sound"
    assert setup.said().splitlines()[-1] == "device: cuda" and "QUEUE" not in setup.said()
    assert not list((project.host / "voice_kit/generated").iterdir())


@SSH_ONLY
def test_a_narration_waits_for_setup_and_stops_when_it_changed_the_voice(project):
    project.write("The first line.")
    (project.state / "slow").touch()
    before = lane(project, "gpu")
    setup = start(project, "setup")
    waits(setup, "render of attention")
    narration = narrating(project)
    assert until(lambda: "2 jobs ahead" in narration.said()), narration.said()
    write_clip(project.repo / "voice_kit", "s02", b"another sound")
    before.communicate()
    waits(narration, "setup of the worker")
    assert until((project.state / "installing").exists) and not project.logged("spoken")
    (project.state / "slow").unlink()
    assert setup.wait(timeout=60) == 0, setup.said()
    result = json.loads(narration.communicate(timeout=60)[0])
    assert (result["ok"], result["reason"], result["next"]) == (False, "engine_changed", "explainer narrate demo"), narration.said()
    assert "changed while this narration waited" in result["message"]
    assert not project.logged("spoken") and not project.wavs()
    again = project.narrate()
    assert again.returncode == 0 and project.finished() == ["The first line."], again.shown
    assert "already done" in project.narrate().shown


@SSH_ONLY
def test_setup_runs_on_a_busy_worker_and_training_waits_for_enough_gpu_memory(project):
    gpu = project.state / "gpu"
    gpu.write_text(f"{12 * 1024}, {24 * 1024}")
    setup = start(project, "setup")
    assert setup.wait(timeout=60) == 0 and "waiting" not in setup.said(), setup.said()
    training = start(project, "train", "v2")
    assert until(lambda: "busy with other programs (not enough free GPU memory)" in training.said()), training.said()
    assert not project.logged("training")
    gpu.unlink()
    assert training.wait(timeout=30) == 0, training.said()


@SSH_ONLY
def test_a_setup_that_cannot_copy_stops_and_frees_the_worker(project, tmp_path):
    program(tmp_path / "bin/rsync", "import sys\nsys.exit(12)")
    setup = start(project, "setup")
    assert setup.wait(timeout=30) == 12, setup.said()
    program(tmp_path / "bin/rsync", RSYNC)
    assert not list((project.host / "voice_kit/generated").iterdir())
    for name in ("cpu", "gpu"):
        lane(project, name).communicate()


@SSH_ONLY
def test_setup_before_a_training_waits_only_for_other_jobs(project):
    for _ in range(2):
        setup = start(project, "setup")
        assert setup.wait(timeout=60) == 0, setup.said()
        assert "waiting" not in setup.said()
    training = start(project, "train", "v2")
    assert training.wait(timeout=30) == 0 and "waiting" not in training.said()
    second = start(project, "setup")
    waits(second, "training of v2")
    os.kill(int(project.logged("training")[0]), signal.SIGKILL)
    assert second.wait(timeout=60) == 0, second.said()


@pytest.mark.parametrize(
    "cards, cuda, target, warning",
    [
        ("12.0", "ON", "120-real", ""),
        ("8.6\\n12.0\\n8.6", "ON", "120-real;86-real", ""),
        ("[N/A]", "ON", "", "couldn't read the type"),
        (None, "OFF", "", "no NVIDIA GPU"),
    ],
    ids=["one card", "several cards", "unknown type", "no card"],
)
def test_the_image_is_built_for_the_gpus_of_the_worker(tmp_path, cards, cuda, target, warning):
    setup = re.search(r"^docker_setup_script\(\) \{\n.*?<<'SETUP'\n(.*?)^SETUP$", (ROOT / "scripts/compute.sh").read_text(), re.M | re.S)[1]
    (tmp_path / "setup.sh").write_text(setup)
    program(tmp_path / "bin/docker", "import os, sys\nopen(os.environ['LOG'], 'a').write('|'.join(sys.argv[1:]) + '\\n')")
    program(tmp_path / "bin/nvidia-smi", "raise SystemExit(9)" if cards is None else f'print("{cards}")')
    done = subprocess.run(
        ["bash", tmp_path / "setup.sh", tmp_path, "own:1", "gpu", "explainer_setup"],
        env={**os.environ, "PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin", "LOG": str(tmp_path / "log")},
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    build, *runs = (tmp_path / "log").read_text().splitlines()
    assert build == f"build|--build-arg|CUDA={cuda}|--build-arg|CUDA_ARCHITECTURES={target}|-t|own:1|gpu"
    assert len(runs) == 2 and all(("--gpus|all" in run) == (cards is not None) for run in runs)
    assert warning in done.stderr and bool(done.stderr) == bool(warning)
