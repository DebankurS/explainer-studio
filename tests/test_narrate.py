import json
import os
import shutil
import signal
import subprocess
import sys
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
import json, os, sys
from pathlib import Path
import numpy as np
import soundfile as sf
sys.path.insert(0, os.environ["ENGINES"])
from kokoro_gen import retry_speed
attempt = int((sys.argv + ["0"])[3])
items, out, said = json.loads(Path(sys.argv[1]).read_text()), Path(sys.argv[2]), Path(os.environ["STATE"]) / "said"
out.mkdir(parents=True, exist_ok=True)
said.mkdir(exist_ok=True)
if os.environ.get("STOP") == "retake" and any("seed" in item for item in items):
    sys.exit("the GPU went away")
for item in items:
    first = "seed" not in item and not attempt
    paused = "paused" in item["text"] or (first and ("hesitant" in item["text"] or "worsening" in item["text"]))
    half, silence = 0.1 * np.sin(2 * np.pi * 220 * np.arange(12000) / 24000), np.zeros(48000 if paused else 0)
    sf.write(out / f"{item['key']}.wav", np.concatenate([half, silence, half, np.zeros(4800)]), 24000, subtype="PCM_16")
    wrong = "wrong" in item["text"] or ("flaky" in item["text"] and first) or ("worsening" in item["text"] and not first)
    with open(said.parent / "spoken", "a") as f:
        f.write(f"{item['key']}|{retry_speed(item.get('speed', 1.0), attempt)}|{item.get('voice')}\\n")
    (said / item["key"]).write_text("Nothing like it." if wrong else item["text"])
"""

WHISPER = """
import json, os, signal, sys
from pathlib import Path
import soundfile as sf
state = Path(os.environ["STATE"])
if os.environ.get("STOP") == "check":
    os.killpg(0, signal.SIGKILL)
for flag, wav in zip(sys.argv, sys.argv[1:]):
    if flag == "-f":
        key = Path(wav).stem
        with open(state / "checked", "a") as f:
            f.write(key + "\\n")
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

RSYNC = """
import os, signal, subprocess, sys
args = [os.path.join(os.environ["HOST"], a.removeprefix("gpu:")) if a.startswith("gpu:") else a for a in sys.argv[1:]]
code = subprocess.run([os.environ["RSYNC"], *args]).returncode
if os.environ.get("STOP") == "copied" and any("_checked/" in a for a in args):
    os.killpg(0, signal.SIGKILL)
sys.exit(code)
"""

REALPATH = "import os, sys\nprint(os.path.realpath(sys.argv[-1]))"
UNAME = "print('Linux')"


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
        self.state.mkdir()
        for name in ("scripts", "explainer"):
            shutil.copytree(ROOT / name, self.repo / name, ignore=shutil.ignore_patterns("review", "__pycache__"))
        shutil.copytree(ROOT / "gpu", self.repo / "gpu", ignore=shutil.ignore_patterns(".venv"))
        fake_worker(self.repo / "voice_kit")
        program(self.repo / "voice_kit" / "engines" / "kokoro_gen.py", GENERATE)
        fake_worker(self.host / "voice_kit")
        shutil.copytree(self.repo / "explainer", self.host / "voice_kit" / "explainer")
        (self.host / "voice_kit" / "generated").mkdir()
        programs = {"uv": UV, "whisper-cli": WHISPER, "ssh": SSH, "rsync": RSYNC, "realpath": REALPATH, "uname": UNAME}
        for name, code in programs.items():
            program(folder / "bin" / name, code)
        clean = {k: v for k, v in os.environ.items() if not k.startswith(("EXPLAINER_", "GPU_", "COMPUTE", "NARRATE_", "VK_", "KOKORO_"))}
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
            "COMPUTE": compute,
        }
        if compute == "ssh":
            self.env["GPU_HOST"] = "gpu"

    def write(self, *lines):
        self.voice.parent.mkdir(parents=True, exist_ok=True)
        (self.voice.parent / "script.md").write_text("\n\n".join(lines) + "\n")

    def narrate(self, **env):
        command = ["bash", str(self.repo / "scripts" / "narrate.sh"), str(self.voice.parent / "script.md")]
        return subprocess.run(
            command, cwd=self.repo, env={**self.env, **env}, capture_output=True, text=True, start_new_session=True, timeout=120
        )

    def redo(self, match):
        command = [sys.executable, "-m", "explainer.cli", "redo", str(self.voice.parent), match]
        subprocess.run(command, cwd=self.repo, env=self.env, check=True, capture_output=True)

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
    assert again.returncode == 0, again.stdout + again.stderr
    assert len(set(project.logged("checked"))) == 2
    assert project.finished() == ["The first line.", "The second line."]


