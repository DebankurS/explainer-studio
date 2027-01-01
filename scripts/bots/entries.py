import re
from datetime import date

from packages import NAME, VERSION

MOST_PACKAGES = 1000
MOST_REMINDERS = 50
DATE = re.compile(r"\d{4}-\d\d-\d\d", re.ASCII)
TAG = re.compile(r"[\w.+-]{1,100}", re.ASCII)
WORKFLOWS = ("release.yml", "upkeep.yml")


def fits(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def is_date(value):
    try:
        return fits(DATE, value) and bool(date.fromisoformat(value))
    except ValueError:
        return False


REMINDER_FIELDS = {
    "token_expires": ("date", is_date),
    "schedule_late": ("workflow", lambda value: value in WORKFLOWS),
    "unknown_version": ("tag", lambda value: fits(TAG, value)),
    "docs_waiting": ("date", is_date),
    "unreadable": ("about", lambda value: value in ("token_expires", "schedule_late", "unknown_version", "docs_waiting")),
}


def is_package(value):
    if type(value) is not dict or set(value) != {"name", "old", "new"} or not fits(NAME, value["name"]):
        return False
    versions = [version for version in (value["old"], value["new"]) if version is not None]
    return bool(versions) and all(fits(VERSION, version) for version in versions)


def is_reminder(value):
    if type(value) is not dict or type(value.get("name")) is not str or value["name"] not in REMINDER_FIELDS:
        return False
    field, check = REMINDER_FIELDS[value["name"]]
    return set(value) == {"name", field} and check(value[field])


def keep(value, check, most):
    return [entry for entry in value if check(entry)][:most] if type(value) is list else None


def keep_packages(value):
    return keep(value, is_package, MOST_PACKAGES)


def keep_reminders(value):
    return keep(value, is_reminder, MOST_REMINDERS)
