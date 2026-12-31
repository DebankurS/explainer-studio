import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "review"))

from entries import fits, is_package, is_reminder  # noqa: E402
from inputs import COMMIT  # noqa: E402

VERSION = 1
BOTS = ("triage", "checks", "docs", "fix", "merge")
MODES = ("dry-run", "on")
CAUSES = ("command", "manual", "automatic")
HELD_BACK = "held-back"
NAME = re.compile(r"[a-z][a-z0-9_-]{0,49}")
STATE = re.compile(r"[\w.:/-]{1,300}", re.ASCII)
TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", re.ASCII)
REASONS = {
    "command": "The maintainer asked for it in a comment.",
    "manual": "The maintainer started this task by hand.",
    "new_issue": "Someone else opened this issue, and the bots haven't looked at it yet.",
    "failed_once": "A run failed for the first time, so its failed jobs run once more.",
    "failed_again": "A check failed. Running it again didn't help, wasn't possible, or wasn't worth it because the check was broken before.",
    "passes_again": "A check passes again, and its issue doesn't say so yet.",
    "docs_changed": "The issue about the documents is out of date: a line was corrected or ticked, the issue was closed too early, or a check was stopped.",
    "docs_due": "Something was merged that no check has compared with the documents yet.",
    "docs_waiting": "A line has been on the list of the documents for a week, so the maintainer gets a reminder.",
    "held_back": "A command needs Claude, which can't start now, so the maintainer gets an answer.",
}


def is_number(value):
    return type(value) is int and value > 0


def is_amount(value):
    return type(value) is int and value >= 0


def is_command(value):
    return type(value) is dict and set(value) == {"id", "time"} and is_number(value["id"]) and fits(TIME, value["time"])


def is_list(value, check):
    return value is None or (type(value) is list and all(map(check, value)))


FIELDS = {
    "version": lambda value: type(value) is int and value == VERSION,
    "mode": lambda value: value in MODES,
    "bot": lambda value: value is None or value in BOTS,
    "task": lambda value: fits(NAME, value),
    "cause": lambda value: value in CAUSES,
    "claude": lambda value: type(value) is bool,
    "item": lambda value: value is None or is_number(value),
    "state": lambda value: fits(STATE, value),
    "commit": lambda value: fits(COMMIT, value),
    "command": lambda value: value is None or is_command(value),
    "reason": lambda value: fits(NAME, value),
}
OPTIONAL = {
    "offered": lambda value: type(value) is list and all(map(is_number, value)),
    "comments_left_out": lambda value: type(value) is int and value >= 0,
    "collapsed": lambda value: type(value) is bool,
    "retry_at": lambda value: value is None or fits(TIME, value),
    "check": lambda value: fits(NAME, value),
    "packages": lambda value: is_list(value, is_package),
    "reminders": lambda value: is_list(value, is_reminder),
    "from": lambda value: fits(COMMIT, value),
    "until": lambda value: fits(COMMIT, value),
    "document": lambda value: fits(STATE, value),
    "amount": is_amount,
    "half": is_amount,
    "left_over": lambda value: type(value) is bool,
    "given": is_amount,
    "all": is_amount,
    "names_only": is_amount,
}


def check_step(value):
    if type(value) is not dict or not all(name in value and check(value[name]) for name, check in FIELDS.items()):
        raise ValueError("not a step")
    if not all(check(value[name]) for name, check in OPTIONAL.items() if name in value):
        raise ValueError("the step has a wrong value")
    return value


def check_new_step(step):
    if check_step(step)["reason"] not in REASONS or set(step) - set(FIELDS) - set(OPTIONAL):
        raise ValueError("the step has an unknown reason or field")
    return step


def write_step(path, step):
    check_new_step(step)
    path.write_text(json.dumps(step, indent=2) + "\n", encoding="utf-8")
