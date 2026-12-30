import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from explainer import app, config, setup
from voice_kit import downloads

ROOT = Path(__file__).resolve().parents[1]
MODEL = b"model weights"
TOOLS = {name: "" for name in ("ffmpeg", "ffprobe", "whisper-cli", "latex", "dvisvgm", "npm", "brew")} | {"node": "echo v22.13.0"}


@pytest.fixture
def computer(tmp_path, monkeypatch):
    root, bin_folder, published = tmp_path / "repo", tmp_path / "bin", tmp_path / "published"
    for folder in (root / "voice_kit", bin_folder, published):
        folder.mkdir(parents=True)
    shutil.copy(ROOT / "config.example.env", root)
    for name, script in TOOLS.items():
        (bin_folder / name).write_text(f"#!/bin/sh\n{script}\n")
        (bin_folder / name).chmod(0o755)
    log = tmp_path / "downloads.log"
    (bin_folder / "curl").write_text(f'#!/bin/sh\necho x >> "{log}"\nexec {shutil.which("curl")} "$@"\n')
    (bin_folder / "curl").chmod(0o755)
    for name in ("whisper", "kokoro", "kokoro-voices", "deep-filter-darwin-arm64"):
        source = published / name
        source.write_bytes(MODEL)
        pin = downloads.FILES[name]._replace(url=source.as_uri(), sha256=hashlib.sha256(MODEL).hexdigest())
        monkeypatch.setitem(downloads.FILES, name, pin)
    for name in ("COMPUTE", "GPU_HOST", "EXPLAINER_VOICE", "EXPLAINER_PUBLISH_VOICE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PATH", str(bin_folder))
    monkeypatch.setattr(config, "ROOT", root)
    monkeypatch.setattr(config, "CONFIG_FILE", root / "config.env")
    monkeypatch.setattr(setup, "TEX_FOLDER", str(tmp_path / "no-tex"))
    monkeypatch.setattr(setup, "KERNEL", tmp_path / "no-kernel")
    monkeypatch.setattr(setup, "worker", lambda: ("none", None))
    monkeypatch.setattr(setup, "shortcut", lambda root, again, check: ("type explainer", None))
    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    monkeypatch.setattr(platform, "machine", lambda: "arm64")
    model = lambda name: root / "voice_kit" / downloads.FILES[name].path
    count = lambda: len(log.read_text().splitlines()) if log.exists() else 0
    return SimpleNamespace(root=root, bin=bin_folder, published=published, model=model, downloads=count)


def snapshot(folder):
    return {path: (path.stat().st_mtime_ns, path.read_bytes() if path.is_file() else None) for path in [folder, *folder.rglob("*")]}


def problem_with(result, text):
    return next(problem for problem in result.problems if text in problem["problem"])


def test_a_fresh_copy_becomes_ready(computer):
    result = setup.setup()
    assert (result.ok, result.problems) == (True, [])
    assert (computer.root / "config.env").read_text() == (ROOT / "config.example.env").read_text()
    assert all(computer.model(name).read_bytes() == MODEL for name in ("whisper", "kokoro", "kokoro-voices"))
    assert not (computer.root / "voice_kit/tools").exists()
    assert "created config.env" in result.message and result.next == "explainer new <name>"


def test_a_second_run_downloads_nothing_and_keeps_the_settings(computer):
    setup.setup()
    assert computer.downloads() == 3
    (computer.root / "config.env").write_text("EXPLAINER_VOICE=kokoro:bm_george\n")
    before = snapshot(computer.root)
    result = setup.setup()
    assert result.ok and "kokoro:bm_george" in result.message
    assert (computer.downloads(), snapshot(computer.root)) == (3, before)


def test_an_interrupted_download_is_never_used(computer):
    whisper = computer.model("whisper")
    partial = whisper.with_name(f"{whisper.name}.part")
    partial.parent.mkdir(parents=True)
    partial.write_bytes(MODEL[:4])
    assert problem_with(setup.setup(check=True), "Whisper")
    assert setup.setup().ok
    assert whisper.read_bytes() == MODEL and not partial.exists()


