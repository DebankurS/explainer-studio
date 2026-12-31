import argparse
import json
import os
import re
import subprocess
import sys
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from github_api import Unavailable, read_list
from inputs import COMMIT
from limits import WINDOW, read_history, read_time
from steps import BOTS, REASONS, VERSION, is_number, write_step

STRICTNESS = ("off", "dry-run", "on")
NUMBER = re.compile(r"[1-9][0-9]{0,14}", re.ASCII)
ISSUE = re.compile(r"/issues/([1-9][0-9]{0,14})", re.ASCII)
DATA_FILE = re.compile(r"[a-z][a-z0-9_-]*\.json")
COMMANDS = {"triage": "triage", "fix": "fix", "stop": None}
AVAILABLE = ()
UNKNOWN = "unknown"
PASSED = {
    "not_available": "it isn't available yet",
    "unknown_command": "there is no such command",
    "off": "its bot is off",
    "dry_run": "a dry run works only when it is started by hand",
    "nothing_to_do": "there is nothing to do for it",
    "unreadable": "GitHub didn't give a usable answer about it",
    "count_failed": "it needs Claude, and the count of Claude runs failed",
    "history_unknown": "the runs of the last 24 hours couldn't all be read, so it may have been tried already",
    "daily_limit": "it needs Claude, and the daily limit is reached",
    "bot_limit": "it needs Claude, and the daily limit for this kind of step is reached",
    "all_paused": "Claude couldn't sign in or the plan was used up in the last 24 hours, so all bots are paused",
    "bot_paused": "too many of this bot's Claude runs failed in the last 24 hours, so it is paused",
    "tried": "it was already tried in the last 24 hours, and nothing has changed since",
}


class Refused(Exception):
    pass


@dataclass(frozen=True)
class Context:
    now: datetime
    event: str
    modes: dict


@dataclass(frozen=True)
class Candidate:
    task: str
    cause: str
    reason: str
    state: str
    bot: str | None = None
    claude: bool = False
    item: int | None = None
    command: dict | None = None
    blocked: str | None = None
    data: Callable[[], dict] = field(default=dict, compare=False)

    def step(self, mode, commit):
        names = ("bot", "task", "cause", "claude", "item", "state", "command", "reason")
        return {"version": VERSION, "mode": mode, "commit": commit} | {name: getattr(self, name) for name in names}


def read_modes(env):
    def strictness(name):
        value = env.get(name)
        return STRICTNESS.index(value) if value in STRICTNESS else 0

    every = strictness("UPKEEP")
    return {None: STRICTNESS[every]} | {bot: STRICTNESS[min(every, strictness(f"UPKEEP_{bot.upper()}"))] for bot in BOTS}


def command_name(body):
    words = body.split(None, 2) if type(body) is str else []
    if not words or body[:1].isspace() or words[0].casefold() != "/bot":
        return None
    first_line = body.splitlines()[0].split()
    name = first_line[1].casefold() if len(first_line) > 1 else UNKNOWN
    return name if name in COMMANDS else UNKNOWN


def find_commands(context):
    since = context.now - WINDOW
    path = f"repos/{os.environ['GITHUB_REPOSITORY']}/issues/comments"
    owner = int(os.environ["GITHUB_REPOSITORY_OWNER_ID"])
    found = []
    try:
        for comment in read_list(path, since=since.strftime("%Y-%m-%dT%H:%M:%SZ")):
            if comment["user"] is None or comment["user"]["id"] != owner or read_time(comment["created_at"]) < since:
                continue
            if name := command_name(comment["body"]):
                number = int(ISSUE.search(comment["issue_url"])[1])
                found.append((comment["created_at"], comment["id"], name, number))
    except (AttributeError, KeyError, TypeError, ValueError):
        raise Unavailable from None
    for time, ident, name, number in sorted(found):
        blocked = "unknown_command" if name == UNKNOWN else None if name in AVAILABLE else "not_available"
        yield Candidate(
            task=name,
            cause="command",
            reason="command",
            state=f"command-{ident}",
            bot=COMMANDS.get(name),
            item=number,
            command={"id": ident, "time": time},
            blocked=blocked,
        )


SOURCES = {"the maintainer's commands": find_commands}
TASKS = {}


def why_not(candidate, context, history):
    mode = context.modes[candidate.bot]
    if candidate.blocked:
        return candidate.blocked
    if mode == "off":
        return "off"
    if mode == "dry-run" and context.event != "workflow_dispatch":
        return "dry_run"
    return history.hold(candidate.step(mode, None))


def choose(sources, context, history):
    passed, problems = [], []
    for name, find in sources.items():
        try:
            for candidate in find(context):
                why = why_not(candidate, context, history)
                if why is None:
                    try:
                        return candidate, candidate.data(), passed, problems
                    except Unavailable:
                        why = "unreadable"
                passed.append((candidate, why))
        except Unavailable:
            problems.append(f"GitHub didn't give a usable answer about {name}, so this run went on without them.")
    return None, {}, passed, problems


