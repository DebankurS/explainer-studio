import json
import os
import re
from dataclasses import dataclass

from github_api import Unavailable, load_json, read, read_list, write
from steps import is_command

VERSION = 1
KINDS = ("status",)
RESULTS = ("started", "done", "failed", "held_back", "stopped")
GITHUB_ACTIONS = 41898282
NO_BOTS = "no-bots"
START = "<!-- upkeep "
ISSUE = re.compile(r"/issues/([1-9][0-9]{0,14})", re.ASCII)
MARKER = re.compile(re.escape(START) + r"(\{[^<>]*\}) -->")
FIELDS = {
    "version": lambda value: type(value) is int and value == VERSION,
    "kind": lambda value: value in KINDS,
    "command": lambda value: value is None or is_command(value),
    "result": lambda value: value in RESULTS,
}


class Damaged(Exception):
    pass


@dataclass(frozen=True)
class Status:
    comment: int | None = None
    marker: dict | None = None

    @property
    def command(self):
        return self.marker["command"] if self.marker else None

    @property
    def last_command(self):
        return self.command["id"] if self.command else 0


def check_marker(marker):
    if type(marker) is not dict or not all(name in marker and check(marker[name]) for name, check in FIELDS.items()):
        raise ValueError("not a marker")
    return marker


def first_line(body):
    return body.split("\n", 1)[0].rstrip("\r") if type(body) is str else ""


def read_marker(body):
    line = first_line(body)
    if not line.startswith(START):
        return None
    found = MARKER.fullmatch(line)
    try:
        return check_marker(load_json(found[1] if found else ""))
    except ValueError:
        raise Damaged from None


def write_marker(marker):
    text = json.dumps(check_marker(marker), allow_nan=False).replace("<", "\\u003c").replace(">", "\\u003e")
    return f"{START}{text} -->"


def issue_path(number):
    return f"repos/{os.environ['GITHUB_REPOSITORY']}/issues/{number}"


def as_status(comment):
    try:
        marker = read_marker(comment["body"])
    except Damaged:
        return Status(comment["id"])
    return Status(comment["id"], marker) if marker and marker["kind"] == "status" else None


def read_status(number):
    found = []
    try:
        for comment in read_list(f"{issue_path(number)}/comments"):
            user = comment["user"]
            if user is not None and user["id"] == GITHUB_ACTIONS and (status := as_status(comment)):
                found.append(status)
    except (KeyError, TypeError):
        raise Unavailable from None
    return max(found, key=lambda status: (status.last_command, -status.comment), default=Status())


def find_started(since):
    numbers = set()
    try:
        for comment in read_list(f"repos/{os.environ['GITHUB_REPOSITORY']}/issues/comments", since=since):
            user = comment["user"]
            if user is not None and user["id"] == GITHUB_ACTIONS and (status := as_status(comment)):
                if status.marker and status.marker["result"] == "started":
                    numbers.add(int(ISSUE.search(comment["issue_url"])[1]))
    except (KeyError, TypeError):
        raise Unavailable from None
    return sorted(numbers)


def write_status(number, status, text, command, result):
    marker = (status.marker or {}) | {"version": VERSION, "kind": "status", "command": command, "result": result}
    body = {"body": f"{write_marker(marker)}\n{text}\n"}
    if status.comment:
        write("PATCH", f"repos/{os.environ['GITHUB_REPOSITORY']}/issues/comments/{status.comment}", body)
    else:
        write("POST", f"{issue_path(number)}/comments", body)


def has_no_bots(labels):
    try:
        return any(label["name"].casefold() == NO_BOTS for label in labels)
    except (AttributeError, KeyError, TypeError):
        raise Unavailable from None


def is_left_alone(number):
    try:
        return has_no_bots(load_json(read(issue_path(number)))["labels"])
    except (KeyError, TypeError, ValueError):
        raise Unavailable from None


def leave_alone(number):
    if not has_no_bots(write("POST", f"{issue_path(number)}/labels", {"labels": [NO_BOTS]})):
        raise Unavailable
