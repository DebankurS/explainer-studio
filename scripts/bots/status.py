import json
import os
import re
from dataclasses import dataclass

from github_api import Unavailable, load_json, read, read_list, write
from inputs import COMMIT
from steps import NAME, TIME, fits, is_amount, is_command, is_number

VERSION = 1
STATUS, CHECK, DOCS = "status", "check", "docs"
DOCUMENT = re.compile(r"(?!(?:[\w./-]*/)?\.*/)[\w./-]{1,200}\.md", re.ASCII)
PLACE = re.compile(rf"({DOCUMENT.pattern}):([1-9][0-9]{{0,6}})", re.ASCII)
CHECKSUM = re.compile(r"[0-9a-f]{32}")
LINE_FIELDS = {
    "place": lambda value: fits(PLACE, value),
    "added": lambda value: fits(TIME, value),
    "ticked": lambda value: type(value) is bool,
    "old": lambda value: fits(CHECKSUM, value),
    "new": lambda value: fits(CHECKSUM, value),
}


def are_lines(value):
    if type(value) is not list or not all(type(line) is dict and has_fields(line, LINE_FIELDS) for line in value):
        return False
    return len({line["place"] for line in value}) == len(value)


KINDS = {
    STATUS: {},
    CHECK: {"check": lambda value: fits(NAME, value), "run": is_number},
    DOCS: {
        "result": lambda value: value in ("started", "done", "failed", "full", "room"),
        "checked": lambda value: fits(COMMIT, value),
        "started": lambda value: value is None or fits(TIME, value),
        "amount": is_amount,
        "next_document": lambda value: value is None or fits(DOCUMENT, value),
        "lines": are_lines,
    },
}
OPTIONAL = {
    DOCS: {
        "half": is_amount,
        "left_over": lambda value: type(value) is bool,
        "reminded": lambda value: fits(TIME, value),
    },
}
RESULTS = ("started", "done", "failed", "held_back", "stopped", "passed", "full", "room")
GITHUB_ACTIONS = 41898282
NO_BOTS = "no-bots"
START = "<!-- upkeep "
ISSUE = re.compile(r"/issues/([1-9][0-9]{0,14})", re.ASCII)
MARKER = re.compile(re.escape(START) + r"(\{[^<>]*\}) -->")
FIELDS = {
    "version": lambda value: type(value) is int and value == VERSION,
    "kind": lambda value: type(value) is str and value in KINDS,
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


@dataclass(frozen=True)
class CheckIssue:
    number: int
    title: str
    is_open: bool
    left_alone: bool
    marker: dict | None

    def is_about(self, check, title):
        return self.title == title if self.marker is None else self.marker["check"] == check

    def has_seen(self, run):
        return self.marker is not None and self.marker["run"] >= run and self.marker["result"] != "passed"


def has_fields(marker, fields):
    return all(name in marker and check(marker[name]) for name, check in fields.items())


def check_marker(marker):
    if type(marker) is not dict or not has_fields(marker, FIELDS) or not has_fields(marker, KINDS[marker["kind"]]):
        raise ValueError("not a marker")
    if not all(check(marker[name]) for name, check in OPTIONAL.get(marker["kind"], {}).items() if name in marker):
        raise ValueError("the marker has a wrong value")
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
    return Status(comment["id"], marker) if marker and marker["kind"] == STATUS else None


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


def find_statuses(since):
    found = []
    try:
        for comment in read_list(f"repos/{os.environ['GITHUB_REPOSITORY']}/issues/comments", since=since):
            user = comment["user"]
            if user is not None and user["id"] == GITHUB_ACTIONS and (status := as_status(comment)):
                found.append((int(ISSUE.search(comment["issue_url"])[1]), status))
    except (KeyError, TypeError):
        raise Unavailable from None
    return found


def find_started(since):
    return sorted({number for number, status in find_statuses(since) if status.marker and status.marker["result"] == "started"})


def write_status(number, status, text, command, result):
    marker = (status.marker or {}) | {"version": VERSION, "kind": STATUS, "command": command, "result": result}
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


def as_check_issue(issue):
    try:
        if issue["user"] is None or issue["user"]["id"] != GITHUB_ACTIONS or "pull_request" in issue:
            return None
        try:
            marker = read_marker(issue["body"])
            if marker is not None and marker["kind"] != CHECK:
                return None
        except Damaged:
            marker = None
        return CheckIssue(issue["number"], issue["title"], issue["state"] == "open", has_no_bots(issue["labels"]), marker)
    except (KeyError, TypeError):
        raise Unavailable from None


def list_check_issues(**query):
    listed = read_list(f"repos/{os.environ['GITHUB_REPOSITORY']}/issues", **query)
    return [found for issue in listed if (found := as_check_issue(issue))]


def read_check_issue(number):
    try:
        return as_check_issue(load_json(read(issue_path(number))))
    except ValueError:
        raise Unavailable from None


def find_open(issues, check, title):
    found = [issue for issue in issues if issue.is_open and issue.is_about(check, title)]
    return max(found, key=lambda issue: (issue.left_alone, issue.marker is None, issue.number), default=None)


def write_check_issue(issue, step, result, text, title=None):
    number = issue and issue.number
    known = {"version": VERSION, "kind": CHECK, "command": None, "result": result, "check": step["check"], "run": step["item"]}
    marker = ((issue and issue.marker) or {}) | known
    content = {"body": f"{write_marker(marker)}\n{text}\n"}
    if number:
        written = write("PATCH", issue_path(number), content)
    else:
        written = write("POST", f"repos/{os.environ['GITHUB_REPOSITORY']}/issues", content | {"title": title, "labels": ["bug"]})
    if type(written) is not dict or not is_number(written.get("number")) or number not in (None, written["number"]):
        raise Unavailable
    return written["number"]