def choose_sources(task, number):
    if not task:
        if number:
            raise Refused("A number needs a task.")
        return SOURCES
    if task not in TASKS:
        raise Refused("There is no such task.")
    if number and not NUMBER.fullmatch(number):
        raise Refused("The number isn't a plain number.")
    return {"this task": lambda context: TASKS[task](context, int(number) if number else None)}


def describe(candidate):
    repo = os.environ["GITHUB_REPOSITORY"]
    where = ""
    if candidate.item and candidate.bot == "checks":
        where = f" for [run {candidate.item}](https://github.com/{repo}/actions/runs/{candidate.item})"
    elif candidate.item:
        anchor = f"#issuecomment-{candidate.command['id']}" if candidate.command else ""
        where = f" on [#{candidate.item}](https://github.com/{repo}/issues/{candidate.item}{anchor})"
    if candidate.cause != "command":
        return f"`{candidate.task}`{where}"
    return f"{'A `/bot` command' if candidate.task == UNKNOWN else f'`/bot {candidate.task}`'}{where}"


def summarize(chosen, mode, passed, problems, history):
    limit = history.limits["claude_runs_per_day"]
    lines = [f"## Upkeep: {'nothing to do' if chosen is None else 'next step'}", ""]
    if chosen:
        lines += [
            f"- **Step:** {describe(chosen)}",
            f"- **Reason:** {REASONS[chosen.reason]}",
            f"- **Needs Claude:** {'yes' if chosen.claude else 'no'}",
        ]
    lines.append(f"- **Mode:** {mode}{', so nothing is written to GitHub' if mode == 'dry-run' else ''}")
    if history.failed:
        lines.append(f"- **Claude runs in the last 24 hours:** the count failed, so the limit of {limit} counts as reached")
    else:
        lines.append(f"- **Claude runs in the last 24 hours:** {len(history.claude_runs())} of {limit}")
    if history.pause(None):
        lines.append("- **Paused:** all bots, because Claude couldn't sign in or the plan was used up")
    elif paused := [bot for bot in BOTS if history.pause(bot)]:
        lines.append(f"- **Paused after failed Claude runs:** {', '.join(paused)}")
    lines += [f"- **Passed over:** {describe(candidate)}: {PASSED[why]}" for candidate, why in passed]
    for run in history.runs:
        lines += [f"- **Not readable:** `{name}` of run {run.number}, so it was ignored" for name in run.unreadable]
    return "\n".join([*lines, *(f"- **Problem:** {problem}" for problem in problems), ""])


def show(text):
    print(text)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
        file.write(text + "\n")


def hand_over(**values):
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
        file.writelines(f"{name}={value}\n" for name, value in values.items() if value is not None)


def read_commit():
    root = Path(__file__).resolve().parents[2]
    done = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True)
    commit = done.stdout.strip()
    if done.returncode or not COMMIT.fullmatch(commit):
        raise Refused("The newest commit of main couldn't be read.")
    return commit


def write_data(folder, files):
    folder.mkdir(parents=True)
    for name, content in files.items():
        if not DATA_FILE.fullmatch(name):
            raise ValueError("a data file has a wrong name")
        (folder / name).write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")


def pick(out, data):
    commit = read_commit()
    modes = read_modes(os.environ)
    if modes[None] == "off":
        show("## Upkeep: off\n\nThe variable `UPKEEP` isn't `on` or `dry-run`, so this run did nothing.\n")
        hand_over(mode="off", commit=commit)
        return 0
    sources = choose_sources(os.environ.get("TASK", ""), os.environ.get("NUMBER", ""))
    context = Context(datetime.now(UTC).replace(microsecond=0), os.environ["GITHUB_EVENT_NAME"], modes)
    history = read_history(context.now)
    chosen, files, passed, problems = choose(sources, context, history)
    mode = modes[chosen.bot] if chosen else modes[None]
    if chosen:
        if chosen.claude and not files:
            raise ValueError("a step for Claude has no data files")
        out.mkdir(parents=True)
        write_step(out / "step.json", chosen.step(mode, commit))
        if files:
            write_data(data, files)
    show(summarize(chosen, mode, passed, problems, history))
    if chosen:
        hand_over(mode=mode, commit=commit, task=chosen.task, item=chosen.item if is_number(chosen.item) else None)
        return 0
    hand_over(mode=mode, commit=commit)
    if history.failed or problems:
        print("::error::GitHub didn't give a usable answer, so this run may have missed something. The summary says more.")
        return 1
    return 0


def main():
    parser = argparse.ArgumentParser(description="Choose the next step of the upkeep bots.")
    parser.add_argument("--out", required=True, type=Path, help="a new folder for step.json")
    parser.add_argument("--data", required=True, type=Path, help="a new folder for the data files that Claude gets")
    args = parser.parse_args()
    try:
        return pick(args.out, args.data)
    except Refused as reason:
        show(f"## Upkeep: stopped\n\n{reason}\n")
        print(f"::error::{reason}")
    except Exception as error:
        place = traceback.extract_tb(error.__traceback__)[-1]
        print(f"::error::pick stopped with {type(error).__name__} at {Path(place.filename).name}:{place.lineno}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
