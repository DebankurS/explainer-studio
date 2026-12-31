import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "review"))

from findings import load_json  # noqa: E402

SECONDS = 120


class Unavailable(Exception):
    pass


def call(method, path, *options, data=None):
    try:
        done = subprocess.run(["gh", "api", "--method", method, path, *options], input=data, capture_output=True, timeout=SECONDS)
    except (OSError, subprocess.SubprocessError):
        raise Unavailable from None
    if done.returncode:
        raise Unavailable
    return done.stdout


def read(path, *options, **query):
    fields = [word for name, value in query.items() for word in ("-f", f"{name}={value}")]
    return call("GET", path, *options, *fields)


def write(method, path, content):
    try:
        return load_json(call(method, path, "--input", "-", data=json.dumps(content).encode()))
    except ValueError:
        raise Unavailable from None


def read_list(path, key=None, options=(), **query):
    try:
        pages = load_json(read(path, "--paginate", "--slurp", *options, per_page=100, **query))
        if type(pages) is not list or not pages:
            raise Unavailable
        lists = [page[key] for page in pages] if key else pages
        items = {item["id"]: item for page in lists for item in page}
        if key and not len(items) >= pages[0]["total_count"] >= 0:
            raise Unavailable
        if any(type(page) is not list for page in lists) or any(type(number) is not int for number in items):
            raise Unavailable
    except (KeyError, TypeError, ValueError):
        raise Unavailable from None
    return list(items.values())