def test_a_download_that_fails_is_reported_with_everything_else(computer):
    (computer.published / "whisper").unlink()
    (computer.bin / "ffmpeg").unlink()
    result = setup.setup()
    assert (result.ok, result.reason) == (False, "setup_incomplete")
    assert "download" in problem_with(result, "whisper")["problem"]
    assert problem_with(result, "ffmpeg")
    assert not computer.model("whisper").exists()
    assert computer.model("kokoro").exists()


def test_a_download_with_the_wrong_checksum_is_refused(computer):
    (computer.published / "kokoro").write_bytes(b"something else")
    result = setup.setup()
    assert not result.ok
    assert "checksum" in problem_with(result, "kokoro")["problem"]
    assert not computer.model("kokoro").exists()


@pytest.mark.parametrize("check", [False, True])
def test_a_damaged_model_is_named_and_left_alone(computer, check):
    setup.setup()
    computer.model("whisper").write_bytes(b"damaged")
    result = setup.setup(check=check)
    assert not result.ok
    assert "delete it" in problem_with(result, computer.model("whisper").name)["fix"]
    assert computer.model("whisper").read_bytes() == b"damaged"


def test_without_curl_the_next_step_is_to_install_it(computer):
    (computer.bin / "curl").unlink()
    result = setup.setup()
    assert "install curl" in problem_with(result, "curl")["fix"]


@pytest.mark.parametrize("tool", ["ffmpeg", "ffprobe", "whisper-cli"])
def test_a_missing_tool_that_every_video_needs_fails(computer, tool):
    (computer.bin / tool).unlink()
    result = setup.setup()
    problem = problem_with(result, "whisper-cli" if tool == "whisper-cli" else "ffmpeg")
    assert not result.ok
    assert problem["needed for"] == "every video"
    assert "brew install" in problem["fix"]


@pytest.mark.parametrize(
    ("tools", "stopped", "still"),
    [
        (["latex"], "Manim", "Remotion videos and voice-overs"),
        (["dvisvgm"], "Manim", "Remotion videos and voice-overs"),
        (["node"], "Remotion", "Manim videos and voice-overs"),
        (["npm"], "Remotion", "Manim videos and voice-overs"),
        (["latex", "node"], "Manim and Remotion", "voice-overs"),
    ],
)
def test_a_tool_that_one_style_needs_only_stops_that_style(computer, tools, stopped, still):
    for tool in tools:
        (computer.bin / tool).unlink()
    result = setup.setup()
    assert result.ok
    assert f"ready to make {still}." in result.message
    assert f"{stopped} videos won't work" in result.message
    assert len(result.problems) == len(tools)


def test_latex_is_found_where_macos_installs_it(computer, monkeypatch, tmp_path):
    folder = tmp_path / "texbin"
    folder.mkdir()
    for tool in ("latex", "dvisvgm"):
        (computer.bin / tool).rename(folder / tool)
    monkeypatch.setattr(setup, "TEX_FOLDER", str(folder))
    assert setup.setup().problems == []


@pytest.mark.parametrize(
    ("version", "works"),
    [("v18.20.0", False), ("v20.18.9", False), ("v20.19.0", True), ("v22.12.0", False), ("v23.5.0", False), ("v24.0.0", True), ("", False)],
)
def test_node_must_be_a_version_remotion_videos_accept(computer, version, works):
    (computer.bin / "node").write_text(f"#!/bin/sh\necho {version}\n")
    assert (setup.setup().problems == []) == works


def test_the_node_versions_match_the_template():
    engines = json.loads((ROOT / "templates/remotion/package.json").read_text())["engines"]["node"]
    assert engines == "^20.19.0 || ^22.13.0 || >=24"
    assert setup.NODE_VERSIONS == "20.19, 22.13, 24 or newer"


