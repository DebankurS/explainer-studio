import json
import os
import shutil
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from explainer.checks import CHECK_VERSION

ROOT = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.skipif(os.name != "posix" or shutil.which("rsync") is None, reason="needs bash and rsync")

UV = """
import os, sys
from pathlib import Path
state = Path(os.environ["STATE"])
if sys.argv[-1] == "made_by.py":
    with open(state / "asked", "a") as f:
        f.write("asked\\n")
with open(state / "seen", "a") as f:
    f.writelines(p.stem + "\\n" for p in Path(os.environ["VOICE_DIR"]).glob("*.wav"))
args = sys.argv[2:]
if args[0] == "--project":
    args = args[2:]
args = args[1:] if args[0] == "python" else ["-m", "explainer.cli", *args[1:]]
os.execv(sys.executable, [sys.executable, *args])
"""

GENERATE = """
import json, os, sys, time
from pathlib import Path
import numpy as np
import soundfile as sf
sys.path.insert(0, os.environ["ENGINES"])
from kokoro_gen import retry_speed

attempt = int((sys.argv + ["0"])[3])
items, out, said = json.loads(Path(sys.argv[1]).read_text()), Path(sys.argv[2]), Path(os.environ["STATE"]) / "said"
out.mkdir(parents=True, exist_ok=True)
said.mkdir(exist_ok=True)
if os.environ.get("STOP") == "hang":
    (said.parent / "hanging").write_text(str(os.getpid()))
    time.sleep(60)
if os.environ.get("STOP") == "broken":
    sys.exit("the model didn't load")
if os.environ.get("STOP") == "retake" and any("seed" in item for item in items):
    sys.exit("the GPU went away")
for item in items:
    first = "seed" not in item and not attempt
    paused = "paused" in item["text"] or (first and ("hesitant" in item["text"] or "worsening" in item["text"]))
    half, silence = 0.1 * np.sin(2 * np.pi * 220 * np.arange(12000) / 24000), np.zeros(48000 if paused else 0)
    sf.write(out / f"{item['key']}.wav", np.concatenate([half, silence, half, np.zeros(4800)]), 24000, subtype="PCM_16")
    wrong = "wrong" in item["text"] or os.environ.get("STOP") == "wrong" or ("flaky" in item["text"] and first) or ("worsening" in item["text"] and not first)
    with open(said.parent / "spoken", "a") as f:
        f.write(f"{item['key']}|{retry_speed(item.get('speed', 1.0), attempt)}|{item.get('voice')}\\n")
    (said / item["key"]).write_text("Nothing like it." if wrong else item["text"])
if os.environ.get("STOP") == "nothing, but the last line has no end":
    print("goodbye", end="")
"""

WHISPER = """
import json, os, signal, sys, time
from pathlib import Path
import soundfile as sf
state = Path(os.environ["STATE"])
if os.environ.get("STOP") == "check":
    os.killpg(int((state / "client").read_text()), signal.SIGKILL)
    time.sleep(60)
if os.environ.get("STOP") == "hang in the check":
    (state / "hanging").write_text(str(os.getpid()))
    time.sleep(60)
for flag, wav in zip(sys.argv, sys.argv[1:]):
    if flag == "-f":
        key = Path(wav).stem
        with open(state / "checked", "a") as f:
            f.write(key + "\\n")
        with open(state / "gpus", "a") as f:
            f.write(os.environ.get("CUDA_VISIBLE_DEVICES", "all") + "|")
        text = (state / "said" / key).read_text()
        words = text.split()
        pause = 200 if sf.info(wav).duration > 3 else 0
        ends = [round(100 * i / len(words)) for i in range(1, len(words) + 1)]
        tokens = [{"text": f" {w}", "t_dtw": end + (pause if end > 50 else 0)} for w, end in zip(words, ends)]
        Path(wav + ".json").write_text(json.dumps({"transcription": [{"text": f" {text}", "tokens": tokens}]}))
        print(f"output_json: saving output to '{wav}.json'", file=sys.stderr)
"""

SSH = """
import os, sys
host = os.environ["HOST"]
if os.environ.get("STOP") == "off":
    sys.exit(255)
os.chdir(host)
os.execvpe("bash", ["bash", "-c", sys.argv[-1]], {**os.environ, "HOME": host})
"""

SSH_WITH_A_SESSION = """
import os, subprocess, sys
host = os.environ["HOST"]
job = subprocess.Popen(["bash", "-c", sys.argv[-1]], cwd=host, env={**os.environ, "HOME": host}, start_new_session=True)
sys.exit(job.wait())
"""

RSYNC = """
import os, signal, subprocess, sys
args = [os.path.join(os.environ["HOST"], a.removeprefix("gpu:")) if a.startswith("gpu:") else a for a in sys.argv[1:]]
code = subprocess.run([os.environ["RSYNC"], *args]).returncode
if os.environ.get("STOP") == "copied" and any(a.endswith("/checked/") for a in args[:-1]):
    os.killpg(0, signal.SIGKILL)
sys.exit(code)
"""

REALPATH = "import os, sys\nprint(os.path.realpath(sys.argv[-1]))"
UNAME = "print('Linux')"
NVIDIA = """
import os, sys
from pathlib import Path
gpu = Path(os.environ["STATE"]) / "gpu"
sys.exit(print(gpu.read_text()) if gpu.exists() else 1)
"""


def program(path, code):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!{sys.executable}\n{code.strip()}\n")
    path.chmod(0o755)


def write_clip(folder, clip, sound=b"sound", text="Hello."):
    clips = folder / "clips"
    clips.mkdir(parents=True, exist_ok=True)
    (clips / f"{clip}.wav").write_bytes(sound)
    (clips / "manifest.csv").write_text(f"id,file,text\n{clip},{clip}.wav,{text}\n")


