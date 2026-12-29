import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
HOME = HERE.parents[2]
MARK = HERE.relative_to(HOME)
START = "import sys; from explainer.app import main; sys.exit(main())"
COPIES = Path(sys.prefix) / "copies.json"


def set_up():
    try:
        return {HOME, *map(Path, json.loads(COPIES.read_text(encoding="utf-8")))}
    except (OSError, ValueError, TypeError):
        return {HOME}


def copy_to_use():
    here = Path.cwd().resolve()
    copy = next((folder for folder in (here, *here.parents) if (folder / MARK).is_file()), HOME)
    if copy not in set_up():
        sys.exit(f"explainer hasn't been set up in this copy yet: {copy}\nNext: if you trust it, run there: uv run explainer setup")
    return copy


def main():
    os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"
    uv = shutil.which("uv")
    if uv is None:
        sys.exit("uv wasn't found, and explainer needs it.\nNext: install uv from https://docs.astral.sh/uv/getting-started/installation/")
    command = [uv, "run", "--project", str(copy_to_use()), "python", "-P", "-c", START, *sys.argv[1:]]
    env = {name: value for name, value in os.environ.items() if name != "VIRTUAL_ENV"} | {"EXPLAINER_SHORTCUT": "1"}
    if os.name != "nt":
        os.execve(uv, command, env)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    sys.exit(subprocess.run(command, env=env).returncode)