@pytest.mark.parametrize(
    ("system", "extra", "expected"),
    [("Linux", "apt-get", "sudo apt install"), ("Linux", None, "https://"), ("Windows", None, "https://")],
)
def test_install_steps_fit_the_system(computer, monkeypatch, system, extra, expected):
    monkeypatch.setattr(platform, "system", lambda: system)
    if extra:
        shutil.copy(computer.bin / "npm", computer.bin / extra)
    for tool in ("ffmpeg", "whisper-cli", "latex"):
        (computer.bin / tool).unlink()
    problems = setup.setup(check=True).problems
    fixes = [problem["fix"] for problem in problems if "installed" in problem["problem"]]
    assert len(fixes) == 3 and all(expected in fix for fix in fixes)


def test_a_mac_without_homebrew_is_told_to_get_it_first(computer):
    (computer.bin / "brew").unlink()
    (computer.bin / "ffmpeg").unlink()
    assert "https://brew.sh" in problem_with(setup.setup(), "ffmpeg")["fix"]


def test_whisper_cpp_is_the_version_the_gpu_worker_builds():
    pinned = re.search(r"^WHISPER_CPP_REF=(\S+)$", (ROOT / "scripts/compute.sh").read_text(), re.M).group(1)
    assert f"--branch {pinned} " in setup.INSTALL["whisper-cli"]["apt"]


@pytest.mark.parametrize("ready", [False, True])
def test_check_changes_nothing(computer, ready):
    if ready:
        setup.setup()
    before, downloaded = snapshot(computer.root), computer.downloads()
    result = setup.setup(check=True)
    assert result.ok == ready
    assert (snapshot(computer.root), computer.downloads()) == (before, downloaded)


def test_check_on_a_fresh_copy_names_everything_setup_would_do(computer):
    result = setup.setup(check=True)
    assert [problem["problem"].split()[0] for problem in result.problems] == ["config.env", "Whisper", "Kokoro", "Kokoro's"]
    assert result.next == "uv run explainer setup"
    (computer.bin / "ffmpeg").unlink()
    assert setup.setup(check=True).next == "fix the listed problems, then run: uv run explainer setup"


def test_the_voice_and_the_worker_are_shown(computer, monkeypatch):
    monkeypatch.setattr(setup, "worker", lambda: ("ssh (gpu-box:voice_kit)", None))
    monkeypatch.setenv("EXPLAINER_VOICE", "mine:ftv2-2400:s02+s05:tuned")
    result = setup.setup()
    assert result.ok
    assert "Voice: mine:ftv2-2400:s02+s05:tuned (runs on the GPU worker)" in result.message
    assert "Publish voice: kokoro:af_heart (runs on this computer)" in result.message
    assert "GPU worker: ssh (gpu-box:voice_kit)" in result.message


@pytest.mark.parametrize("worker", ["none (Kokoro runs locally)", "kaggle (training only)"])
def test_a_voice_that_needs_a_gpu_worker_isnt_ready_without_one(computer, monkeypatch, worker):
    monkeypatch.setattr(setup, "worker", lambda: (worker, None))
    monkeypatch.setenv("EXPLAINER_VOICE", "chatterbox:s02")
    result = setup.setup()
    assert not result.ok
    assert problem_with(result, "GPU worker")["needed for"] == "every video"


def test_with_the_setting_every_voice_runs_on_the_worker(computer, monkeypatch):
    monkeypatch.setattr(setup, "worker", lambda: ("ssh (gpu-box:voice_kit)", None))
    monkeypatch.setenv("EXPLAINER_REMOTE", "yes")
    result = setup.setup()
    assert result.ok and result.message.count("(runs on the GPU worker)") == 2 and "this computer)" not in result.message
    assert "GPU worker: ssh (gpu-box:voice_kit), for every command that can use it (EXPLAINER_REMOTE=yes)" in result.message
    (computer.bin / "whisper-cli").unlink()
    assert not setup.setup().ok