def fake_worker(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for path in [*(ROOT / "voice_kit").glob("*.py"), ROOT / "voice_kit" / "check_pending.sh"]:
        shutil.copy(path, folder)
    program(folder / "run_pending.sh", GENERATE)
    (folder / "engines" / "chatterbox").mkdir(parents=True)
    shutil.copy(ROOT / "voice_kit" / "engines" / "chatterbox_gen.py", folder / "engines" / "chatterbox")
    shutil.copy(ROOT / "gpu" / "engines" / "chatterbox" / "uv.lock", folder / "engines" / "chatterbox")
    shutil.copy(ROOT / "gpu" / "uv.lock", folder)
    write_clip(folder, "s02")


class Project:
    def __init__(self, folder, compute):
        self.repo, self.state, self.host = folder / "repo", folder / "state", folder / "host"
        self.voice = self.repo / ".work" / "demo" / "voice"
        self.state.mkdir(parents=True)
        (self.state / "model").touch()
        for name in ("scripts", "explainer"):
            shutil.copytree(ROOT / name, self.repo / name, ignore=shutil.ignore_patterns("review", "__pycache__"))
        shutil.copytree(ROOT / "gpu", self.repo / "gpu", ignore=shutil.ignore_patterns(".venv"))
        fake_worker(self.repo / "voice_kit")
        program(self.repo / "voice_kit" / "engines" / "kokoro_gen.py", GENERATE)
        fake_worker(self.host / "voice_kit")
        shutil.copytree(self.repo / "explainer", self.host / "voice_kit" / "explainer")
        (self.host / "voice_kit" / "generated").mkdir()
        programs = {
            "uv": UV,
            "whisper-cli": WHISPER,
            "ssh": SSH,
            "rsync": RSYNC,
            "realpath": REALPATH,
            "uname": UNAME,
            "nvidia-smi": NVIDIA,
        }
        for name, code in programs.items():
            program(folder / "bin" / name, code)
        clean = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("EXPLAINER_", "GPU_", "COMPUTE", "NARRATE_", "VK_", "KOKORO_", "CUDA_"))
        }
        self.env = {
            **clean,
            "PATH": f"{folder / 'bin'}:{os.environ['PATH']}",
            "PYTHONPATH": str(self.repo),
            "STATE": str(self.state),
            "ENGINES": str(ROOT / "voice_kit" / "engines"),
            "HOST": str(self.host),
            "VOICE_DIR": str(self.voice),
            "RSYNC": shutil.which("rsync"),
            "EXPLAINER_VOICE": "chatterbox:s02" if compute else "kokoro:af_heart",
            "EXPLAINER_PUBLISH_VOICE": "kokoro:bf_emma",
            "EXPLAINER_WHISPER_MODEL": str(self.state / "model"),
            "HOME": str(folder / "home"),
            "COMPUTE": compute,
            "WORKER_QUEUE_PROC": str(folder / "proc"),
            "WORKER_QUEUE_PLACES": "1",
        }
        if compute == "ssh":
            self.env["GPU_HOST"] = "gpu"

    def write(self, *lines):
        self.voice.parent.mkdir(parents=True, exist_ok=True)
        (self.voice.parent / "script.md").write_text("\n\n".join(lines) + "\n")

    def explainer(self, *words, **env):
        return subprocess.run(
            ["/bin/sh", "-c", 'echo $$ > "$STATE/client"; exec "$@"', "sh", sys.executable, "-m", "explainer.app", *words],
            cwd=self.repo,
            env={**self.env, **env},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            start_new_session=True,
            timeout=120,
        )

    def narrate(self, *options, **env):
        run = self.explainer("narrate", "demo", *options, **env)
        run.shown = run.stdout + run.stderr
        return run

    def logged(self, name):
        path = self.state / name
        return path.read_text().split() if path.exists() else []

    def finished(self):
        index = json.loads((self.voice / "index.json").read_text())
        return sorted(
            index[p.name.split(".")[0]] for p in self.voice.glob("*.check.json") if (self.voice / f"{p.name.split('.')[0]}.wav").exists()
        )

    def takes(self):
        path = self.voice / "retakes.json"
        return json.loads(path.read_text()) if path.exists() else {}

    def wavs(self):
        return {p.stem for p in self.voice.glob("*.wav")}

    def failed_keys(self):
        return {p.name for p in (self.state / "said").iterdir() if p.read_text() == "Nothing like it."}


@pytest.fixture
def project(tmp_path, request):
    return Project(tmp_path, request.param)


EVERY_WORKER = pytest.mark.parametrize(
    "project", ["", "ssh", "local"], indirect=True, ids=["kokoro", "gpu-over-ssh", "gpu-on-this-machine"]
)


@EVERY_WORKER
def test_lines_generated_but_not_checked_are_checked_by_the_next_run(project):
    project.write("The first line.", "The second line.")
    assert project.narrate(STOP="check").returncode == -signal.SIGKILL
    assert len(list((project.state / "said").iterdir())) == 2
    assert project.logged("checked") == []
    again = project.narrate()
    assert again.returncode == 0, again.shown
    assert len(set(project.logged("checked"))) == 2
    assert project.finished() == ["The first line.", "The second line."]


@pytest.mark.parametrize("project", [""], indirect=True)
def test_checked_lines_are_reused(project):
    project.write("The first line.")
    assert project.narrate().returncode == 0
    again = project.narrate()
    assert again.returncode == 0 and "All narration of demo was already done" in again.shown
    assert len(project.logged("checked")) == 1


@pytest.mark.parametrize("project", ["ssh"], indirect=True)
def test_a_stop_while_copying_back_leaves_no_failed_line_to_reuse(project):
    project.write("The first line.", "This one is wrong.")
    assert project.narrate(STOP="copied").returncode == -signal.SIGKILL
    assert project.wavs() == set()
    again = project.narrate(NARRATE_RETRIES="0")
    assert again.returncode == 1
    assert len(project.logged("checked")) == 4
    assert project.finished() == ["The first line."]


@pytest.mark.parametrize("project", ["ssh"], indirect=True)
def test_failed_takes_never_reach_voice(project):
    project.write("The first line.", "This one is flaky.", "This one is wrong.")
    run = project.narrate(NARRATE_RETRIES="1")
    assert run.returncode == 1
    assert project.finished() == ["The first line.", "This one is flaky."]
    assert len(project.failed_keys()) == 3
    assert not project.failed_keys() & {*project.logged("seen"), *project.wavs()}


def left_on_the_worker(project):
    root = project.host if project.env["COMPUTE"] == "ssh" else project.repo
    return [path.name for path in (root / "voice_kit/generated").iterdir() if path.name != "hashes.json"]


def lane_in_use(project, lane):
    return subprocess.Popen(
        [sys.executable, ROOT / "scripts/worker_queue.py", "--lane", lane, "--what", "render of attention", "sleep", "60"],
        env={**project.env, "HOME": str(project.host) if project.env["COMPUTE"] == "ssh" else project.env["HOME"]},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )


def alive(pid):
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


def until(condition):
    end = time.monotonic() + 20
    while not condition() and time.monotonic() < end:
        time.sleep(0.1)
    return condition()


def test_two_narrations_of_the_same_video_name_at_once_each_get_their_own_audio(tmp_path):
    first, second = (Project(folder, "ssh") for folder in (tmp_path / "first", tmp_path / "second"))
    second.env["HOST"] = first.env["HOST"]
    first.write("A line of the first computer.")
    second.write("A line of the second computer.")
    with ThreadPoolExecutor() as pool:
        runs = [pool.submit(one.narrate) for one in (first, second)]
    for run in runs:
        assert run.result().returncode == 0, run.result().shown
    assert first.finished() == ["A line of the first computer."] and len(first.wavs()) == 1
    assert second.finished() == ["A line of the second computer."] and len(second.wavs()) == 1
    assert left_on_the_worker(first) == []


