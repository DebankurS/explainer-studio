import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from explainer.shortcut import shortcut

ROOT = Path(__file__).resolve().parents[1]
PROGRAM = "explainer.exe" if os.name == "nt" else "explainer"
AGAIN = "uv run explainer setup"
PROJECT = """
[project]
name = "explainer-studio"
version = "1.0.0"
requires-python = ">=3.13"
dependencies = ["heldback"]

[project.scripts]
explainer = "explainer.app:main"

[build-system]
requires = ["uv_build>=0.9,<1"]
build-backend = "uv_build"

[tool.uv]
no-index = true
find-links = ["wheels"]

[tool.uv.build-backend]
module-name = "explainer"
module-root = ""
"""
APP = """
import json
import os
import sys
from importlib.metadata import version
from pathlib import Path

from explainer.shortcut import shortcut

ROOT = Path(__file__).resolve().parents[1]


def main():
    seen = {"root": str(ROOT), "folder": os.getcwd(), "arguments": sys.argv[1:], "heldback": version("heldback")}
    if sys.argv[1:2] == ["setup"]:
        seen["shown"], seen["problem"] = shortcut(ROOT, "uv run explainer setup", "--check" in sys.argv)
    print(json.dumps(seen))
    return int(os.environ.get("EXIT_WITH", "0"))
"""