@pytest.mark.parametrize("worker", ["none (Kokoro runs locally)", "local (here)", "kaggle (training only)", "not usable"])
def test_the_setting_without_a_worker_over_ssh_isnt_ready(computer, monkeypatch, worker):
    monkeypatch.setattr(setup, "worker", lambda: (worker, None))
    monkeypatch.setenv("EXPLAINER_REMOTE", "yes")
    result = setup.setup()
    found = problem_with(result, "EXPLAINER_REMOTE=yes needs a GPU worker over SSH")
    assert not result.ok and found["needed for"] == "every video" and "EXPLAINER_REMOTE=no" in found["fix"]
    assert found["problem"].endswith(worker.partition(" (")[0]) and "Voice: kokoro:af_heart (runs on this computer)" in result.message


def test_another_value_of_the_setting_is_a_problem(computer, monkeypatch):
    monkeypatch.delenv("EXPLAINER_REMOTE")
    setup.setup()
    (computer.root / "config.env").write_text("EXPLAINER_REMOTE=always\n")
    result = setup.setup(check=True)
    assert not result.ok and "yes or no" in problem_with(result, "EXPLAINER_REMOTE=always")["fix"]


def test_a_publish_voice_without_a_worker_only_stops_publishing(computer, monkeypatch):
    monkeypatch.setenv("EXPLAINER_PUBLISH_VOICE", "chatterbox:s02")
    result = setup.setup()
    assert result.ok and problem_with(result, "GPU worker")["needed for"] == "the publish voice"


@pytest.mark.parametrize("voice", ["nonsense:a", "kokoro"])
def test_a_voice_that_doesnt_exist_is_named(computer, monkeypatch, voice):
    monkeypatch.setenv("EXPLAINER_VOICE", voice)
    result = setup.setup()
    assert not result.ok and problem_with(result, f"EXPLAINER_VOICE={voice}")


@pytest.mark.parametrize(("compute", "shown"), [("kaggle", "kaggle (training only"), ("local", "local (")])
def test_the_worker_comes_from_compute_sh(monkeypatch, compute, shown):
    monkeypatch.setenv("COMPUTE", compute)
    text, problem = setup.worker()
    assert text.startswith(shown) and problem is None


def test_the_worker_is_looked_up_in_the_repo_not_the_current_folder(monkeypatch, tmp_path):
    (tmp_path / "repo/scripts").mkdir(parents=True)
    (tmp_path / "repo/scripts/compute.sh").write_text("pwd -P\n")
    monkeypatch.setattr(config, "ROOT", tmp_path / "repo")
    monkeypatch.chdir(tmp_path)
    assert setup.worker() == (str((tmp_path / "repo").resolve()), None)


def test_a_wrong_worker_setting_is_a_problem(monkeypatch):
    monkeypatch.setenv("COMPUTE", "bogus")
    text, problem = setup.worker()
    assert text == "not usable"
    assert "bogus" in problem["problem"]


def test_the_graphics_card_in_wsl2_is_shown(computer, monkeypatch, tmp_path):
    kernel = tmp_path / "version"
    kernel.write_text("Linux version 6.6 (Microsoft)")
    monkeypatch.setattr(setup, "KERNEL", kernel)
    assert "WSL2: no graphics card found" in setup.setup().message
    (computer.bin / "nvidia-smi").write_text("#!/bin/sh\necho 'Some GPU, 1.0, 8 GB'\n")
    (computer.bin / "nvidia-smi").chmod(0o755)
    assert "WSL2: Some GPU, 1.0, 8 GB" in setup.setup().message


