import argparse
import json
import os
import re
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import docs_check
from ask import read_settings
from entries import TAG, WORKFLOWS
from github_api import Unavailable, read_list
from limits import counts, read_time
from status import GITHUB_ACTIONS

ROOT = Path(__file__).resolve().parents[2]
TOKEN_DAYS = 30
SCHEDULE_DAYS = 3
DOCS_DAYS = 3
DOCS_SWITCHES = ("UPKEEP", "UPKEEP_DOCS")
MANIFEST = "gemini-extension.json"
MAIN = "refs/remotes/origin/main"
VERSION = re.compile(r"v(\d{1,9})\.(\d{1,9})\.(\d{1,9})", re.ASCII)
LIKE_A_VERSION = re.compile(r"[vV]?\d")
SENTENCES = {
    "token_expires": "The Claude token expires on {date}. `docs/PR_REVIEW.md` says how to renew it.",
    "schedule_late": f"`{{workflow}}` hasn't had a scheduled run for {SCHEDULE_DAYS} days. GitHub may have switched its schedule off.",
    "unknown_version": "`release.yml` didn't make the version `{tag}`. Find out who did.",
    "docs_waiting": "Changes merged on {date} still wait for the check of the documents. "
    f"The summary of a scheduled `upkeep.yml` run after {docs_check.START_HOUR}:00 UTC says why.",
    "unreadable": "The reminder `{about}` couldn't be checked.",
}


def git(*words, allowed=(0,)):
    done = subprocess.run(["git", *words], cwd=ROOT, capture_output=True, text=True)
    if done.returncode not in allowed:
        raise Unavailable
    return done


def check_token(now):
    expires = date.fromisoformat(read_settings()["claude_token_expires"])
    if expires - now.date() < timedelta(days=TOKEN_DAYS):
        yield {"date": expires.isoformat()}


def check_schedules(now):
    since = now - timedelta(days=SCHEDULE_DAYS)
    created = f">={since.strftime('%Y-%m-%dT%H:%M:%SZ')}"
    unread = False
    for workflow in WORKFLOWS:
        path = f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/workflows/{workflow}/runs"
        try:
            runs = read_list(path, "workflow_runs", event="schedule", created=created)
            late = not any(counts(run, "schedule") and read_time(run["created_at"]) >= since for run in runs)
        except (KeyError, TypeError, ValueError, Unavailable):
            unread = True
            continue
        if late:
            yield {"workflow": workflow}
    if unread:
        raise Unavailable


def number_of(tag):
    found = VERSION.fullmatch(tag)
    return tuple(map(int, found.groups())) if found else None


def is_after(tag, start):
    number = number_of(tag)
    return number > start if number else LIKE_A_VERSION.match(tag) is not None


def made_by_release(tag, tags, release):
    if tag not in tags or release is None or release["author"] is None or release["author"]["id"] != GITHUB_ACTIONS:
        return False
    commit, *parents = git("rev-list", "--parents", "--max-count=1", f"refs/tags/{tag}^{{commit}}").stdout.split()
    if len(parents) != 1 or git("merge-base", "--is-ancestor", parents[0], MAIN, allowed=(0, 1)).returncode:
        return False
    return git("diff", "--name-only", "--no-renames", parents[0], commit).stdout.splitlines() == [MANIFEST]


def check_versions(now):
    oldest = read_settings()["releases_from"]
    start = number_of(oldest)
    releases = {release["tag_name"]: release for release in read_list(f"repos/{os.environ['GITHUB_REPOSITORY']}/releases")}
    tags = set(git("for-each-ref", "--format=%(refname:strip=2)", "refs/tags").stdout.splitlines())
    if start is None or oldest not in releases or oldest not in tags:
        raise Unavailable
    since = read_time(releases[oldest]["published_at"])
    later = {tag for tag, release in releases.items() if read_time(release["published_at"]) > since}
    unusual = False
    for tag in sorted(later | {tag for tag in releases.keys() | tags if is_after(tag, start)}):
        if not made_by_release(tag, tags, releases.get(tag)):
            if TAG.fullmatch(tag):
                yield {"tag": tag}
            else:
                unusual = True
    if unusual:
        raise Unavailable


def check_docs(now):
    if any(os.environ.get(name) != "on" for name in DOCS_SWITCHES):
        return
    try:
        merged = docs_check.find_waiting(now, DOCS_DAYS, MAIN)
    except SystemExit:
        raise Unavailable from None
    if merged:
        yield {"date": merged.date().isoformat()}


REMINDERS = {
    "token_expires": check_token,
    "schedule_late": check_schedules,
    "unknown_version": check_versions,
    "docs_waiting": check_docs,
}


def find_reminders(now):
    found = []
    for name, check in REMINDERS.items():
        try:
            for fields in check(now):
                found.append({"name": name} | fields)
        except Exception as error:
            print(f"::warning::{name} stopped with {type(error).__name__}", file=sys.stderr)
            found.append({"name": "unreadable", "about": name})
    return found


def main():
    parser = argparse.ArgumentParser(description="Check what the maintainer has to look after, and fail if something is due.")
    parser.add_argument("--out", required=True, type=Path, help="the JSON file to write")
    args = parser.parse_args()
    found = find_reminders(datetime.now(UTC).replace(microsecond=0))
    args.out.write_text(json.dumps(found, indent=2) + "\n", encoding="utf-8")
    lines = [f"- {SENTENCES[reminder['name']].format(**reminder)}" for reminder in found]
    print("\n".join(["## Reminders", "", *(lines or ["Nothing is due."]), ""]))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
