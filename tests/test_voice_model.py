import csv
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from explainer import app, config, voice_comparison

ROOT = Path(__file__).resolve().parents[1]
INFO = {
    "ssh": "compute: ssh (gpu:voice_kit); device picked there at run time (cuda, mps, then cpu)",
    "local": "compute: local (/repo/voice_kit; device picked at run time: cuda, mps, then cpu)",
    "kaggle": "compute: kaggle (training only, on a T4)",
    "none": "compute: none (Kokoro runs locally; set COMPUTE or GPU_HOST in config.env for other engines and training)",
}
NO_WORKER = "no compute backend for this: set GPU_HOST in config.env"
STAND_IN = """#!/usr/bin/env bash
here="$(dirname "$0")/stand-in"
[[ "$1" == info ]] && { cat "$here/info"; exit; }
echo "$*${VK_REFS:+ refs=$VK_REFS}${VIRTUAL_ENV:+ venv}" >> "$here/calls"
[[ -f "$here/$1.out" ]] && cat "$here/$1.out"
[[ -f "$here/$1.err" ]] && { cat "$here/$1.err" >&2; exit 3; }
exit 0
"""
WORKING = "35 %, 9000 MiB, 16311 MiB\nEpoch 3/300:  45%|####5     | 12/27 [00:05<00:06, 2.1update/s, loss=0.61, update=1234]\n"
SAVED = "model_600.pt\nmodel_1200.pt\nmodel_last.pt\ntrained_300.pt\nrun-20260101T000000000000Z.json\n"
NEW_VERSION = "choose a version that doesn't exist yet, then run: explainer voice train <version>"
WORKERS = ("ssh", "local", "kaggle")