@pytest.mark.parametrize("project", [""], indirect=True)
def test_checked_lines_are_reused(project):
    project.write("The first line.")
    assert project.narrate().returncode == 0
    again = project.narrate()
    assert again.returncode == 0 and "all narration already cached" in again.stdout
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
    assert "This one is wrong." in run.stdout + run.stderr and "heard: Nothing like it." in run.stdout + run.stderr
    assert "after 3 tries" in run.stderr and "reword those lines" in run.stderr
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
    assert again.returncode == 0, again.stdout + again.stderr
    assert len(project.logged("checked")) == 2
    assert project.finished() == ["The first line."]


REPORT = "right words but may not sound right:"
GPU_VOICE = pytest.mark.parametrize("project", ["ssh", "local"], indirect=True, ids=["gpu-over-ssh", "gpu-on-this-machine"])
LOCAL_GPU = pytest.mark.parametrize("project", ["local"], indirect=True)


@GPU_VOICE
def test_a_line_with_a_long_pause_gets_a_new_take(project):
    project.write("The first line.", "This one is hesitant.")
    run = project.narrate()
    assert run.returncode == 0, run.stdout + run.stderr
    assert "WARN" in run.stdout + run.stderr and "2.0 s" in run.stdout + run.stderr
    assert project.takes() == {"This one is hesitant.": 1}
    assert len(project.logged("checked")) == 3
    assert REPORT not in run.stdout


@LOCAL_GPU
def test_a_line_that_still_sounds_wrong_after_the_last_try_is_kept_and_reported(project):
    project.write("The first line.", "This one is paused.")
    run = project.narrate()
    assert run.returncode == 0, run.stdout + run.stderr
    assert project.takes() == {"This one is paused.": 2}
    assert project.finished().count("This one is paused.") == 3
    report = run.stdout.split(REPORT)[1]
    assert "This one is paused." in report and "2.0 s" in report and "make redo video=demo" in report
    assert len(project.logged("checked")) == 4
    assert (project.voice / "delivery.json").exists()
    assert "all narration already cached" in project.narrate().stdout
    assert not (project.voice / "delivery.json").exists()


@LOCAL_GPU
def test_new_takes_with_wrong_words_fall_back_to_the_take_with_the_right_words(project):
    project.write("The first line.", "This one is worsening.")
    run = project.narrate()
    assert run.returncode == 0, run.stdout + run.stderr
    assert project.takes() == {"This one is worsening.": 0}
    assert "This one is worsening." in run.stdout.split(REPORT)[1]
    assert "all narration already cached" in project.narrate().stdout


@LOCAL_GPU
def test_wrong_words_still_fail_next_to_a_line_that_only_sounds_wrong(project):
    project.write("This one is paused.", "This one is worsening.", "This one is wrong.")
    run = project.narrate(NARRATE_RETRIES="1")
    assert run.returncode == 1
    assert "after 2 tries" in run.stderr
    assert project.takes() == {"This one is paused.": 1, "This one is worsening.": 0, "This one is wrong.": 1}
    assert len(project.logged("checked")) == 6
    report = run.stdout.split(REPORT)[1]
    assert "This one is paused." in report and "This one is worsening." in report and "This one is wrong." not in report


@KOKORO
def test_a_kokoro_line_that_sounds_wrong_is_only_reported(project):
    project.write("The first line.", "This one is paused.", "This one is flaky.")
    run = project.narrate()
    assert run.returncode == 0, run.stdout + run.stderr
    assert project.finished() == ["The first line.", "This one is flaky.", "This one is paused."]
    assert len(project.logged("checked")) == 4
    report = run.stdout.split(REPORT)[1]
    assert "This one is paused." in report and "punctuation" in report and "make redo" not in report


@pytest.mark.parametrize("project", ["ssh"], indirect=True)
def test_a_worker_that_does_not_check_delivery_yet_says_so_and_narration_goes_on(project):
    old = project.host / "voice_kit" / "verify.py"
    old.write_text(old.read_text().replace("write_delivery(", "(lambda *_: None)("))
    project.write("This one is paused.")
    run = project.narrate()
    assert run.returncode == 0, run.stdout + run.stderr
    assert "make deploy-gpu" in run.stdout + run.stderr
    assert project.finished() == ["This one is paused."]


