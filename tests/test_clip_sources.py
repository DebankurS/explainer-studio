import ast
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "voice_kit"
sys.path.insert(0, str(KIT))

import process  # noqa: E402

RECORDED_SEPARATELY = {
    "downloads": "deep-filter has a pinned checksum, and cleaned audio is reused whatever the code",
    "explainer.voice.names_in": "the names in a script and their spoken forms are in the session's key",
}


def file_of(module):
    path = Path(*module.split("."))
    places = [KIT / f"{path}.py", ROOT / f"{path}.py", ROOT / path / "__init__.py"]
    return next((place for place in places if place.is_file()), None)


def imported(path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert not node.level, f"{path.name} has a relative import"
            yield from (f"{node.module}.{alias.name}" for alias in node.names)


def files_used(path, left_out=(), found=None):
    found = {path} if found is None else found
    for name in imported(path):
        module = name if file_of(name) else name.rpartition(".")[0]
        used = file_of(module) if module else None
        if used and used not in found and name not in left_out and module not in left_out:
            found.add(used)
            files_used(used, left_out, found)
    return found


def names(paths):
    return sorted(path.relative_to(ROOT).as_posix() for path in paths if path.name != "__init__.py")


def test_sources_name_every_file_that_decides_the_clips():
    assert names(process.SOURCES) == names(files_used(KIT / "process.py", RECORDED_SEPARATELY))


def copied_to_the_worker():
    setup = re.search(r"^copy_to_worker\(\) \{.*?^\}", (ROOT / "scripts/compute.sh").read_text(encoding="utf-8"), re.S | re.M)[0]
    listed = re.search(r'"\$VK"/\{([^}]+)\}', setup)[1].split(",")
    return [KIT / name for name in listed]


def test_every_file_the_worker_needs_is_copied_to_it():
    copied = copied_to_the_worker()
    needed = {used for path in copied if path.suffix == ".py" for used in files_used(path) if used.parent == KIT}
    assert needed <= set(copied)


def test_the_clip_code_can_be_imported_from_the_worker_s_folder(tmp_path):
    for path in copied_to_the_worker():
        (tmp_path / path.name).write_bytes(path.read_bytes())
    (tmp_path / "explainer").symlink_to(ROOT / "explainer", target_is_directory=True)
    code = "import process, trim_leak, verify, sys; print(process.__file__)"
    env = {"PYTHONPATH": str(tmp_path), "PYTHONDONTWRITEBYTECODE": "1", "PATH": "/usr/bin:/bin"}
    done = subprocess.run([sys.executable, "-P", "-c", code], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert Path(done.stdout.strip()).parent.resolve() == tmp_path.resolve()