@pytest.mark.parametrize("project", ["ssh", "local"], indirect=True)
@pytest.mark.parametrize("env", [{}, {"STOP": "wrong", "NARRATE_RETRIES": "0"}, {"STOP": "broken"}], ids=["success", "wrong", "failure"])
def test_nothing_is_left_on_the_worker(project, env):
    project.write("The first line.")
    run = project.narrate(**env)
    assert run.returncode == (1 if env else 0), run.shown
    assert left_on_the_worker(project) == []


@pytest.mark.parametrize("project", ["ssh", "local"], indirect=True)
@pytest.mark.parametrize("step", ["hang", "hang in the check"])
def test_ctrl_c_stops_the_narration_on_the_worker_and_leaves_nothing_there(project, tmp_path, step):
    program(tmp_path / "bin" / "ssh", SSH_WITH_A_SESSION)
    project.write("The first line.")
    run = subprocess.Popen(
        [sys.executable, "-m", "explainer.app", "narrate", "demo"],
        cwd=project.repo,
        env={**project.env, "STOP": step},
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
    hanging = project.state / "hanging"
    assert until(lambda: hanging.exists() and hanging.read_text())
    os.killpg(run.pid, signal.SIGINT)
    assert run.wait(timeout=30) != 0
    assert until(lambda: not alive(hanging.read_text()))
    assert until(lambda: left_on_the_worker(project) == [])


@pytest.mark.parametrize("project", ["ssh", "local"], indirect=True)
def test_a_narration_waits_for_the_job_before_it_and_says_so(project):
    project.write("The first line.")
    before = lane_in_use(project, "gpu")
    assert before.stdout.readline() == "QUEUE started\n"
    with ThreadPoolExecutor() as pool:
        narrating = pool.submit(project.narrate, "--json")
        time.sleep(5)
        assert not narrating.done() and not project.logged("spoken")
        before.communicate()
        run = narrating.result()
    assert json.loads(run.stdout)["ok"], run.stderr
    assert "waiting on the worker: 1 job ahead (render of attention, running for less than a minute)\n" in run.stderr
    assert "QUEUE" not in run.shown and project.finished() == ["The first line."]
    [timings] = [json.loads(line) for line in (project.voice.parent / "timings.jsonl").read_text().splitlines()]
    assert [stage["seconds"] > 2 for stage in timings["stages"] if stage["stage"] == "wait"] == [True]


@pytest.mark.parametrize("project", ["ssh", "local"], indirect=True)
@pytest.mark.parametrize(
    ("env", "enough"), [({}, 6), ({"VK_DEVICE": "cpu"}, 3), ({"EXPLAINER_VOICE": "mine:s02"}, 4)], ids=["chatterbox", "cpu", "f5"]
)
def test_a_narration_waits_until_its_engine_has_enough_gpu_memory_and_says_so(project, env, enough):
    project.write("The first line.")
    gpu = project.state / "gpu"
    gpu.write_text(f"{enough * 1024 - 1}, 16384")
    with ThreadPoolExecutor() as pool:
        narrating = pool.submit(project.narrate, **env)
        time.sleep(6)
        assert not narrating.done() and not project.logged("spoken")
        gpu.with_name("new").write_text(f"{enough * 1024}, 16384")
        gpu.with_name("new").replace(gpu)
        run = narrating.result()
    assert run.returncode == 0 and "waiting on the worker: busy with other programs (not enough free GPU memory)\n" in run.stderr, run.shown


@pytest.mark.parametrize("project", ["ssh"], indirect=True)
def test_a_gpu_narration_reports_its_stages(project):
    project.write("The first line.")
    assert project.narrate().returncode == 0
    [run] = [json.loads(line) for line in (project.voice.parent / "timings.jsonl").read_text().splitlines()]
    stages = [(stage["stage"], stage.get("lines")) for stage in run["stages"]]
    assert run["total"] < 12
    assert [s for s in stages if s[0] in ("generate", "check", "transfer")] == [
        ("transfer", None),
        ("generate", 1),
        ("check", 1),
        ("transfer", None),
    ]


@pytest.mark.parametrize("project", ["ssh", "local"], indirect=True)
def test_an_engine_whose_last_line_has_no_end_does_not_hide_that_it_is_done(project):
    project.write("The first line.")
    run = project.narrate(STOP="nothing, but the last line has no end")
    assert run.returncode == 0, run.shown
    assert project.finished() == ["The first line."]


KOKORO = pytest.mark.parametrize("project", [""], indirect=True)


@KOKORO
def test_a_failed_kokoro_line_is_tried_at_other_speeds_under_the_same_key(project):
    project.write("The first line.", "This one is flaky.", "This one is wrong.")
    run = project.narrate()
    assert run.returncode == 1
    keys = {json.loads((project.voice / "index.json").read_text())[key]: key for key in project.wavs() | project.failed_keys()}
    tries = [line.split("|") for line in (project.state / "spoken").read_text().splitlines()]
    assert [(speed, voice) for key, speed, voice in tries if key == keys["The first line."]] == [("1.0", "af_heart")]
    assert [(speed, voice) for key, speed, voice in tries if key == keys["This one is flaky."]] == [
        ("1.0", "af_heart"),
        ("1.03", "af_heart"),
    ]
    assert [speed for key, speed, _ in tries if key == keys["This one is wrong."]] == ["1.0", "1.03", "0.97"]
    assert project.finished() == ["The first line.", "This one is flaky."]
    assert not (project.voice / "retakes.json").exists()


@KOKORO
def test_a_kokoro_line_that_keeps_failing_says_what_to_do_and_never_reaches_voice(project):
    project.write("The first line.", "This one is wrong.")
    run = project.narrate()
    assert run.returncode == 1
    assert "This one is wrong." in run.shown and "heard: Nothing like it." in run.shown
    assert "after 3 tries" in run.shown and "reword that line" in run.shown
    assert project.finished() == ["The first line."]
    assert len(project.failed_keys()) == 1
    assert not project.failed_keys() & {*project.logged("seen"), *project.wavs()}


@KOKORO
def test_lines_that_passed_an_older_check_are_checked_again(project):
    project.write("The first line.")
    assert project.narrate().returncode == 0
    [record] = project.voice.glob("*.check.json")
    record.write_text(json.dumps({"version": 1}))
    again = project.narrate()
    assert again.returncode == 0, again.shown
    assert len(project.logged("checked")) == 2
    assert project.finished() == ["The first line."]


REPORT = "right words but may not sound right"
GPU_VOICE = pytest.mark.parametrize("project", ["ssh", "local"], indirect=True, ids=["gpu-over-ssh", "gpu-on-this-machine"])
LOCAL_GPU = pytest.mark.parametrize("project", ["local"], indirect=True)


@GPU_VOICE
def test_a_line_with_a_long_pause_gets_a_new_take(project):
    project.write("The first line.", "This one is hesitant.")
    run = project.narrate()
    assert run.returncode == 0, run.shown
    assert "WARN" in run.shown and "2.0 s" in run.shown
    assert project.takes() == {"This one is hesitant.": 1}
    assert len(project.logged("checked")) == 3
    assert REPORT not in run.shown


@LOCAL_GPU
def test_a_line_that_still_sounds_wrong_after_the_last_try_is_kept_and_reported(project):
    project.write("The first line.", "This one is paused.")
    run = project.narrate()
    assert run.returncode == 0, run.shown
    assert project.takes() == {"This one is paused.": 2}
    assert project.finished().count("This one is paused.") == 3
    report = run.shown.split(REPORT)[1]
    assert "This one is paused." in report and "2.0 s" in report and "explainer redo demo" in report
    assert len(project.logged("checked")) == 4
    assert (project.voice / "delivery.json").exists()
    assert "All narration of demo was already done" in project.narrate().shown
    assert not (project.voice / "delivery.json").exists()


@LOCAL_GPU
def test_new_takes_with_wrong_words_fall_back_to_the_take_with_the_right_words(project):
    project.write("The first line.", "This one is worsening.")
    run = project.narrate()
    assert run.returncode == 0, run.shown
    assert project.takes() == {"This one is worsening.": 0}
    assert "This one is worsening." in run.shown.split(REPORT)[1]
    assert "All narration of demo was already done" in project.narrate().shown


@LOCAL_GPU
def test_wrong_words_still_fail_next_to_a_line_that_only_sounds_wrong(project):
    project.write("This one is paused.", "This one is worsening.", "This one is wrong.")
    run = project.narrate(NARRATE_RETRIES="1")
    assert run.returncode == 1
    assert "after 2 tries" in run.shown
    assert project.takes() == {"This one is paused.": 1, "This one is worsening.": 0, "This one is wrong.": 1}
    assert len(project.logged("checked")) == 6
    report = run.shown.split(REPORT)[1]
    warned = [line for line in report.splitlines() if "warning:" in line]
    assert ["This one is paused." in line or "This one is worsening." in line for line in warned] == [True, True]


@KOKORO
def test_a_kokoro_line_that_sounds_wrong_is_only_reported(project):
    project.write("The first line.", "This one is paused.", "This one is flaky.")
    run = project.narrate()
    assert run.returncode == 0, run.shown
    assert project.finished() == ["The first line.", "This one is flaky.", "This one is paused."]
    assert len(project.logged("checked")) == 4
    report = run.shown.split(REPORT)[1]
    assert "This one is paused." in report and "punctuation" in report and "explainer redo" not in report


@pytest.mark.parametrize("project", ["ssh"], indirect=True)
def test_a_worker_that_does_not_check_delivery_yet_says_so_and_narration_goes_on(project):
    old = project.host / "voice_kit" / "verify.py"
    old.write_text(old.read_text().replace("write_delivery(", "(lambda *_: None)("))
    project.write("This one is paused.")
    run = project.narrate()
    assert run.returncode == 0, run.shown
    assert "explainer setup --gpu" in run.shown
    assert project.finished() == ["This one is paused."]


@LOCAL_GPU
def test_a_new_take_that_is_never_made_leaves_the_take_with_the_right_words(project):
    project.write("This one is hesitant.")
    run = project.narrate(STOP="retake")
    assert run.returncode == 0 and "the GPU went away" in run.shown, run.shown
    assert (project.voice.parent / "track" / "voiceover.wav").exists()
    assert project.takes() == {"This one is hesitant.": 0}
    assert "This one is hesitant." in run.shown.split(REPORT)[1]
    assert "All narration of demo was already done" in project.narrate().shown


SSH_ONLY = pytest.mark.parametrize("project", ["ssh"], indirect=True)


def kokoro_model(project, data):
    path = project.repo / "voice_kit" / "models" / "kokoro" / "kokoro-v1.0.onnx"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


@KOKORO
def test_a_new_kokoro_model_makes_every_line_again(project):
    kokoro_model(project, b"old")
    project.write("The first line.", "The second line.")
    assert project.narrate().returncode == 0
    kokoro_model(project, b"new")
    again = project.narrate()
    assert again.returncode == 0 and "2 lines again: the voice model changed" in again.shown, again.shown
    assert len(project.logged("checked")) == 4


@SSH_ONLY
def test_a_changed_clip_asks_for_a_deploy_and_then_makes_the_lines_again(project):
    project.write("The first line.", "This one is flaky.")
    assert project.narrate().returncode == 0
    assert len(project.logged("asked")) == 3
    write_clip(project.repo / "voice_kit", "s02", b"another sound")
    stopped = project.narrate()
    assert stopped.returncode == 1 and "the reference clip s02" in stopped.shown and "explainer setup --gpu" in stopped.shown
    assert project.finished() == ["The first line.", "This one is flaky."]
    write_clip(project.host / "voice_kit", "s02", b"another sound")
    again = project.narrate()
    assert again.returncode == 0 and "2 lines again: the reference clip s02 changed" in again.shown, again.shown
    assert len(project.logged("checked")) == 5


@SSH_ONLY
def test_a_worker_that_is_off_stops_only_when_new_audio_is_needed(project):
    project.write("The first line.")
    assert project.narrate().returncode == 0
    cached = project.narrate(STOP="off")
    assert cached.returncode == 0 and "All narration of demo was already done" in cached.shown, cached.shown
    write_clip(project.repo / "voice_kit", "s02", b"another sound")
    stopped = project.narrate(STOP="off")
    assert stopped.returncode == 1 and "1 line again: the reference clip s02 changed" in stopped.shown
    assert "the GPU worker is off. Turn the machine on" in stopped.shown
    assert project.finished() == ["The first line."]


@SSH_ONLY
def test_a_worker_with_an_older_version_asks_for_a_deploy(project):
    project.write("The first line.")
    (project.host / "voice_kit" / "made_by.py").unlink()
    run = project.narrate()
    assert run.returncode == 1 and "older version of this project. Run explainer setup --gpu" in run.shown
    assert not project.wavs()


@KOKORO
def test_lines_with_no_note_of_what_made_them_are_made_again_once(project):
    project.write("The first line.")
    assert project.narrate().returncode == 0
    [record] = project.voice.glob("*.check.json")
    record.write_text(json.dumps({"version": CHECK_VERSION}))
    again = project.narrate()
    assert again.returncode == 0 and "1 line again: there is no note yet of what made them" in again.shown, again.shown
    assert "All narration of demo was already done" in project.narrate().shown


@SSH_ONLY
def test_a_line_made_again_keeps_the_take_the_user_chose(project):
    project.write("The first line.")
    project.voice.mkdir(parents=True)
    takes = project.voice / "retakes.json"
    takes.write_text(json.dumps({"The first line.": 3}))
    assert project.narrate().returncode == 0
    before = project.wavs()
    for folder in (project.repo, project.host):
        write_clip(folder / "voice_kit", "s02", b"another sound")
    assert "1 line again" in project.narrate().shown
    assert project.wavs() == before and json.loads(takes.read_text()) == {"The first line.": 3}


def result_of(run):
    assert run.stdout.startswith("{"), run.shown
    return json.loads(run.stdout)


def spoken(project):
    path = project.state / "spoken"
    return [line.split("|") for line in path.read_text().splitlines()] if path.exists() else []


def voices(project):
    return [voice for _, _, voice in spoken(project)]


def saved(project):
    path = project.voice.parent / "video.json"
    return json.loads(path.read_text()) if path.exists() else {}


@KOKORO
def test_a_voice_over_can_be_listened_to_and_nothing_is_finished_or_deleted(project):
    project.write("The first line.")
    result = result_of(project.narrate("--json"))
    assert (result["ok"], result["command"], result["video"]) == (True, "narrate", "demo")
    track = project.voice.parent / "track"
    assert [Path(path).name for path in result["files"]] == ["voiceover.wav", "timeline.json", "subtitles.srt", "captions.json"]
    assert all(Path(path).parent.samefile(track) and Path(path).stat().st_size for path in result["files"])
    assert result["details"] == {"voices": ["kokoro:af_heart"], "lines": 1, "new": 1}
    assert not (project.repo / "output").exists() and (project.voice.parent / "script.md").exists()
    assert not (project.voice / "pending.json").exists() and not (project.voice / "made_by.json").exists()


@KOKORO
def test_a_remotion_video_gets_its_track_and_fonts(project):
    project.write("The first line.")
    (project.voice.parent / "package.json").write_text("{}")
    result = result_of(project.narrate("--json"))
    public = project.voice.parent / "public"
    assert json.loads((public / "timeline.json").read_text())[0]["file"] and result["next"] == "explainer render demo"
    assert {path.suffix for path in (public / "fonts").iterdir()} == {".otf", ".ttf"}


@KOKORO
def test_a_failed_line_is_given_with_its_number_and_the_words_that_differ(project):
    project.write("The first line.", "This one is wrong.")
    run = project.narrate("--json", NARRATE_RETRIES="0")
    result = result_of(run)
    assert (run.returncode, result["reason"]) == (1, "lines_failed")
    [problem] = result["problems"]
    assert (problem["line"], problem["text"], problem["heard"]) == (2, "This one is wrong.", "Nothing like it.")


@KOKORO
def test_a_line_that_may_not_sound_right_is_a_warning_in_json(project):
    project.write("The first line.", "This one is paused.")
    result = result_of(project.narrate("--json"))
    [warning] = result["problems"]
    assert result["ok"] and warning["line"] == 2 and "2.0 s" in warning["warning"]


@KOKORO
def test_settings_in_config_env_reach_the_narration(project):
    (project.repo / "config.env").write_text("NARRATE_RETRIES=0\n")
    project.write("This one is wrong.")
    assert project.narrate().returncode == 1
    assert len(spoken(project)) == 1


@KOKORO
def test_the_publish_voice_is_remembered(project):
    project.write("The first line.")
    (project.voice.parent / "video.json").write_text('{"format": "landscape", "later": 1}')
    assert project.narrate("--publish").returncode == 0
    assert saved(project) == {"format": "landscape", "later": 1, "voice": "kokoro:bf_emma"}
    again = project.narrate(EXPLAINER_PUBLISH_VOICE="kokoro:bm_george")
    assert again.returncode == 0 and "already done" in again.shown and "kokoro:bf_emma" in again.shown
    project.write("The first line.", "A line added later.")
    assert project.narrate().returncode == 0
    assert project.explainer("redo", "demo", "first").returncode == 0
    assert voices(project) == ["bf_emma"] * 3


@KOKORO
def test_a_stopped_run_with_the_publish_voice_goes_on_with_it(project):
    project.write("The first line.")
    assert project.narrate("--publish", STOP="check").returncode == -signal.SIGKILL
    assert project.narrate().returncode == 0
    assert set(voices(project)) == {"bf_emma"}


@KOKORO
def test_names_are_checked_before_anything_is_made_or_saved(project):
    project.write("The first line.", "Then zorbQL helps.")
    for options in ([], ["--publish"], ["--names-only"]):
        run = project.narrate("--json", *options)
        result = result_of(run)
        assert (run.returncode, result["reason"], result["problems"]) == (1, "names_missing", [{"name": "zorbQL", "line": 2}])
    assert not spoken(project) and not saved(project)
    project.write("The first line.")
    checked = project.narrate("--names-only")
    assert checked.returncode == 0 and "Nothing was narrated" in checked.stdout
    assert not spoken(project) and not (project.voice / "pending.json").exists()


@SSH_ONLY
def test_fresh_makes_every_line_again_but_not_while_the_worker_is_off(project):
    project.write("The first line.", "The second line.")
    assert project.narrate().returncode == 0
    off = project.narrate("--fresh", STOP="off")
    assert off.returncode == 1 and "the GPU worker is off" in off.shown
    assert project.finished() == ["The first line.", "The second line."]
    again = project.narrate("--fresh")
    assert again.returncode == 0 and len(spoken(project)) == 4, again.shown


@SSH_ONLY
def test_redo_makes_only_the_lines_with_the_phrase(project):
    project.write("The first line.", "The second line.")
    assert project.narrate().returncode == 0
    run = project.explainer("redo", "demo", "SECOND", "--json")
    result = result_of(run)
    assert result["ok"] and result["command"] == "redo" and "take 2: The second line." in result["message"]
    assert project.takes() == {"The second line.": 1} and len(spoken(project)) == 3


@SSH_ONLY
def test_redo_changes_nothing_when_it_cannot_start(project):
    project.write("The first line.")
    assert project.narrate().returncode == 0
    off = project.explainer("redo", "demo", "first", STOP="off")
    assert off.returncode == 1 and project.takes() == {}
    assert "already done" in project.narrate(STOP="off").shown
    missing = project.explainer("redo", "demo", "nowhere", "--json")
    assert result_of(missing)["reason"] == "no_such_line" and project.takes() == {}


def without_bash(project):
    folder = project.state / "bin"
    folder.mkdir()
    (folder / "whisper-cli").symlink_to(project.state.parent / "bin" / "whisper-cli")
    return str(folder)


@KOKORO
def test_kokoro_needs_no_bash(project):
    project.write("The first line.", "This one is flaky.")
    run = project.narrate(PATH=without_bash(project))
    assert run.returncode == 0, run.shown


@SSH_ONLY
def test_without_bash_a_gpu_voice_reuses_finished_lines_and_stops_for_new_ones(project):
    project.write("The first line.")
    assert project.narrate().returncode == 0
    path = without_bash(project)
    cached = project.narrate(PATH=path)
    assert cached.returncode == 0, cached.shown
    project.write("The first line.", "The second line.")
    stopped = result_of(project.narrate("--json", PATH=path))
    assert stopped["reason"] == "bash_missing" and "WSL2" in stopped["next"]


SCENE = """from explainer import NarratedScene
from explainer.voice import VOICE_MINE


class Demo(NarratedScene):{voice}
    def construct(self):
        for text in ("The first line.", "The second line."):
            with self.vo(text):
                self.wait(0.1)
"""


def write_scene(project, voice=""):
    project.voice.parent.mkdir(parents=True, exist_ok=True)
    (project.voice.parent / "demo.py").write_text(SCENE.format(voice=f"\n    {voice}\n" if voice else ""))


@KOKORO
def test_a_scene_uses_the_publish_voice_and_keeps_it(project):
    pytest.importorskip("manim")
    write_scene(project)
    run = project.narrate("--publish", "--json")
    result = result_of(run)
    assert result["ok"] and result["details"] == {"voices": ["kokoro:bf_emma"], "lines": 2, "new": 2}, run.shown
    assert saved(project) == {"voice": "kokoro:bf_emma"}
    assert "already done" in project.narrate().shown
    timeline = json.loads((project.voice.parent / "timeline.json").read_text())
    assert all(line["file"] and "voice" not in line for line in timeline)


@KOKORO
def test_a_scene_that_sets_its_own_voice_stops_publish(project):
    pytest.importorskip("manim")
    write_scene(project, "VOICE = VOICE_MINE")
    result = result_of(project.narrate("--publish", "--json"))
    assert result["reason"] == "scene_sets_voice" and "take VOICE out of .work/demo/demo.py" in result["next"]
    assert result["problems"] == [{"line": 1, "voice": "kokoro:af_heart"}, {"line": 2, "voice": "kokoro:af_heart"}]
    assert not saved(project) and not spoken(project)
    assert project.narrate().returncode == 0
    assert set(voices(project)) == {"af_heart"}


def warned(run):
    return [problem["text"] for problem in result_of(run)["problems"] if "warning" in problem]


@LOCAL_GPU
def test_a_warning_lasts_until_a_successful_run_has_shown_it(project):
    notes = project.voice / "delivery.json"
    project.write("This one is paused.", "This one is wrong.")
    assert project.narrate(NARRATE_RETRIES="0").returncode == 1
    project.write("This one is paused.")
    assert warned(project.narrate("--json")) == ["This one is paused."] and notes.exists()
    project.write("This one is paused.", "The first line.")
    assert warned(project.narrate("--json")) == ["This one is paused."] and notes.exists()
    assert warned(project.narrate("--json")) == [] and not notes.exists()


@LOCAL_GPU
def test_redo_and_a_run_that_cannot_start_keep_the_other_warnings(project):
    project.write("This one is paused.", "Another one is paused.")
    both = ["This one is paused.", "Another one is paused."]
    assert warned(project.narrate("--json")) == both
    assert warned(project.explainer("redo", "demo", "another", "--json", NARRATE_RETRIES="0")) == both
    project.write(*both, "Then zorbQL helps.")
    assert project.narrate().returncode == 1
    project.write(both[0], "The first line.")
    assert warned(project.narrate("--json")) == both[:1]


@KOKORO
def test_an_old_warning_never_hides_that_new_audio_has_wrong_words(project):
    kokoro_model(project, b"old")
    project.write("This one is paused.")
    assert warned(project.narrate("--json")) == ["This one is paused."]
    kokoro_model(project, b"new")
    run = project.narrate("--json", STOP="wrong", NARRATE_RETRIES="0")
    assert (run.returncode, result_of(run)["reason"]) == (1, "lines_failed")
    assert warned(run) == []


@LOCAL_GPU
def test_a_gpu_that_goes_away_still_stops_a_run_with_wrong_words(project):
    project.write("This one is hesitant.", "This one is flaky.")
    run = project.narrate(STOP="retake")
    assert run.returncode != 0
    assert project.takes() == {"This one is hesitant.": 0, "This one is flaky.": 1}


@KOKORO
def test_a_warning_from_a_run_that_failed_is_listed_again_until_a_run_succeeds(project):
    project.write("This one is paused.", "Another one is paused.", "This one is wrong.")
    assert project.narrate(NARRATE_RETRIES="0").returncode == 1
    project.write("This one is paused.", "This one is right.")
    run = project.narrate()
    assert run.returncode == 0, run.shown
    report = run.shown.split(REPORT)[1]
    assert "This one is paused." in report and "Another one is paused." not in report
    assert (project.voice / "delivery.json").exists()
    assert REPORT not in project.narrate().shown


@LOCAL_GPU
def test_a_redo_lists_the_other_warnings_again(project):
    project.write("This one is paused.", "Another one is paused.")
    assert project.narrate(NARRATE_RETRIES="0").returncode == 0
    said = project.explainer("redo", "demo", "This one", NARRATE_RETRIES="0")
    report = said.stdout.split(REPORT)[1]
    assert said.returncode == 0 and "Another one is paused." in report
    assert project.takes() == {"This one is paused.": 1}


@LOCAL_GPU
def test_a_redo_is_not_undone_by_a_run_that_stops_at_once(project):
    project.write("This one is paused.", "This one is wrong.")
    assert project.narrate(NARRATE_RETRIES="0").returncode == 1
    assert project.explainer("redo", "demo", "paused", NARRATE_RETRIES="0").returncode == 1
    project.write("This one is paused.", "This one names QWXZ.")
    assert project.narrate().returncode == 1
    assert project.takes() == {"This one is paused.": 1}


@KOKORO
def test_rewording_one_line_lists_the_other_warning_again(project):
    project.write("This one is paused.", "Another one is paused.")
    assert project.narrate().returncode == 0
    project.write("This one is right.", "Another one is paused.")
    run = project.narrate()
    report = run.shown.split(REPORT)[1]
    assert run.returncode == 0 and "Another one is paused." in report and "This one" not in report
    assert (project.voice / "delivery.json").exists()
    assert REPORT not in project.narrate().shown
    assert not (project.voice / "delivery.json").exists()


@SSH_ONLY
def test_a_run_that_cannot_start_does_not_change_the_voice(project):
    project.write("The first line.")
    assert project.narrate().returncode == 0
    publish = {"EXPLAINER_PUBLISH_VOICE": "chatterbox:s02+s02"}
    assert project.explainer("redo", "demo", "nowhere", "--publish", **publish).returncode == 1
    assert project.explainer("redo", "demo", "first", "--publish", STOP="off", **publish).returncode == 1
    assert not saved(project) and "already done" in project.narrate().shown


@SSH_ONLY
def test_wrong_worker_settings_stop_only_a_run_that_needs_audio(project):
    project.write("The first line.")
    assert project.narrate().returncode == 0
    cached = project.narrate(GPU_HOST="")
    assert cached.returncode == 0 and "already done" in cached.shown, cached.shown
    project.write("The first line.", "The second line.")
    assert result_of(project.narrate("--json", GPU_HOST=""))["reason"] == "worker_not_usable"


def finish(project, *words, **env):
    return result_of(project.explainer(*words, "--json", **env))


@KOKORO
def test_finish_narrates_with_the_publish_voice_and_cleans_up(project):
    project.write("The first line.", "The second line.")
    result = finish(project, "finish", "demo", "--publish", PATH=without_bash(project))
    assert result["ok"], result["message"]
    assert set(voices(project)) == {"bf_emma"} and "kokoro:bf_emma" in result["message"]
    assert (project.repo / "output/demo/voiceover.wav").stat().st_size and not project.voice.parent.exists()


@KOKORO
def test_finish_lists_doubtful_lines_every_time_and_only_render_deletes(project):
    project.write("The first line.", "This one is paused.")
    for _ in range(3):
        result = finish(project, "finish", "demo")
        [warning] = result["problems"]
        assert result["ok"] and result["details"]["kept"] and warning["line"] == 2 and "2.0 s" in warning["warning"]
        assert (project.voice / "delivery.json").exists() and "explainer render demo" in result["next"]
    assert finish(project, "render", "demo")["ok"] and not project.voice.parent.exists()


@KOKORO
@pytest.mark.parametrize("problem", ["wrong", "check"])
def test_a_narration_that_fails_or_stops_never_finishes_or_deletes(project, problem):
    project.write("The first line.")
    output = project.repo / "output/demo/voiceover.wav"
    output.parent.mkdir(parents=True)
    output.write_bytes(b"an earlier result")
    run = project.explainer("finish", "demo", "--json", STOP=problem, NARRATE_RETRIES="0")
    assert run.returncode == (1 if problem == "wrong" else -signal.SIGKILL)
    assert "narration" in (project.voice.parent / "finish.log").read_text()
    result = finish(project, "render", "demo")
    assert (result["ok"], result["reason"]) == (False, "lines_missing")
    assert (project.voice.parent / "script.md").exists() and output.read_bytes() == b"an earlier result"


@SSH_ONLY
def test_a_fresh_narration_that_stops_leaves_nothing_to_render(project):
    project.write("The first line.")
    assert project.narrate().returncode == 0
    assert project.narrate("--fresh", STOP="wrong", NARRATE_RETRIES="0").returncode == 1
    assert finish(project, "render", "demo")["reason"] == "lines_missing" and project.voice.exists()


ONLY_THERE = """
import os, sys
from pathlib import Path
if not Path(__file__).resolve().is_relative_to(Path(os.environ["HOST"]).resolve()):
    (Path(os.environ["STATE"]) / "started here").touch()
    sys.exit("this must not run on this computer")
"""
NVIDIA_SMI = "import os, sys\nsys.exit(print(os.environ['FREE']) if 'FREE' in os.environ else 'no GPU')"


@pytest.fixture
def kokoro_there(tmp_path):
    project = Project(tmp_path, "ssh")
    project.env["EXPLAINER_VOICE"] = "kokoro:af_heart"
    shutil.copy(ROOT / "voice_kit" / "run_pending.sh", project.repo / "voice_kit")
    program(project.host / "voice_kit" / "run_pending.sh", "raise SystemExit('the older script of the worker ran')")
    for root in (project.repo, project.host):
        program(root / "voice_kit" / "engines" / "kokoro_gen.py", ONLY_THERE + GENERATE)
        for name in ("kokoro-v1.0.onnx", "voices-v1.0.bin"):
            path = root / "voice_kit" / "models" / "kokoro" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
    program(project.host / "voice_kit" / "whisper.cpp" / "build" / "bin" / "whisper-cli", WHISPER)
    program(tmp_path / "bin" / "whisper-cli", ONLY_THERE)
    program(tmp_path / "bin" / "nvidia-smi", NVIDIA_SMI)
    return project


def gpus(project):
    return set((project.state / "gpus").read_text().split("|")[:-1])


@pytest.mark.parametrize("command", [["narrate"], ["finish", "--keep"]], ids=["narrate", "finish"])
def test_with_remote_kokoro_and_whisper_run_only_on_the_worker(kokoro_there, command):
    project, (name, *options) = kokoro_there, command
    project.write("The first line.", "The second line.")
    run = project.explainer(name, "demo", "--remote", "--json", *options)
    assert result_of(run)["ok"], run.stderr
    assert project.finished() == ["The first line.", "The second line."] and len(list(project.voice.glob("*.words.json"))) == 2
    assert not (project.state / "started here").exists() and left_on_the_worker(project) == []
    timings = json.loads((project.voice.parent / "timings.jsonl").read_text().splitlines()[0])
    assert (timings["engine"], timings["compute"]) == ("kokoro", "ssh")


def test_with_remote_a_line_without_a_transcript_gets_estimated_word_times(kokoro_there):
    project = kokoro_there
    project.write("The first line.", "The second line.")
    assert project.narrate("--remote").returncode == 0
    first, second = sorted(project.wavs())
    for key, names in ((first, ["words", "whisper"]), (second, ["words"])):
        for name in names:
            (project.voice / f"{key}.{name}.json").unlink()
    run = project.narrate("--remote")
    assert run.returncode == 0 and "1 line without word timings; Whisper doesn't run here with --remote" in run.shown, run.shown
    assert [(project.voice / f"{key}.words.json").exists() for key in (first, second)] == [False, True]
    assert not (project.state / "started here").exists()


def test_redo_with_remote_stays_on_the_worker(kokoro_there):
    project = kokoro_there
    project.write("The first line.")
    assert project.narrate("--remote").returncode == 0
    run = project.explainer("redo", "demo", "first", "--remote")
    assert run.returncode == 0 and len(spoken(project)) == 2, run.stderr
    assert not (project.state / "started here").exists()


def test_a_retry_on_an_older_worker_changes_the_speed(kokoro_there):
    project = kokoro_there
    project.write("This one is wrong.")
    run = project.narrate("--remote", "--json")
    assert [speed for _, speed, _ in spoken(project)] == ["1.0", "1.03", "0.97"], run.shown
    assert result_of(run)["reason"] == "lines_failed" and result_of(run)["next"].endswith("explainer narrate demo --remote")
    assert not (project.state / "started here").exists()


def test_lines_made_on_the_worker_are_not_made_again_here_nor_the_other_way_round(kokoro_there, tmp_path):
    project = kokoro_there
    project.write("The first line.", "This one is flaky.")
    assert project.narrate("--remote").returncode == 0
    made, asked = len(spoken(project)), len(project.logged("asked"))
    here = project.narrate()
    assert here.returncode == 0 and "already done" in here.shown, here.shown
    assert len(spoken(project)) == made and len(project.logged("asked")) == asked
    shutil.copy(project.host / "voice_kit/whisper.cpp/build/bin/whisper-cli", tmp_path / "bin")
    for root in (project.repo, project.host):
        program(root / "voice_kit" / "engines" / "kokoro_gen.py", GENERATE)
    project.write("The first line.", "This one is flaky.", "A line made here.")
    assert project.narrate("--fresh").returncode == 0
    made = len(spoken(project))
    there = project.narrate("--remote")
    assert there.returncode == 0 and "already done" in there.shown and len(spoken(project)) == made, there.shown


@pytest.mark.parametrize(
    ("free", "gpu"),
    [("3072", "all"), ("3071", ""), ("[N/A]", ""), ("9000\n100", ""), (None, "")],
    ids=["free", "full", "unknown", "one full", "none"],
)
def test_the_check_of_kokoro_uses_the_gpu_only_when_it_has_room(kokoro_there, free, gpu):
    project = kokoro_there
    project.write("The first line.")
    run = project.narrate("--remote", **({"FREE": free} if free else {}))
    assert run.returncode == 0, run.shown
    assert gpus(project) == {gpu} and ("on the worker's CPU" in run.shown) == (not gpu)


def test_the_check_of_a_gpu_voice_always_uses_the_gpu(kokoro_there):
    project = kokoro_there
    program(project.repo / "voice_kit" / "run_pending.sh", GENERATE)
    project.write("The first line.")
    run = project.narrate(EXPLAINER_VOICE="chatterbox:s02", FREE="100")
    assert run.returncode == 0 and gpus(project) == {"all"}, run.shown


def test_kokoro_on_the_worker_waits_for_renders_and_not_for_training(kokoro_there):
    project = kokoro_there
    project.write("The first line.")
    before = {lane: lane_in_use(project, lane) for lane in ("gpu", "cpu")}
    assert [job.stdout.readline() for job in before.values()] == ["QUEUE started\n"] * 2
    before["cpu"].communicate()
    run = project.narrate("--remote")
    assert run.returncode == 0 and "waiting on the worker" not in run.shown, run.shown
    before["gpu"].communicate()
    render = lane_in_use(project, "cpu")
    assert render.stdout.readline() == "QUEUE started\n"
    with ThreadPoolExecutor() as pool:
        narrating = pool.submit(project.narrate, "--remote", "--fresh")
        time.sleep(5)
        assert not narrating.done() and len(spoken(project)) == 1
        render.communicate()
    assert "waiting on the worker: 1 job ahead" in narrating.result().shown


DOCKER = """
import os, sys
words = sys.argv[1:]
if words[0] != "run":
    sys.exit(1)
command = [word.replace("/opt/vk/venv/bin/python", sys.executable) for word in words[words.index("explainer-gpu:latest") + 1 :]]
os.execvp(sys.executable if command[0] == "python" else command[0], command)
"""


@pytest.mark.parametrize("runtime", ["native", "docker"])
def test_a_kokoro_that_changed_while_its_narration_waited_stops_it(kokoro_there, tmp_path, runtime):
    project = kokoro_there
    project.env["GPU_RUNTIME"] = runtime
    program(tmp_path / "bin" / "docker", DOCKER)
    project.write("The first line.")
    render = lane_in_use(project, "cpu")
    assert render.stdout.readline() == "QUEUE started\n"
    with ThreadPoolExecutor() as pool:
        narrating = pool.submit(project.narrate, "--remote", "--json")
        assert until(
            lambda: (project.voice / "made_by.json").exists() and len(list((project.host / ".cache/explainer-queue/cpu").iterdir())) == 2
        )
        for root in (project.repo, project.host):
            (root / "voice_kit/models/kokoro/kokoro-v1.0.onnx").write_bytes(b"another model")
        render.communicate()
    result = result_of(narrating.result())
    assert (result["reason"], result["next"]) == ("engine_changed", "explainer narrate demo --remote"), narrating.result().stderr
    assert not spoken(project) and not project.wavs() and left_on_the_worker(project) == []
    again = project.narrate("--remote")
    assert again.returncode == 0 and project.finished() == ["The first line."], again.shown


def test_with_remote_a_worker_that_is_off_reuses_finished_lines_and_never_falls_back(kokoro_there):
    project = kokoro_there
    project.write("The first line.")
    assert project.narrate("--remote").returncode == 0
    assert "already done" in project.narrate("--remote", STOP="off").shown
    project.write("The first line.", "The second line.")
    stopped = project.narrate("--remote", STOP="off")
    assert stopped.returncode == 1 and "the GPU worker is off" in stopped.shown and "leave out --remote" in stopped.shown
    assert len(spoken(project)) == 1 and not (project.state / "started here").exists()


def test_finish_on_a_worker_that_only_renders_says_how_to_set_it_up(kokoro_there):
    project = kokoro_there
    shutil.rmtree(project.host / "voice_kit")
    project.write("The first line.")
    run = project.explainer("finish", "demo", "--remote", "--json")
    result = result_of(run)
    assert not result["ok"] and "isn't set up for narration" in result["message"] and "explainer setup --gpu" in result["message"]
    assert not spoken(project) and (project.voice.parent / "script.md").exists()


@pytest.mark.parametrize("compute", ["", "local", "kaggle"])
def test_narrate_with_remote_needs_a_worker_over_ssh(kokoro_there, compute):
    project = kokoro_there
    project.write("The first line.")
    assert result_of(project.narrate("--remote", "--json", COMPUTE=compute, GPU_HOST=""))["reason"] == "no_remote_worker"
    assert not spoken(project)