@LOCAL_GPU
def test_a_new_take_that_is_never_made_leaves_the_take_with_the_right_words(project):
    project.write("This one is hesitant.")
    run = project.narrate(STOP="retake")
    assert run.returncode == 0 and "the GPU went away" in run.stderr, run.stdout + run.stderr
    assert (project.repo / "output" / "demo" / "voiceover.wav").exists()
    assert project.takes() == {"This one is hesitant.": 0}
    assert "This one is hesitant." in run.stdout.split(REPORT)[1]
    assert "all narration already cached" in project.narrate().stdout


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
    assert again.returncode == 0 and "2 lines again: the voice model changed" in again.stdout, again.stdout + again.stderr
    assert len(project.logged("checked")) == 4


@SSH_ONLY
def test_a_changed_clip_asks_for_a_deploy_and_then_makes_the_lines_again(project):
    project.write("The first line.", "This one is flaky.")
    assert project.narrate().returncode == 0
    assert len(project.logged("asked")) == 1
    write_clip(project.repo / "voice_kit", "s02", b"another sound")
    stopped = project.narrate()
    assert stopped.returncode == 1 and "the reference clip s02" in stopped.stderr and "make deploy-gpu" in stopped.stderr
    assert project.finished() == ["The first line.", "This one is flaky."]
    write_clip(project.host / "voice_kit", "s02", b"another sound")
    again = project.narrate()
    assert again.returncode == 0 and "2 lines again: the reference clip s02 changed" in again.stdout, again.stdout + again.stderr
    assert len(project.logged("checked")) == 5


@SSH_ONLY
def test_a_worker_that_is_off_stops_only_when_new_audio_is_needed(project):
    project.write("The first line.")
    assert project.narrate().returncode == 0
    cached = project.narrate(STOP="off")
    assert cached.returncode == 0 and "all narration already cached" in cached.stdout, cached.stdout + cached.stderr
    write_clip(project.repo / "voice_kit", "s02", b"another sound")
    stopped = project.narrate(STOP="off")
    assert stopped.returncode == 1 and "1 line again: the reference clip s02 changed" in stopped.stdout
    assert "the GPU machine is off. Turn the machine on" in stopped.stderr
    assert project.finished() == ["The first line."]


@SSH_ONLY
def test_a_worker_with_an_older_version_asks_for_a_deploy(project):
    project.write("The first line.")
    (project.host / "voice_kit" / "made_by.py").unlink()
    run = project.narrate()
    assert run.returncode == 1 and "older version of this project. Run make deploy-gpu" in run.stderr
    assert not project.wavs()


@KOKORO
def test_lines_with_no_note_of_what_made_them_are_made_again_once(project):
    project.write("The first line.")
    assert project.narrate().returncode == 0
    [record] = project.voice.glob("*.check.json")
    record.write_text(json.dumps({"version": CHECK_VERSION}))
    again = project.narrate()
    assert again.returncode == 0 and "1 line again: there is no note yet of what made them" in again.stdout, again.stdout + again.stderr
    assert "all narration already cached" in project.narrate().stdout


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
    assert "1 line again" in project.narrate().stdout
    assert project.wavs() == before and json.loads(takes.read_text()) == {"The first line.": 3}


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
    assert run.returncode == 0, run.stdout + run.stderr
    report = run.stdout.split(REPORT)[1]
    assert "This one is paused." in report and "Another one is paused." not in report
    assert (project.voice / "delivery.json").exists()
    assert REPORT not in project.narrate().stdout


@LOCAL_GPU
def test_a_redo_lists_the_other_warnings_again(project):
    project.write("This one is paused.", "Another one is paused.")
    assert project.narrate(NARRATE_RETRIES="0").returncode == 0
    project.redo("This one")
    said = project.narrate(NARRATE_RETRIES="0")
    report = said.stdout.split(REPORT)[1]
    assert said.returncode == 0 and "Another one is paused." in report
    assert project.takes() == {"This one is paused.": 1}


@LOCAL_GPU
def test_a_redo_is_not_undone_by_a_run_that_stops_at_once(project):
    project.write("This one is paused.", "This one is wrong.")
    assert project.narrate(NARRATE_RETRIES="0").returncode == 1
    project.redo("paused")
    project.write("This one is paused.", "This one names QWXZ.")
    assert project.narrate().returncode == 1
    assert project.takes() == {"This one is paused.": 1}


@KOKORO
def test_rewording_one_line_lists_the_other_warning_again(project):
    project.write("This one is paused.", "Another one is paused.")
    assert project.narrate().returncode == 0
    project.write("This one is right.", "Another one is paused.")
    run = project.narrate()
    report = run.stdout.split(REPORT)[1]
    assert run.returncode == 0 and "Another one is paused." in report and "This one" not in report
    assert (project.voice / "delivery.json").exists()
    assert REPORT not in project.narrate().stdout
    assert not (project.voice / "delivery.json").exists()