def test_the_shortcut_is_shown_and_never_stops_setup(computer, monkeypatch):
    calls = []
    answer = lambda *arguments: calls.append(arguments) or ("not ready", ("The shortcut broke", "run: something"))
    monkeypatch.setattr(setup, "shortcut", answer)
    for check in (False, True):
        result = setup.setup(check=check)
        assert "Shortcut: not ready" in result.message
        assert result.ok and result.next == "uv run explainer new <name>"
        assert problem_with(result, "shortcut broke") == setup.problem("The shortcut broke", "typing just explainer", "run: something")
    assert setup.setup().ok
    assert calls[:2] == [(computer.root, "uv run explainer setup", False), (computer.root, "uv run explainer setup", True)]


def test_make_models_leaves_the_shortcut_alone(computer, monkeypatch):
    monkeypatch.setattr(setup, "shortcut", lambda *arguments: pytest.fail("make models touched the shortcut"))
    assert setup.setup(models_only=True).next == "uv run explainer new <name>"
    assert "Shortcut" not in setup.setup(models_only=True).message


def test_the_command_passes_its_options_on(capsys, computer):
    assert app.main(["setup", "--check", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["reason"] == "setup_incomplete"
    assert not (computer.root / "config.env").exists()
    assert app.main(["setup", "--json"]) == 0
    out = capsys.readouterr().out
    assert json.loads(out)["ok"]


def test_make_models_only_gets_the_models(capsys, computer):
    for tool in ("ffmpeg", "node"):
        (computer.bin / tool).unlink()
    assert app.main(["setup", "--models-only", "--training"]) == 0
    assert "The denoiser (in voice_kit/)" in capsys.readouterr().out
    assert os.access(computer.model("deep-filter-darwin-arm64"), os.X_OK)
    assert computer.model("whisper").exists()
    assert not (computer.root / "config.env").exists()


def test_the_denoiser_of_an_unknown_system_is_a_problem(computer, monkeypatch):
    monkeypatch.setattr(platform, "machine", lambda: "riscv64")
    result = setup.setup(training=True, models_only=True)
    assert not result.ok and problem_with(result, "riscv64")


@pytest.mark.parametrize(("arguments", "options"), [([], ""), (["training=1"], " --training")])
def test_make_models_calls_the_command(arguments, options):
    printed = subprocess.run(["make", "-n", "models", *arguments], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    assert printed.splitlines()[-1] == f"uv run explainer setup --models-only{options}"


@pytest.mark.parametrize(
    ("options", "again"),
    [
        ({"training": True, "models_only": True}, "uv run explainer setup --training"),
        ({"models_only": True}, "uv run explainer setup"),
        ({"training": True}, "uv run explainer setup --training"),
    ],
)
def test_the_next_step_repeats_the_same_options(computer, options, again):
    (computer.published / "deep-filter-darwin-arm64").unlink()
    (computer.published / "whisper").unlink()
    assert setup.setup(**options).next == f"fix the listed problems, then run: {again}"
    check = setup.setup(check=True, **options)
    assert check.next == again
    assert problem_with(check, "Whisper")["fix"] == f"run: {again}"


@pytest.mark.parametrize("command", [ways[way] for ways in setup.INSTALL.values() for way in ("brew", "apt") if way in ways])
def test_install_commands_can_be_pasted_into_a_terminal(command):
    subprocess.run(["bash", "-n", "-c", command], check=True)


def test_the_whisper_cpp_steps_can_be_repeated_after_a_failure(tmp_path):
    fakes = {"sudo": "", "cmake": '[ ! -e "$HOME/broken" ]', "git": 'for folder; do :; done\n[ ! -e "$folder" ] && mkdir "$folder"'}
    for name, script in fakes.items():
        (tmp_path / name).write_text(f"#!/bin/sh\n{script}\n")
        (tmp_path / name).chmod(0o755)
    (tmp_path / "broken").touch()
    env = {"HOME": str(tmp_path), "PATH": f"{tmp_path}:/usr/bin:/bin"}
    paste = lambda: subprocess.run(["bash", "-c", setup.INSTALL["whisper-cli"]["apt"]], env=env).returncode
    assert paste() != 0
    (tmp_path / "broken").unlink()
    assert paste() == 0
