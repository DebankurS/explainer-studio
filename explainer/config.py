import locale
import os
import re
import shlex
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_FILE = ROOT / "config.env"
WORK = ROOT / ".work"
OUTPUT = ROOT / "output"
PREFIXES = ("EXPLAINER_", "GPU_")
REMOTE = "EXPLAINER_REMOTE"
KEY = re.compile(r"[A-Za-z_]\w*", re.ASCII)
QUOTED = re.compile(r"""(?:"([^"]*)"|'([^']*)')\s*(?:#.*)?""")


def clean(value):
    value = value.strip()
    quoted = QUOTED.fullmatch(value)
    if quoted:
        return quoted.group(1) if quoted.group(1) is not None else quoted.group(2)
    return re.split(r"(?:^|\s)#", value, maxsplit=1)[0].rstrip()


def read_text(path):
    data = Path(path).read_bytes()
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode(locale.getencoding())


def read_config(path=None):
    path = Path(path or CONFIG_FILE)
    if not path.exists():
        return {}
    pairs = [line.split("=", 1) for line in read_text(path).splitlines() if "=" in line]
    return {key.strip(): clean(value) for key, value in pairs if KEY.fullmatch(key.strip())}


def load_config(path=None):
    values = read_config(path)
    return {**values, **{k: v for k, v in os.environ.items() if v and (k in values or k.startswith(PREFIXES))}}


def always_remote(path=None):
    value = load_config(path).get(REMOTE, "")
    if value not in ("", "yes", "no"):
        raise ValueError(f"{REMOTE}={value} isn't a choice; it must be yes or no")
    return value == "yes"


def unset_settings(path=None):
    return {key: value for key, value in read_config(path).items() if not os.environ.get(key)}


def shell_exports(path=None):
    return "".join(f"export {key}={shlex.quote(value)}\n" for key, value in unset_settings(path).items())


if __name__ == "__main__":
    sys.stdout.buffer.write(shell_exports(sys.argv[1]).encode("utf-8"))
