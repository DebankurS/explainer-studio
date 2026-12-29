import filecmp
import json
import os
import shutil
import subprocess
import tomllib
from pathlib import Path

TOOL = "explainer-launcher"
READY = f"type explainer (to remove it: uv tool uninstall {TOOL})"
GET_UV = "install uv from https://docs.astral.sh/uv/getting-started/installation/"


def on_the_path():
    folders = [folder for folder in os.environ.get("PATH", os.defpath).split(os.pathsep) if folder]
    lasting = [folder for folder in folders if not (Path(folder).parent / "pyvenv.cfg").exists()]
    found = shutil.which("explainer", path=os.pathsep.join(lasting)) if lasting else None
    return Path(found) if found else None


def same_program(one, other):
    try:
        return filecmp.cmp(one, other, shallow=False)
    except OSError:
        return False


def installed_from(tool):
    try:
        receipt = tomllib.loads((tool / "uv-receipt.toml").read_text(encoding="utf-8"))
        return Path(receipt["tool"]["requirements"][0]["editable"]).resolve()
    except (OSError, ValueError, LookupError, TypeError):
        return None


def known_copies(tool):
    try:
        return [copy for copy in json.loads((tool / "copies.json").read_text(encoding="utf-8")) if Path(copy).exists()]
    except (OSError, ValueError, TypeError):
        return []


def shortcut(root, again, check=False):
    uv = os.environ.get("UV") or shutil.which("uv")
    if not uv:
        return "none", ("uv wasn't found, and the shortcut needs it", GET_UV)
    run = lambda *command: subprocess.run(
        [uv, "tool", *command], stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace"
    )
    tool = Path(run("dir").stdout.strip()) / TOOL
    folder = Path(run("dir", "--bin").stdout.strip())
    program = tool / ("Scripts/explainer.exe" if os.name == "nt" else "bin/explainer")
    typed = folder / program.name
    for other in (typed, on_the_path()):
        if other and other.exists() and not same_program(other, program):
            return f"none, because another program called explainer is already at {other}; use uv run explainer instead", None
    launcher = Path(root).resolve() / "launcher"
    source = installed_from(tool) if typed.exists() else None
    keep = check or bool(os.environ.get("EXPLAINER_SHORTCUT"))
    shown = READY
    if not keep:
        copies = known_copies(tool)
        done = run("install", "--editable", str(launcher))
        if done.returncode:
            why = (done.stderr.strip().splitlines() or ["uv gave no reason"])[-1].strip()
            return "none", (f"The shortcut couldn't be installed: {why}", f"run: {again}")
        (tool / "copies.json").write_text(json.dumps(sorted({*copies, str(launcher.parent)})), encoding="utf-8")
    elif source is None:
        return "none yet", ("The shortcut isn't installed yet", f"run: {again}")
    elif not source.exists():
        return "not working", (f"The copy that the shortcut uses, {source.parent}, isn't there any more", f"run: {again}")
    elif source != launcher:
        shown = f"type explainer; it uses {source.parent}, except inside another copy where setup ran. To make it use this one, run here: {again}"
    if on_the_path() is None:
        return shown, (
            f"{folder} isn't on the PATH, so typing just explainer doesn't work yet",
            "run: uv tool update-shell, then open a new terminal",
        )
    return shown, None