@pytest.fixture
def studio(tmp_path, monkeypatch, capsys):
    root = tmp_path / "repo"
    kit, answers = root / "voice_kit", root / "scripts/stand-in"
    answers.mkdir(parents=True)
    kit.mkdir()
    (root / "scripts/compute.sh").write_text(STAND_IN)
    for source in (ROOT / "voice_kit").glob("*.py"):
        shutil.copy(source, kit)
    shutil.copy(ROOT / "voice_kit/heldout.txt", kit)
    shutil.copytree(ROOT / "voice_kit/scripts", kit / "scripts")
    (kit / "sessions").mkdir()
    monkeypatch.setattr(config, "ROOT", root)
    monkeypatch.setattr(config, "CONFIG_FILE", root / "config.env")
    monkeypatch.setenv("VIRTUAL_ENV", "/somewhere")
    monkeypatch.delenv("VK_REFS", raising=False)

    def use(backend):
        (answers / "info").write_text(INFO[backend] + "\n")
        if backend == "none":
            for verb in ("setup", "train", "status", "versions", "eval", "fetch"):
                (answers / f"{verb}.err").write_text(NO_WORKER + "\n")

    def answer(verb, out="", error=None):
        (answers / f"{verb}.out").write_text(out)
        if error:
            (answers / f"{verb}.err").write_text(error + "\n")

    def run(*argv):
        code = app.main([*argv, "--json"])
        out, err = capsys.readouterr()
        return code, json.loads(out), err

    def calls():
        log = answers / "calls"
        return log.read_text().splitlines() if log.exists() else []

    def clips(*statuses):
        (kit / "clips").mkdir(exist_ok=True)
        with open(kit / "clips/manifest.csv", "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["id", "session", "status", "duration", "tone", "file", "text", "heard"])
            for n, status in enumerate(statuses, 1):
                name = "" if status == "MISSING" else f"s{n:02d}.wav"
                writer.writerow([f"s{n:02d}", "02_a", status, 60, "ok", name, f"Line {n}.", f"Heard {n}."])
                if name:
                    (kit / "clips" / name).write_bytes(b"")

    def script(name, code):
        (kit / name).write_text(code)

    use("ssh")
    return SimpleNamespace(root=root, kit=kit, use=use, answer=answer, run=run, calls=calls, clips=clips, script=script)


def session(studio, recorded=(), takes=("part1", "part2", "freetalk_story")):
    folder = studio.kit / "sessions/02_general"
    folder.mkdir()
    lines = [f"Record as `{take}.wav` (take id `{take}`)." for take in takes]
    (folder / "script.md").write_text("\n".join(["Record with `explainer voice record 02_general <id>`.", *lines]))
    for take in recorded:
        (folder / f"{take}.wav").write_bytes(b"")
    return folder


@pytest.mark.parametrize("backend", WORKERS)
def test_setup_gpu_prepares_the_worker(studio, backend):
    studio.use(backend)
    studio.clips("OK", "FREE")
    studio.answer("setup", "installing\ndevice: cuda Some GPU\n")
    code, result, err = studio.run("setup", "--gpu")
    assert (code, result["ok"], result["command"], studio.calls()) == (0, True, "setup", ["setup"])
    assert "installing" in err and "device: cuda Some GPU" in result["message"]
    assert result["next"] == NEW_VERSION


@pytest.mark.parametrize(
    ("backend", "said"),
    [("ssh", "2 on this computer"), ("kaggle", "private Kaggle dataset"), ("local", "no clips are replaced")],
)
@pytest.mark.parametrize("command", [("setup", "--gpu"), ("voice", "train", "v2")])
def test_what_will_be_replaced_is_said_before_it_happens(studio, backend, said, command):
    studio.use(backend)
    studio.clips("OK", "FREE", "MISSING")
    studio.answer("setup", "installing\n")
    _, result, err = studio.run(*command)
    assert said in err[: err.index("installing")]
    assert said in result["message"]


def test_without_clips_the_ones_on_the_worker_stay(studio):
    _, result, err = studio.run("setup", "--gpu")
    assert "stay as they are" in err and "stay as they are" in result["message"]


@pytest.mark.parametrize("backend", WORKERS)
@pytest.mark.parametrize("command", [("setup", "--gpu"), ("voice", "train", "v2")])
def test_a_worker_that_cant_be_set_up_is_a_failure(studio, backend, command):
    studio.use(backend)
    studio.answer("setup", "installing\n", error="cmake is missing; install it")
    code, result, err = studio.run(*command)
    assert (code, result["reason"], studio.calls()) == (1, "worker_setup_failed", ["setup"])
    assert result["problems"] == [{"problem": "cmake is missing; install it"}]
    assert "cmake is missing" in err


@pytest.mark.parametrize(
    "command",
    [
        ("setup", "--gpu"),
        ("voice", "train", "v2"),
        ("voice", "status"),
        ("voice", "status", "v2"),
        ("voice", "eval", "v2"),
        ("voice", "eval", "v2", "--checkpoints", "600"),
    ],
)
def test_without_a_worker_the_next_step_is_to_choose_one(studio, command):
    studio.use("none")
    code, result, _ = studio.run(*command)
    assert (code, result["reason"], studio.calls()) == (1, "no_worker", [])
    assert "GPU_HOST" in result["next"]


def test_a_wrong_worker_setting_is_named(studio):
    (studio.root / "scripts/compute.sh").write_text("echo 'unknown COMPUTE=moon' >&2; exit 1\n")
    code, result, _ = studio.run("voice", "status")
    assert (code, result["reason"]) == (1, "worker_not_usable")
    assert "unknown COMPUTE=moon" in result["message"]


def test_without_bash_the_worker_cant_be_used(studio, monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    code, result, _ = studio.run("setup", "--gpu")
    assert (code, result["reason"]) == (1, "bash_missing")
    assert "WSL2" in result["next"]


@pytest.mark.parametrize("option", ["--check", "--training", "--models-only"])
def test_gpu_goes_with_no_other_option(studio, option):
    code, result, _ = studio.run("setup", "--gpu", option)
    assert (code, result["reason"], studio.calls()) == (2, "wrong_usage", [])


@pytest.mark.parametrize("backend", WORKERS)
def test_training_updates_the_worker_before_it_starts(studio, backend):
    studio.use(backend)
    studio.clips("OK")
    studio.answer("train", "training mine_v2 in background (pid 7)\n")
    code, result, _ = studio.run("voice", "train", "v2")
    assert (code, studio.calls()) == (0, ["setup", "train v2 300"])
    assert (result["command"], result["details"]) == ("voice train", {"version": "v2", "epochs": 300})
    assert "training mine_v2 in background" in result["message"]
    assert result["next"] == "explainer voice status v2"


def test_the_number_of_epochs_is_passed_on(studio):
    studio.run("voice", "train", "v2", "--epochs", "5")
    assert studio.calls()[-1] == "train v2 5"


def test_refused_clips_stop_training_before_the_worker_is_touched(studio):
    studio.clips("OK")
    studio.script("take_check.py", "import sys\nsys.exit('training refused: too boomy')\n")
    code, result, _ = studio.run("voice", "train", "v2")
    assert (code, result["reason"], studio.calls()) == (1, "clips_refused", [])
    assert result["problems"] == [{"problem": "training refused: too boomy"}]


@pytest.mark.parametrize("backend", WORKERS)
def test_training_that_doesnt_start_is_a_failure(studio, backend):
    studio.use(backend)
    studio.answer("train", error="no GPU found")
    code, result, _ = studio.run("voice", "train", "v2")
    assert (code, result["reason"], studio.calls()) == (1, "training_failed", ["setup", "train v2 300"])
    assert result["problems"] == [{"problem": "no GPU found"}]


@pytest.mark.parametrize("backend", ["ssh", "local"])
def test_status_shows_the_newest_version(studio, backend):
    studio.use(backend)
    studio.answer("versions", "v3\nv2\n")
    studio.answer("status", WORKING + SAVED)
    code, result, _ = studio.run("voice", "status")
    assert (code, studio.calls()) == (0, ["versions", "status v3"])
    assert result["details"] == {
        "version": "v3",
        "gpus": [{"busy_percent": 35, "memory_used_mib": 9000, "memory_total_mib": 16311}],
        "epoch": 3,
        "epochs": 300,
        "update": 1234,
        "loss": 0.61,
        "checkpoints": [600, 1200],
        "exported": [300],
    }
    for shown in ("v3", "epoch 3 of 300", "update 1234", "35% busy", "600, 1200"):
        assert shown in result["message"]


def test_status_shows_the_version_you_name(studio):
    studio.answer("status", WORKING + "no checkpoints yet\n")
    _, result, _ = studio.run("voice", "status", "v1")
    assert studio.calls() == ["status v1"]
    assert (result["details"]["version"], result["details"]["checkpoints"]) == ("v1", [])
    assert "none saved yet" in result["message"]


def test_status_shows_exported_checkpoints_whose_raw_files_are_gone(studio):
    studio.answer("status", WORKING + "trained_300.pt\ntrained_600.pt\n")
    _, result, _ = studio.run("voice", "status", "v1")
    assert (result["details"]["checkpoints"], result["details"]["exported"]) == ([], [300, 600])
    assert "Exported, ready to narrate with: 300, 600" in result["message"]
    assert "none saved yet" not in result["message"]


def test_status_says_when_the_gpu_is_idle(studio):
    studio.answer("status", WORKING.replace("35 %", "0 %") + SAVED)
    assert "idle" in studio.run("voice", "status", "v1")[1]["message"]


@pytest.mark.parametrize(
    ("backend", "said", "step"),
    [
        ("ssh", WORKING + SAVED, "explainer voice status v2"),
        ("ssh", "35 %, 9000 MiB, 16311 MiB\n" + SAVED, "explainer voice status v2"),
        ("ssh", WORKING.replace("35 %", "0 %") + SAVED, "explainer voice eval v2 --checkpoints 600 1200"),
        ("ssh", WORKING.replace("3/300", "300/300") + SAVED, "explainer voice status v2"),
        ("local", WORKING.replace("3/300", "300/300").partition("\n")[2] + SAVED, "explainer voice eval v2 --checkpoints 600 1200"),
        ("kaggle", 'me/x has status "KernelWorkerStatus.RUNNING"\n', "explainer voice status v2"),
        ("kaggle", 'me/x has status "KernelWorkerStatus.COMPLETE"\n', "explainer voice eval v2"),
    ],
)
def test_the_next_step_after_a_status_can_be_run_as_it_is(studio, backend, said, step):
    studio.use(backend)
    studio.answer("status", said)
    assert studio.run("voice", "status", "v2")[1]["next"] == step


def test_status_of_a_version_without_any_progress(studio):
    studio.answer("status", "0 %, 1 MiB, 16311 MiB\nno checkpoints yet\n")
    code, result, _ = studio.run("voice", "status", "v9")
    assert code == 0 and "no progress to show yet" in result["message"]


def test_status_on_kaggle_lists_the_runs(studio):
    studio.use("kaggle")
    studio.answer("versions", "v2\n")
    studio.answer(
        "status",
        'me/train-v2 has status "KernelWorkerStatus.ERROR"\nFailure message: "out of memory"\nme/train-v2-r2 has status "KernelWorkerStatus.RUNNING"\n',
    )
    _, result, _ = studio.run("voice", "status")
    assert result["details"] == {
        "version": "v2",
        "runs": [
            {"run": "me/train-v2", "status": "error", "reason": 'Failure message: "out of memory"'},
            {"run": "me/train-v2-r2", "status": "running"},
        ],
    }
    assert "me/train-v2-r2: running" in result["message"] and "out of memory" in result["message"]


def test_status_before_any_training(studio):
    code, result, _ = studio.run("voice", "status")
    assert (code, result["reason"], result["next"]) == (1, "nothing_trained", "explainer voice train v2")


@pytest.mark.parametrize("backend", WORKERS)
@pytest.mark.parametrize("version", [(), ("v2",)])
def test_a_status_that_cant_be_read_is_a_failure(studio, backend, version):
    studio.use(backend)
    studio.answer("status" if version else "versions", error="ssh: connect to host gpu: timed out")
    code, result, _ = studio.run("voice", "status", *version)
    assert (code, result["reason"]) == (1, "status_failed")
    assert result["problems"] == [{"problem": "ssh: connect to host gpu: timed out"}]


@pytest.mark.parametrize("backend", ["ssh", "local"])
def test_eval_without_checkpoints_lists_them_and_scores_nothing(studio, backend):
    studio.use(backend)
    studio.answer("status", WORKING + SAVED)
    code, result, _ = studio.run("voice", "eval", "v2")
    assert (code, studio.calls()) == (0, ["status v2"])
    assert result["details"] == {"version": "v2", "checkpoints": [600, 1200]}
    assert "Nothing was scored" in result["message"]
    assert result["next"] == "explainer voice eval v2 --checkpoints 600 1200"


def test_eval_on_kaggle_downloads_the_checkpoints_to_list_them(studio):
    studio.use("kaggle")
    folder = studio.kit / "ckpts/mine_v2"
    folder.mkdir(parents=True)
    for name in ("trained_900.pt", "trained_1200.pt", "vocab.txt"):
        (folder / name).write_bytes(b"")
    _, result, _ = studio.run("voice", "eval", "v2")
    assert studio.calls() == ["fetch v2"]
    assert result["details"]["checkpoints"] == [900, 1200]


def test_eval_before_a_checkpoint_is_saved(studio):
    studio.answer("status", WORKING + "no checkpoints yet\n")
    code, result, _ = studio.run("voice", "eval", "v2")
    assert (code, result["reason"], result["next"]) == (1, "no_checkpoints", "explainer voice status v2")


@pytest.mark.parametrize("backend", WORKERS)
def test_eval_scores_and_copies_the_samples_back(studio, backend):
    studio.use(backend)
    folder = studio.kit / "generated/eval/mine_v2"
    folder.mkdir(parents=True)
    scores = {
        "zero-shot": {"similarity": 0.8, "samples": []},
        "trained_600": {"similarity": 0.9, "samples": [], "against_zero_shot": {"similarity": 0.1, "by_seed": {"42": 0.1}}},
    }
    (folder / "results.json").write_text(json.dumps({"checkpoints": scores}))
    code, result, _ = studio.run("voice", "eval", "v2", "--checkpoints", "600", "1200", "--refs", "02_s02+02_s05")
    assert (code, studio.calls()) == (0, ["eval v2 600 1200 refs=02_s02+02_s05", "fetch v2"])
    assert result["files"] == [str(folder / "results.json")]
    assert result["details"]["scores"]["trained_600"] == {
        "similarity": 0.9,
        "against_zero_shot": {"similarity": 0.1, "by_seed": {"42": 0.1}},
    }
    assert "EXPLAINER_VOICE=mine:ftv2-<N>:02_s02+02_s05:tuned" in result["next"]


@pytest.mark.parametrize("backend", WORKERS)
@pytest.mark.parametrize("step", ["eval", "fetch"])
def test_an_eval_that_fails_is_a_failure(studio, backend, step):
    studio.use(backend)
    studio.answer(step, error="none of the sentences in heldout.txt have a verified recording")
    code, result, _ = studio.run("voice", "eval", "v2", "--checkpoints", "600")
    assert (code, result["reason"]) == (1, "eval_failed")
    assert "heldout.txt" in result["problems"][0]["problem"]


VOICES = ("mine:ftv2-600:02_s02+02_s05:tuned", "chatterbox:02_s02+02_s05", "kokoro:af_heart")


def on_scale(raw, points, low=None, high=None):
    return {"raw": raw, "points": points, "low": points if low is None else low, "high": points if high is None else high}


def compared(**changes):
    rest = {"pitch_spread": 6.5, "tone_db": -1.0, "tone": "ok"}
    read = {"lines_right": 23, "lines_read": 24, "speed": 4.2}
    fine, clone, stock = VOICES
    return {
        "lines": [{"clip": "02_s08", "text": "Fresh bread."}],
        "your_recordings": {"similarity": on_scale(0.9, 100), "mel_db": on_scale(0, 100), **rest},
        "voices": {
            fine: {
                "similarity": on_scale(0.89, 97, 95, 99),
                "mel_db": on_scale(6, 40),
                **rest,
                **read,
                "peak_gpu_mib": 3072,
                "trained_on": [],
            },
            clone: {"similarity": on_scale(0.88, 96), "mel_db": on_scale(7, 30), **rest, **read, "peak_gpu_mib": None},
            stock: {"similarity": on_scale(0.5, 2), "mel_db": on_scale(10, -1), **rest, **read, "peak_gpu_mib": 0},
        },
        "other_speakers": {"similarity": on_scale(0.49, 0), "mel_db": on_scale(9.9, 0), **rest, "speakers": ["am_adam"]},
        "ties": {"similarity": [[fine, clone]], "mel_db": []},
        "shortlist": [fine, clone],
        "samples": {},
        **changes,
    }


@pytest.fixture
def comparison(studio, monkeypatch):
    def run(report, *argv):
        done = voice_comparison.compute

        def compute(verb, name, *voices):
            answer = done(verb, name, *voices)
            if report:
                folder = studio.kit / "generated/eval" / name
                folder.mkdir(parents=True)
                (folder / "results.json").write_text(json.dumps(report))
            return answer

        monkeypatch.setattr(voice_comparison, "compute", compute)
        return studio.run("voice", "eval", "--voices", *(argv or VOICES))

    return run


@pytest.mark.parametrize("backend", ["ssh", "local"])
def test_voices_are_compared_in_one_table(studio, comparison, backend):
    studio.use(backend)
    code, result, _ = comparison(compared())
    (call,) = studio.calls()
    assert (code, result["command"]) == (0, "voice eval")
    assert call.split()[0] == "compare" and tuple(call.split()[2:]) == VOICES
    lines = result["message"].splitlines()
    starts = ("your recordings", *VOICES, "other speakers")
    table = [next(line for line in lines if line.startswith(start)) for start in starts]
    assert [lines.index(line) for line in table] == list(range(lines.index(table[0]), lines.index(table[0]) + 5))
    assert "97 (95 to 99)" in table[1] and "0.890" in table[1] and "23 of 24" in table[1] and "4.2x" in table[1] and "3.0 GB" in table[1]
    assert "not measured" in table[2] and "none (CPU)" in table[3]
    assert result["files"][0].endswith("results.json") and "samples" not in result["details"]
    assert "EXPLAINER_VOICE" in result["next"]


def test_a_comparison_names_ties_and_leaves_the_choice_to_the_ear(comparison):
    message = comparison(compared())[1]["message"]
    assert f"Ties on similarity (the difference is within the spread between takes): {VOICES[0]} and {VOICES[1]}." in message
    assert "Ties on mel match (the difference is within the spread between takes): none." in message
    assert "only make this shortlist" in message and "by ear" in message


@pytest.mark.parametrize(("trained_on", "said"), [(["02_s08"], "was trained on 02_s08"), (None, "no complete run record")])
def test_a_comparison_says_when_a_voice_may_know_the_lines(comparison, trained_on, said):
    report = compared()
    report["voices"][VOICES[0]]["trained_on"] = trained_on
    assert said in comparison(report)[1]["message"]


def test_a_comparison_that_fails_is_a_failure(studio, comparison):
    studio.answer("compare", error="chatterbox:s99 can't be compared: there is no verified clip called s99")
    code, result, _ = comparison(None)
    assert (code, result["reason"]) == (1, "eval_failed")
    assert "s99" in result["problems"][0]["problem"]


@pytest.mark.parametrize("extra", [("v2",), ("--refs", "s01"), ("--checkpoints", "600")])
def test_voices_dont_mix_with_checkpoints(studio, extra):
    code, result, _ = studio.run("voice", "eval", *extra, "--voices", "kokoro:af_heart")
    assert (code, result["reason"], studio.calls()) == (2, "wrong_usage", [])


@pytest.mark.parametrize("voice", ["af_heart", "kokoro:", "mine:ft3000:s01:loud", "chatterbox:s01;id", "dia:s01", "kokoro:$(id)"])
def test_voices_that_dont_fit_never_reach_the_worker(studio, voice):
    code, result, _ = studio.run("voice", "eval", "--voices", voice)
    assert (code, studio.calls(), result["next"]) == (2, [], "explainer voice eval --help")


@pytest.mark.parametrize(
    "argv",
    [
        ("train", "v2; rm -rf x"),
        ("train", "../v2"),
        ("train", "v2", "--epochs", "0"),
        ("eval", "v2", "--checkpoints", "last"),
        ("eval", "v2", "--checkpoints", "600", "--refs", "a b"),
        ("status", "$(id)"),
        ("new", "../x"),
        ("record", "a/b"),
        ("bogus",),
        (),
        ("train", "v2", "--bogus"),
        ("status", "v1", "v2"),
    ],
)
def test_words_that_dont_fit_never_reach_the_worker(studio, argv):
    code, result, _ = studio.run("voice", *argv)
    assert (code, result["ok"], studio.calls()) == (2, False, [])
    assert result["next"].startswith("explainer voice")


@pytest.mark.parametrize("step", ["new", "record", "train", "eval"])
def test_a_missing_name_is_a_missing_option(studio, step):
    code, result, _ = studio.run("voice", step)
    assert (code, result["reason"], result["command"]) == (2, "missing_option", f"voice {step}")


def test_voice_help_lists_every_step(capsys):
    with pytest.raises(SystemExit):
        app.main(["voice", "--help"])
    text = capsys.readouterr().out
    assert all(f"explainer {name}" in text for name in app.COMMANDS if name.startswith("voice "))


def test_a_new_session_names_its_first_take(studio):
    code, result, _ = studio.run("voice", "new", "03_x", "--packs", "conversational", "numbers", "--prompts", "story", "explain")
    script = studio.kit / "sessions/03_x/script.md"
    assert (code, result["files"]) == (0, [str(script)])
    text = script.read_text()
    assert "take id `part2`" in text and "take id `freetalk_story`" in text and "take id `freetalk_explain`" in text
    assert result["details"] == {"session": "03_x", "takes": ["part1", "part2", "freetalk_story", "freetalk_explain"]}
    assert result["next"] == "explainer voice record 03_x part1"


def test_talk_sets_the_number_of_prompts(studio):
    result = studio.run("voice", "new", "03_x", "--packs", "core numbers", "--talk", "2")[1]
    assert [take.split("_")[0] for take in result["details"]["takes"]] == ["part1", "part2", "freetalk", "freetalk"]


def test_a_session_that_exists_is_kept(studio):
    script = session(studio) / "script.md"
    before = script.read_text()
    code, result, _ = studio.run("voice", "new", "02_general")
    assert (code, result["reason"], script.read_text()) == (1, "session_not_made", before)
    assert "already exists" in result["problems"][0]["problem"]


RECORDER = "import json, sys\nfrom pathlib import Path\nprint('recording')\nPath(__file__).with_name('args.json').write_text(json.dumps(sys.argv[1:]))\n"
KEEPS = RECORDER + "(Path(__file__).parent / 'sessions' / sys.argv[1] / f'{sys.argv[2]}.wav').write_bytes(b'')\n"


@pytest.fixture
def person(monkeypatch):
    monkeypatch.setattr("explainer.voice_commands.person_present", lambda: True)


def test_record_picks_the_first_take_not_recorded_yet(studio, person):
    session(studio, recorded=["part1"])
    studio.script("record.py", KEEPS)
    code, result, _ = studio.run("voice", "record", "02_general")
    assert (code, json.loads((studio.kit / "args.json").read_text())) == (0, ["02_general", "part2"])
    assert result["details"]["take"] == "part2"
    assert result["next"] == "explainer voice record 02_general freetalk_story"


def test_after_the_last_take_the_next_step_is_to_process(studio, person):
    session(studio, recorded=["part1", "part2"])
    studio.script("record.py", KEEPS)
    assert studio.run("voice", "record", "02_general")[1]["next"] == "explainer voice process"


def test_a_named_take_and_a_new_microphone(studio, person):
    session(studio, recorded=["part1"])
    studio.script("record.py", KEEPS)
    studio.run("voice", "record", "02_general", "part1", "--choose-mic")
    assert json.loads((studio.kit / "args.json").read_text()) == ["02_general", "part1", "--choose-mic"]


def test_when_every_take_is_recorded_nothing_is_recorded(studio, person):
    session(studio, recorded=["part1", "part2", "freetalk_story"])
    code, result, _ = studio.run("voice", "record", "02_general")
    assert (code, result["next"]) == (0, "explainer voice process")
    assert "Every take" in result["message"]


def test_a_take_that_isnt_kept_is_a_failure(studio, person):
    session(studio)
    studio.script("record.py", RECORDER + "sys.exit(1)\n")
    code, result, _ = studio.run("voice", "record", "02_general")
    assert (code, result["reason"], result["next"]) == (1, "not_recorded", "explainer voice record 02_general part1")


@pytest.mark.parametrize("recorded", [(), ("part1",)])
def test_a_saved_take_counts_even_if_the_recorder_ends_with_an_error(studio, person, recorded):
    folder = session(studio, recorded=recorded)
    for take in recorded:
        os.utime(folder / f"{take}.wav", (1, 1))
    studio.script("record.py", KEEPS + "sys.exit(1)\n")
    code, result, _ = studio.run("voice", "record", "02_general", "part1")
    assert (code, result["details"]["take"]) == (0, "part1")


def test_an_older_take_doesnt_count_as_a_new_one(studio, person):
    session(studio, recorded=["part1"])
    studio.script("record.py", RECORDER + "sys.exit(1)\n")
    assert studio.run("voice", "record", "02_general", "part1")[1]["reason"] == "not_recorded"


def test_recording_needs_a_person(studio):
    session(studio)
    code, result, _ = studio.run("voice", "record", "02_general")
    assert (code, result["reason"], result["next"]) == (1, "needs_a_person", "explainer voice record 02_general part1")


@pytest.mark.parametrize(("name", "take", "reason"), [("09_x", "part1", "no_such_session"), ("02_general", "part9", "no_such_take")])
def test_a_wrong_session_or_take_is_named(studio, person, name, take, reason):
    session(studio)
    code, result, _ = studio.run("voice", "record", name, take)
    assert (code, result["reason"]) == (1, reason)


def test_ctrl_c_only_reaches_the_recorder(studio):
    session(studio)
    studio.script(
        "record.py", "import time\ntry:\n    print('ready', flush=True)\n    time.sleep(20)\nexcept KeyboardInterrupt:\n    pass\n" + KEEPS
    )
    code = (
        "import sys\nfrom pathlib import Path\nfrom explainer import app, config, voice_commands\n"
        f"config.ROOT = Path({str(studio.root)!r})\nvoice_commands.person_present = lambda: True\n"
        "sys.exit(app.main(['voice', 'record', '02_general', '--json']))"
    )
    started = subprocess.Popen(
        [sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True
    )
    assert started.stderr.readline() == "ready\n"
    os.killpg(started.pid, 2)
    out, _ = started.communicate(timeout=20)
    assert (started.returncode, json.loads(out)["ok"]) == (0, True)


def spoken(path, level):
    rate = 48000
    rng = np.random.default_rng(1)
    t = np.arange(rate * 8) / rate
    voice = level * np.sin(2 * np.pi * 150 * t) * (np.sin(2 * np.pi * 1.5 * t) > 0) + rng.normal(0, 0.03 * level, len(t))
    voice[: rate * 2] = 0
    sf.write(path, voice + rng.normal(0, 1e-4, len(t)), rate, subtype="PCM_24")


@pytest.mark.parametrize(("level", "code", "reason"), [(0.2, 0, None), (0.000001, 1, "take_blocked")])
def test_check_reports_on_a_take_without_a_person(studio, level, code, reason):
    folder = session(studio)
    spoken(folder / "part1.wav", level)
    got, result, _ = studio.run("voice", "record", "02_general", "part1", "--check")
    assert (got, result["reason"]) == (code, reason)
    assert result["details"]["report"] == json.loads((folder / "part1.qc.json").read_text())
    assert ("BLOCKED" in result["message"]) == bool(code)
    assert [problem["problem"] for problem in result["problems"]] == result["details"]["report"]["block"]


def test_check_works_in_a_folder_without_a_script(studio):
    folder = studio.kit / "sessions/02_general"
    folder.mkdir()
    spoken(folder / "part1.wav", 0.2)
    code, result, _ = studio.run("voice", "record", "02_general", "part1", "--check")
    assert (code, result["next"]) == (0, "explainer voice process")


def test_a_check_that_cant_be_done_keeps_the_old_report(studio):
    folder = session(studio, recorded=["part1"])
    (folder / "part1.qc.json").write_text('{"block": []}')
    code, result, _ = studio.run("voice", "record", "02_general", "part1", "--check")
    assert (code, result["reason"]) == (1, "check_failed")
    assert (folder / "part1.qc.json").read_text() == '{"block": []}'


def test_check_without_a_take_lists_the_recorded_ones(studio):
    session(studio, recorded=["part2"])
    code, result, _ = studio.run("voice", "record", "02_general", "--check")
    assert (code, result["reason"]) == (2, "missing_option")
    assert "part2" in result["message"] and "part1" not in result["message"]


def test_check_without_a_take_in_a_missing_session(studio):
    code, result, err = studio.run("voice", "record", "09_typo", "--check")
    assert (code, result["reason"]) == (1, "no_such_session")
    assert "Traceback" not in err


def test_check_without_a_take_or_a_script_lists_the_recordings(studio):
    folder = studio.kit / "sessions/02_general"
    folder.mkdir()
    (folder / "part7.wav").write_bytes(b"")
    code, result, _ = studio.run("voice", "record", "02_general", "--check")
    assert (code, result["reason"]) == (2, "missing_option") and "part7" in result["message"]


def test_ctrl_c_lets_the_script_clean_up(studio):
    studio.script(
        "process.py",
        "import time\nfrom pathlib import Path\ntry:\n    print('ready', flush=True)\n    time.sleep(20)\n"
        "finally:\n    time.sleep(1)\n    Path(__file__).with_name('cleaned-up').touch()\n",
    )
    code = (
        "import sys\nfrom pathlib import Path\nfrom explainer import app, config\n"
        f"config.ROOT = Path({str(studio.root)!r})\nsys.exit(app.main(['voice', 'process', '--json']))"
    )
    started = subprocess.Popen(
        [sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True
    )
    assert started.stderr.readline() == "ready\n"
    os.killpg(started.pid, 2)
    out, _ = started.communicate(timeout=20)
    assert (started.returncode, json.loads(out)["reason"]) == (1, "stopped")
    assert (studio.kit / "cleaned-up").exists()


def test_check_of_a_take_that_isnt_recorded(studio):
    session(studio)
    code, result, _ = studio.run("voice", "record", "02_general", "part1", "--check")
    assert (code, result["reason"]) == (1, "no_such_take")


def test_process_reports_the_clips_that_need_another_take(studio):
    studio.clips("OK", "FREE", "CHECK", "MISSING")
    studio.script("process.py", "import sys\nprint('args', sys.argv[1:])\n")
    code, result, err = studio.run("voice", "process", "--fresh")
    assert code == 0 and "args ['--fresh']" in err
    assert result["details"] == {"clips": 3, "usable": 2, "minutes": 2.0, "boomy": 0}
    assert [(p["clip"], p["status"]) for p in result["problems"]] == [("s03", "CHECK"), ("s04", "MISSING")]
    assert result["problems"][0]["heard"] == "Heard 3."
    assert result["next"] == NEW_VERSION


def test_process_with_nothing_recorded(studio):
    session(studio)
    code, result, _ = studio.run("voice", "process")
    assert code == 0 and "No clips" in result["message"] and "no sentence could be used" in result["message"]
    assert result["next"] == "record a take, then run: explainer voice process"


def test_a_failed_process_is_a_failure(studio):
    studio.script("process.py", "import sys\nprint('working')\nsys.exit('02_a/part1.wav: kept changing')\n")
    code, result, _ = studio.run("voice", "process")
    assert (code, result["reason"]) == (1, "process_failed")
    assert result["problems"] == [{"problem": "02_a/part1.wav: kept changing"}]


@pytest.mark.parametrize(
    ("target", "command"),
    [
        (["deploy-gpu"], "setup --gpu"),
        (["session", "name=02_a"], 'voice new "02_a"'),
        (
            ["session", "name=02_a", "packs=core numbers", "talk=4", "prompts=story explain"],
            'voice new "02_a" --packs "core numbers" --talk 4 --prompts "story explain"',
        ),
        (["record", "session=02_a", "take=part1"], 'voice record "02_a" "part1"'),
        (["record", "session=02_a", "take=part1", "mic=change", "check=1"], 'voice record "02_a" "part1" --choose-mic --check'),
        (["voice-process"], "voice process"),
        (["voice-process", "fresh=1"], "voice process --fresh"),
        (["train", "version=v2"], 'voice train "v2"'),
        (["train", "version=v2", "epochs=9"], 'voice train "v2" --epochs "9"'),
        (["train-status", "version=v2"], 'voice status "v2"'),
        (["train-eval", "version=v2", "ckpts=600 1200"], 'voice eval "v2" --checkpoints 600 1200'),
        (["train-eval", "version=v2", "ckpts=600", "refs=02_s02+02_s05"], 'voice eval "v2" --checkpoints 600 --refs "02_s02+02_s05"'),
    ],
)
def test_make_calls_the_command(target, command):
    printed = subprocess.run(["make", "-n", *target], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    assert printed.strip().splitlines()[-1] == f"uv run explainer {command}"


WORKER_SSH = '#!/usr/bin/env bash\ncd "$HOST" && exec bash -c "$2"\n'


@pytest.mark.parametrize("backend", ["ssh", "local", "kaggle"])
def test_compute_sh_lists_versions_newest_first(tmp_path, backend):
    kit = tmp_path / "repo/voice_kit"
    shutil.copytree(ROOT / "scripts", tmp_path / "repo/scripts", ignore=shutil.ignore_patterns("review"))
    (tmp_path / "ssh").write_text(WORKER_SSH)
    (tmp_path / "uname").write_text("#!/bin/sh\necho Linux\n")
    for name in ("ssh", "uname"):
        (tmp_path / name).chmod(0o755)
    folder = kit / "generated/kaggle" if backend == "kaggle" else kit
    folder.mkdir(parents=True)
    names = ["mine_{}.runs"] if backend == "kaggle" else ["train_mine_{}.log", "ckpts/mine_{}"]
    for age, version in enumerate(["v3", "v2", "v2.first-part"]):
        for name in names:
            path = folder / name.format(version)
            if name.startswith("ckpts") and version != "v2.first-part":
                path.mkdir(parents=True)
                os.utime(path, (1e9 + age, 1e9 + age))
            elif not name.startswith("ckpts") and (backend != "kaggle" or version != "v2.first-part"):
                path.write_text("")
                os.utime(path, (1e9 - age, 1e9 - age))
    (folder / "ckpts/mine").mkdir(parents=True)
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "HOST": str(tmp_path / "repo"), "COMPUTE": backend, "GPU_HOST": "gpu"}
    done = subprocess.run(["bash", str(tmp_path / "repo/scripts/compute.sh"), "versions"], env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert list(dict.fromkeys(done.stdout.split())) == ["v3", "v2"]


def test_compute_sh_fails_when_the_worker_has_no_folder_yet(tmp_path):
    (tmp_path / "ssh").write_text(WORKER_SSH)
    (tmp_path / "ssh").chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "HOST": str(tmp_path),
        "COMPUTE": "ssh",
        "GPU_HOST": "gpu",
        "GPU_DIR": "none",
    }
    done = subprocess.run(["bash", str(ROOT / "scripts/compute.sh"), "versions"], env=env, capture_output=True, text=True)
    assert done.returncode != 0
