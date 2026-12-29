import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
HOME = HERE.parents[2]
MARK = HERE.relative_to(HOME)


def copy_to_use():
    here = Path.cwd()
    return next((folder for folder in (here, *here.parents) if (folder / MARK).is_file()), HOME)


def main():
    os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"
    uv = shutil.which("uv")
    if uv is None:
        sys.exit("uv wasn't found, and explainer needs it.\nNext: install uv from https://docs.astral.sh/uv/getting-started/installation/")
    command = [uv, "run", "--project", str(copy_to_use()), "explainer", *sys.argv[1:]]
    env = {name: value for name, value in os.environ.items() if name != "VIRTUAL_ENV"} | {"EXPLAINER_SHORTCUT": "1"}
    if os.name != "nt":
        os.execve(uv, command, env)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    sys.exit(subprocess.run(command, env=env).returncode)