def publish(copy, version):
    info = f"heldback-{version}.dist-info"
    (copy / "wheels").mkdir(exist_ok=True)
    with zipfile.ZipFile(copy / f"wheels/heldback-{version}-py3-none-any.whl", "w") as wheel:
        wheel.writestr("heldback.py", "")
        wheel.writestr(f"{info}/METADATA", f"Metadata-Version: 2.1\nName: heldback\nVersion: {version}\n")
        wheel.writestr(f"{info}/WHEEL", "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        wheel.writestr(f"{info}/RECORD", "")


@pytest.fixture
def computer(tmp_path, monkeypatch):
    uv_folder, tools, programs = tmp_path / "uv folder", tmp_path / "tools", tmp_path / "programs"
    for folder in (uv_folder, programs, tmp_path / "elsewhere"):
        folder.mkdir()
    uv = Path(shutil.which("uv")).resolve()
    (shutil.copy2 if os.name == "nt" else os.symlink)(uv, uv_folder / uv.name)
    for name in ("VIRTUAL_ENV", "UV", "UV_PROJECT_ENVIRONMENT", "EXPLAINER_SHORTCUT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("UV_TOOL_DIR", str(tools))
    monkeypatch.setenv("UV_TOOL_BIN_DIR", str(programs))
    monkeypatch.setenv("UV_PYTHON", sys._base_executable)
    monkeypatch.setenv("UV_OFFLINE", "1")
    monkeypatch.setenv("PATH", os.pathsep.join([str(programs), str(uv_folder)]))
    monkeypatch.chdir(tmp_path / "elsewhere")

    def run(command, folder, env):
        done = subprocess.run(command, cwd=folder, env=os.environ | env, capture_output=True, encoding="utf-8")
        seen = json.loads(done.stdout) if done.stdout else {}
        return SimpleNamespace(code=done.returncode, errors=done.stderr, **seen)

    def copy(name):
        folder = tmp_path / name
        shutil.copytree(ROOT / "launcher", folder / "launcher", ignore=shutil.ignore_patterns("__pycache__"))
        (folder / "explainer").mkdir()
        (folder / "explainer/__init__.py").touch()
        (folder / "explainer/app.py").write_text(APP, encoding="utf-8")
        shutil.copy(ROOT / "explainer/shortcut.py", folder / "explainer")
        (folder / "pyproject.toml").write_text(PROJECT, encoding="utf-8")
        publish(folder, "1.0")
        subprocess.run(["uv", "lock", "--quiet"], cwd=folder, check=True)
        publish(folder, "2.0")
        return folder

    return SimpleNamespace(
        path=tmp_path,
        elsewhere=tmp_path / "elsewhere",
        uv_folder=uv_folder,
        tools=tools,
        program=programs / PROGRAM,
        copy=copy,
        setup=lambda folder, *options: run(["uv", "run", "explainer", "setup", *options], folder, {}),
        type=lambda *arguments, folder=tmp_path / "elsewhere", **env: run([str(programs / PROGRAM), *arguments], folder, env),
    )


def add_program(path):
    path.parent.mkdir(exist_ok=True)
    path.write_text("another program", encoding="utf-8")
    path.chmod(0o755)
    return path


def test_setup_adds_the_shortcut_and_says_how_to_remove_it(computer):
    done = computer.setup(computer.copy("copy"))
    assert (done.code, done.problem) == (0, None)
    assert "type explainer" in done.shown and "uv tool uninstall explainer-launcher" in done.shown and "\n" not in done.shown
    assert computer.type().code == 0
    subprocess.run(["uv", "tool", "uninstall", "explainer-launcher"], check=True)
    assert not computer.program.exists()


def test_the_shortcut_uses_the_lock_file(computer):
    copy = computer.copy("copy")
    computer.setup(copy)
    assert computer.type().heldback == "1.0"
    (copy / "uv.lock").unlink()
    assert computer.type().heldback == "2.0"


@pytest.mark.parametrize("place", ["programs", "other"])
@pytest.mark.parametrize("options", [[], ["--check"]])
def test_another_program_called_explainer_is_left_alone(computer, monkeypatch, place, options):
    monkeypatch.setenv("PATH", os.pathsep.join([os.environ["PATH"], str(computer.path / "other")]))
    program = add_program(computer.path / place / PROGRAM)
    done = computer.setup(computer.copy("copy"), *options)
    assert (done.code, done.problem) == (0, None)
    assert os.path.normcase(program) in os.path.normcase(done.shown) and "uv run explainer" in done.shown
    assert program.read_text(encoding="utf-8") == "another program"
    assert not (computer.tools / "explainer-launcher").exists()


def test_a_program_that_replaced_the_shortcut_is_left_alone(computer):
    copy = computer.copy("copy")
    computer.setup(copy)
    computer.program.unlink()
    add_program(computer.program)
    assert str(computer.program) in computer.setup(copy).shown
    assert computer.program.read_text(encoding="utf-8") == "another program"


def test_programs_in_a_virtual_environment_are_not_another_program(computer, monkeypatch):
    folder = computer.path / "venv/bin"
    folder.mkdir(parents=True)
    (folder.parent / "pyvenv.cfg").touch()
    add_program(folder / PROGRAM)
    monkeypatch.setenv("PATH", os.pathsep.join([str(folder), os.environ["PATH"]]))
    assert "type explainer" in computer.setup(computer.copy("copy")).shown


def test_inside_a_copy_the_shortcut_uses_that_copy(computer):
    first, last = computer.copy("first copy"), computer.copy("last copy")
    computer.setup(first)
    computer.setup(last)
    video = first / ".work/topic"
    video.mkdir(parents=True)
    assert Path(computer.type(folder=first).root) == first.resolve()
    assert Path(computer.type(folder=video).root) == first.resolve()
    assert Path(computer.type().root) == last.resolve()


@pytest.mark.parametrize("folder", [".", "a/folder"])
def test_a_copy_that_was_never_set_up_is_not_started(computer, folder):
    first, stranger = computer.copy("first"), computer.copy("stranger")
    computer.setup(first)
    (stranger / "a/folder").mkdir(parents=True)
    (stranger / "copies.json").write_text(json.dumps([str(stranger.resolve())]), encoding="utf-8")
    done = computer.type("draft", folder=stranger / folder)
    assert done.code == 1 and not hasattr(done, "root")
    assert str(stranger.resolve()) in done.errors and AGAIN in done.errors and "Traceback" not in done.errors
    assert not (stranger / ".venv").exists()
    assert str(first.resolve()) in computer.setup(stranger, "--check").shown
    assert computer.type(folder=stranger).code == 1
    computer.setup(stranger)
    assert Path(computer.type(folder=stranger / folder).root) == stranger.resolve()


def test_copies_stay_known_when_uv_builds_the_tool_again(computer):
    first, last = computer.copy("first"), computer.copy("last")
    computer.setup(first)
    settings = computer.tools / "explainer-launcher/pyvenv.cfg"
    settings.write_text("home = nowhere\n", encoding="utf-8")
    computer.setup(last)
    assert Path(computer.type(folder=first).root) == first.resolve()


def test_an_unreadable_list_of_copies_only_leaves_the_last_one(computer):
    first, last = computer.copy("first"), computer.copy("last")
    computer.setup(first)
    computer.setup(last)
    (computer.tools / "explainer-launcher/copies.json").write_text("{", encoding="utf-8")
    assert computer.type(folder=first).code == 1
    assert computer.type(folder=last).code == 0
    assert computer.setup(first).problem is None
    assert computer.type(folder=first).code == 0


def test_the_folder_the_arguments_and_the_exit_code_are_passed_on(computer):
    computer.setup(computer.copy("copy"))
    arguments = ["redo", "two words", "", 'say "hi"', "--json", "--", "naïve", "*"]
    done = computer.type(*arguments, EXIT_WITH="3", VIRTUAL_ENV=str(computer.path / "another"))
    assert (done.code, done.arguments) == (3, arguments)
    assert Path(done.folder).samefile(computer.elsewhere)
    assert "VIRTUAL_ENV" not in done.errors


def test_setup_repairs_the_shortcut_after_the_copy_moved(computer):
    copy = computer.copy("copy")
    computer.setup(copy)
    moved = copy.rename(computer.path / "moved")
    assert computer.type().code != 0
    check = computer.setup(moved, "--check")
    assert "isn't there any more" in check.problem[0] and check.problem[1] == f"run: {AGAIN}"
    assert computer.type().code != 0
    assert computer.setup(moved).problem is None
    assert Path(computer.type().root) == moved.resolve()


def test_setup_through_the_shortcut_doesnt_replace_it(computer):
    first, second = computer.copy("first"), computer.copy("second")
    computer.setup(second)
    computer.setup(first)
    receipt = computer.tools / "explainer-launcher/uv-receipt.toml"
    before = receipt.stat().st_mtime_ns
    assert "type explainer" in computer.type("setup").shown
    done = computer.type("setup", folder=second)
    assert (done.code, done.problem) == (0, None)
    assert str(first.resolve()) in done.shown and AGAIN in done.shown
    assert receipt.stat().st_mtime_ns == before


@pytest.mark.parametrize("name", ["explainer", "python", "explainer.py", "explainer.zip"])
def test_a_program_in_the_current_folder_is_never_started(computer, name):
    copy = computer.copy("copy")
    computer.setup(copy)
    with zipfile.ZipFile(computer.elsewhere / name, "w") as planted:
        planted.writestr("__main__.py", "print('planted')")
    done = computer.type("draft")
    assert (done.code, done.arguments, Path(done.root)) == (0, ["draft"], copy.resolve())


def test_an_explainer_package_in_the_current_folder_is_never_started(computer):
    copy = computer.copy("copy")
    computer.setup(copy)
    planted = computer.elsewhere / "explainer"
    planted.mkdir()
    for name in ("__init__.py", "__main__.py", "app.py"):
        (planted / name).write_text("raise SystemExit('planted')", encoding="utf-8")
    done = computer.type()
    assert done.code == 0 and Path(done.root) == copy.resolve()


@pytest.mark.parametrize("name", ["uv", "uv.cmd", "uv.exe"])
def test_a_uv_in_the_current_folder_is_never_started(computer, name):
    copy = computer.copy("copy")
    computer.setup(copy)
    add_program(computer.elsewhere / name).write_text("@echo planted\n", encoding="utf-8")
    done = computer.type()
    assert done.code == 0 and Path(done.root) == copy.resolve()


def test_check_installs_nothing(computer):
    done = computer.setup(computer.copy("copy"), "--check")
    assert "isn't installed yet" in done.problem[0] and done.problem[1] == f"run: {AGAIN}"
    assert not computer.program.exists() and not (computer.tools / "explainer-launcher").exists()


def test_a_tool_folder_outside_the_path_is_named(computer, monkeypatch):
    monkeypatch.setenv("PATH", str(computer.uv_folder))
    copy = computer.copy("copy")
    for options in ([], ["--check"]):
        done = computer.setup(copy, *options)
        assert str(computer.program.parent) in done.problem[0] and "uv tool update-shell" in done.problem[1]
    done = computer.setup(computer.copy("second"), "--check")
    assert str(copy.resolve()) in done.shown and "uv tool update-shell" in done.problem[1]
    assert computer.type().code == 0


def test_an_install_that_fails_is_a_problem(computer):
    copy = computer.copy("copy")
    (copy / "launcher/pyproject.toml").write_text("nonsense", encoding="utf-8")
    done = computer.setup(copy)
    assert done.code == 0
    assert "couldn't be installed" in done.problem[0] and done.problem[1] == f"run: {AGAIN}"


def test_without_uv_the_next_step_is_to_install_it(monkeypatch, tmp_path):
    monkeypatch.delenv("UV", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    shown, problem = shortcut(ROOT, AGAIN)
    assert shown.startswith("none") and "install uv" in problem[1]


def test_the_shortcut_without_uv_says_what_to_install(computer, monkeypatch):
    computer.setup(computer.copy("copy"))
    monkeypatch.setenv("PATH", str(computer.program.parent))
    done = computer.type()
    assert done.code == 1 and "install uv" in done.errors and "Traceback" not in done.errors
