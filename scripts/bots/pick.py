import argparse
import json
import os
import re
import subprocess
import sys
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import checks
import docs_check
import docs_issue
from ask import read_settings
from github_api import Unavailable, read_list
from inputs import COMMIT
from issues import find_new, read_issue, triage_facts, triage_files, why_no_triage
from limits import WINDOW, History, read_history, read_time, too_many_new_issues
from plain_report import render_without_claude
from status import ISSUE, Damaged, find_started, find_statuses, has_no_bots, read_status
from steps import BOTS, HELD_BACK, OPTIONAL, REASONS, VERSION, check_new_step, is_number, write_step

STRICTNESS = ("off", "dry-run", "on")
NUMBER = re.compile(r"[1-9][0-9]{0,14}", re.ASCII)
DATA_FILE = re.compile(r"[a-z][a-z0-9_-]*\.json")
COMMANDS = {"triage": "triage", "fix": "fix", "stop": None}
AVAILABLE = ("stop", "triage")
HOLDS_BACK = ("command_limit", "count_failed")
STUCK_DAYS = 7
FLOODED = "New issues have started too many runs in the last 24 hours, so this one did nothing. The next scheduled run looks at them."
UNKNOWN = "unknown"
KEPT = ", and one of the rest is kept for the daily check of the documents"
PASSED = {
    "not_available": "it isn't available yet",
    "unknown_command": "there is no such command",
    "no_bots": "the label `no-bots` keeps the bots away",
    "pull_request": "it works only on an issue, and this is a pull request",
    "by_a_bot": "a bot opened this issue",
    "closed": "the issue is closed",
    "off": "its bot is off",
    "dry_run": "a dry run works only when it is started by hand",
    "nothing_to_do": "there is nothing to do for it",
    "unreadable": "GitHub didn't give a usable answer about it",
    "count_failed": "it needs Claude, and the count of Claude runs failed",
    "history_unknown": "the runs of the last 24 hours couldn't all be read, so it may have been tried already",
    "daily_limit": "it needs Claude, and the daily limit is reached",
    "kept_for_docs": "it needs Claude, and the last free run is kept for the daily check of the documents",
    "command_limit": "it needs Claude, and the daily limit for commands is reached",
    "bot_limit": "it needs Claude, and the daily limit for this kind of step is reached",
    "all_paused": "Claude couldn't sign in or the plan was used up in the last 24 hours, so all bots are paused",
    "bot_paused": "too many of this bot's Claude runs failed in the last 24 hours, so it is paused",
    "stop_tried": "it was tried too often in the last 24 hours and still isn't answered, so add the label `no-bots` by hand",
    "never_finished": "Claude was stopped before the report was finished, and the same failure isn't looked at again. Read the log yourself",
    "damaged_issue": "the bots can't read the first line of its open issue. Close that issue, and the next run opens a new one",
    "damaged_docs_issue": "the bots can't read the first line of the issue about the documents, or there are two such issues. They change nothing "
    "there and open no other one. Bring the first line back from the issue's edit history, or delete the issue that is too much",
    "no_docs_start": "`docs_from` in `scripts/bots/settings.json` is empty, so the check of the documents doesn't know where to begin",
    "docs_start_unknown": "the last checked commit isn't on `main`, so the documents aren't checked. The bots never start over by themselves. "
    "Bring the first line of the issue back from its edit history, or delete that issue. If there is none, correct `docs_from` in "
    "`scripts/bots/settings.json`",
    "docs_full": "the issue about the documents is full, so merged changes wait for their check. Correct or tick some lines there, also if "
    "the issue is closed",
    "first_night": "a failed release is reported only when two nights in a row failed",
    "tried": "it was already tried in the last 24 hours, and nothing has changed since",
}
UNREADABLE = {
    "step.json": "so what that run tried isn't known. If it called Claude, it counts towards both daily limits and the limits of every bot",
    "failure.json": "so that run counts as failed for an unknown reason",
}


class Refused(Exception):
    pass


@dataclass(frozen=True)
class Context:
    now: datetime
    event: str
    modes: dict
    history: History
    commit: str | None = None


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
    extra: dict = field(default_factory=dict)
    facts: Callable[[dict], dict] = field(default=lambda files: {}, compare=False)

    def step(self, mode, commit):
        if set(self.extra) - set(OPTIONAL):
            raise ValueError("the step has an unknown field")
        names = ("bot", "task", "cause", "claude", "item", "state", "command", "reason")
        return {"version": VERSION, "mode": mode, "commit": commit} | {name: getattr(self, name) for name in names} | self.extra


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


def why_blocked(name, issue):
    if has_no_bots(issue["labels"]):
        return "no_bots"
    if name not in AVAILABLE:
        return "not_available"
    return why_no_triage(issue) if name == "triage" else None


def for_triage(number, context):
    owner = int(os.environ["GITHUB_REPOSITORY_OWNER_ID"])
    return {"claude": True, "data": lambda: triage_files(read_issue(number), owner, context.now), "facts": triage_facts}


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
    statuses, unread = {}, set()
    for time, ident, name, number in sorted(found):
        try:
            if number in unread and name != "stop":
                raise Unavailable
            if number not in statuses:
                statuses[number] = read_status(number)
            if ident <= statuses[number].last_command:
                continue
            blocked = "unknown_command" if name == UNKNOWN else None if name == "stop" else why_blocked(name, read_issue(number))
        except Unavailable:
            blocked = "unreadable"
            unread.add(number)
        yield Candidate(
            task=name,
            cause="command",
            reason="command",
            state=f"command-{ident}",
            bot=COMMANDS.get(name),
            item=number,
            command={"id": ident, "time": time},
            blocked=blocked,
            **(for_triage(number, context) if name == "triage" else {}),
        )
    if unread:
        raise Unavailable


class Reports:
    def __init__(self, issues):
        self.since = next((issue["created_at"] for issue in issues if issue["comments"]), None)
        self.numbers, self.failed = None, False

    def has(self, number):
        if self.numbers is None and not self.failed:
            self.failed = True
            self.numbers = {found for found, _ in find_statuses(self.since)}
            self.failed = False
        if self.failed:
            raise Unavailable
        return number in self.numbers


def has_report(number, why, reports):
    return reports.has(number) or (why is None and read_status(number).comment is not None)


def find_new_issues(context):
    unread = False
    found = find_new(read_settings()["triage_from"], int(os.environ["GITHUB_REPOSITORY_OWNER_ID"]))
    new = [issue for issue in found if not has_no_bots(issue["labels"])]
    reports = Reports(new)
    for issue in new:
        number = issue["number"]
        candidate = Candidate(
            task="triage",
            cause="automatic",
            reason="new_issue",
            state=f"issue-{number}",
            bot="triage",
            item=number,
            **for_triage(number, context),
        )
        try:
            if issue["comments"]:
                why = why_not(candidate, context)
                if why not in (None, "tried") or has_report(number, why, reports):
                    continue
        except Unavailable:
            candidate, unread = replace(candidate, blocked="unreadable"), True
        yield candidate
    if unread:
        raise Unavailable


def find_checks(context):
    if context.modes["checks"] != "off":
        for fields in checks.find(context):
            yield Candidate(bot="checks", cause="automatic", **fields)


def find_docs(context):
    if context.modes["docs"] == "off":
        return
    fields = {"task": docs_issue.UPDATE, "cause": "automatic", "reason": "docs_changed", "bot": "docs"}
    try:
        issue = docs_issue.find()
    except Damaged as error:
        yield Candidate(item=error.args[0], state="damaged", blocked="damaged_docs_issue", **fields)
        return
    for found in docs_check.find(context, issue):
        yield Candidate(**found)
    if issue is None:
        return
    blocked = "no_bots" if issue.left_alone else None
    if docs_issue.needs_update(issue, context.commit):
        state = f"issue-{issue.number}/{issue.updated}/{context.commit}"
        yield Candidate(item=issue.number, state=state, blocked=blocked, **fields)
    if docs_issue.lines_to_remind_of(issue, context.now):
        state = f"issue-{issue.number}/{issue.marker.get('reminded', 'first')}"
        fields |= {"task": docs_issue.REMIND, "reason": "docs_waiting"}
        yield Candidate(item=issue.number, state=state, blocked=blocked, **fields)


def start_docs(context, number):
    if context.modes["docs"] == "off":
        yield Candidate(task="docs", cause="manual", reason="docs_due", state="off", bot="docs", blocked="off")
        return
    try:
        issue = docs_issue.find()
    except Damaged as error:
        about = {"item": error.args[0], "state": "damaged", "blocked": "damaged_docs_issue"}
        yield Candidate(task="docs", cause="manual", reason="docs_due", bot="docs", **about)
        return
    for found in docs_check.find(context, issue, by_hand=True):
        yield Candidate(**found)


def start_checks(context, number):
    if context.modes["checks"] == "off":
        yield Candidate(task="checks", cause="automatic", reason="failed_again", state="off", bot="checks", blocked="off")
    yield from find_checks(context)


def start_triage(context, number):
    if number is None:
        yield from find_new_issues(context)
        return
    yield Candidate(
        task="triage",
        cause="manual",
        reason="manual",
        state=f"issue-{number}",
        bot="triage",
        item=number,
        blocked=why_blocked("triage", read_issue(number)),
        **for_triage(number, context),
    )


SOURCES = {
    "the maintainer's commands": find_commands,
    "failed checks": find_checks,
    "the docs issue": find_docs,
    "new issues": find_new_issues,
}
TASKS = {"triage": start_triage, "checks": start_checks, "docs": start_docs}
WITH_NUMBER = ("triage",)


def where(error):
    place = traceback.extract_tb(error.__traceback__)[-1]
    return f"{type(error).__name__} at {Path(place.filename).name}:{place.lineno}"


def why_not(candidate, context):
    check_new_step(candidate.step("on", "0" * 40))
    if candidate.blocked is not None and candidate.blocked not in PASSED:
        raise ValueError("there is no sentence for this")
    mode = context.modes[candidate.bot]
    if candidate.blocked:
        return candidate.blocked
    if mode == "off":
        return "off"
    if mode == "dry-run" and context.event != "workflow_dispatch":
        return "dry_run"
    return context.history.hold(candidate.step(mode, None))


@dataclass
class Notes:
    passed: list = field(default_factory=list)
    broken: list = field(default_factory=list)
    problems: list = field(default_factory=list)
    stuck: list = field(default_factory=list)

    def add_broken(self, sentence, error):
        self.broken.append(sentence)
        print(f"::warning::Something broken was passed over: {where(error)}")


def hold_back(candidate, history):
    free = history.next_free(candidate.cause)
    retry_at = free and free.strftime("%Y-%m-%dT%H:%M:%SZ")
    return replace(candidate, task=HELD_BACK, reason="held_back", claude=False, data=dict, extra={"retry_at": retry_at})


def load(candidate):
    files = candidate.data()
    if candidate.claude and not files:
        raise ValueError("a step for Claude has no data files")
    if not all(DATA_FILE.fullmatch(name) for name in files):
        raise ValueError("a data file has a wrong name")
    texts = {name: json.dumps(content, indent=2, allow_nan=False) + "\n" for name, content in files.items()}
    if files:
        candidate = replace(candidate, extra=candidate.extra | candidate.facts(files))
        check_new_step(candidate.step("on", "0" * 40))
    return candidate, texts


def choose(sources, context):
    notes = Notes()
    for name, find in sources.items():
        try:
            for candidate in find(context):
                try:
                    why = why_not(candidate, context)
                    if why in HOLDS_BACK and candidate.cause == "command":
                        notes.passed.append((candidate, why))
                        candidate = hold_back(candidate, context.history)
                        why = why_not(candidate, context)
                    if why is None:
                        return *load(candidate), notes
                except Unavailable:
                    why = "unreadable"
                    notes.problems.append(f"GitHub didn't give a usable answer about one step from {name}, so this run went on without it.")
                except (Exception, SystemExit) as error:
                    item = getattr(candidate, "item", None)
                    number = f", number {item}" if is_number(item) else ""
                    notes.add_broken(f"One step from {name}{number}: our code can't handle it, so this run went on without it.", error)
                    continue
                notes.passed.append((candidate, why))
        except Unavailable:
            notes.problems.append(f"GitHub didn't give a usable answer about {name}, so this run went on without them.")
        except (Exception, SystemExit) as error:
            notes.add_broken(f"The search for {name} stopped with an error, so this run went on without the rest of them.", error)
    return None, {}, notes


def find_stuck(context, notes, chosen):
    since = context.now - timedelta(days=STUCK_DAYS)
    try:
        for number in find_started(since.strftime("%Y-%m-%dT%H:%M:%SZ")):
            if chosen is not None and chosen.item == number:
                continue
            issue = read_issue(number)
            if issue["state"] == "open" and not has_no_bots(issue["labels"]):
                notes.stuck.append(number)
    except (KeyError, Unavailable):
        notes.problems.append("GitHub didn't give a usable answer about reports that were never finished, so some may be missing here.")
    except (Exception, SystemExit) as error:
        notes.add_broken("The search for reports that were never finished stopped with an error.", error)
    if notes.stuck:
        print(f"::warning::Claude was stopped before the report was finished: {', '.join(f'#{number}' for number in notes.stuck)}")


def choose_sources(task, number):
    if not task:
        if number:
            raise Refused("A number needs a task.")
        return SOURCES
    if task not in TASKS:
        raise Refused("There is no such task.")
    if number and not NUMBER.fullmatch(number):
        raise Refused("The number isn't a plain number.")
    if number and task not in WITH_NUMBER:
        raise Refused("This task takes no number.")
    return {"this task": lambda context: TASKS[task](context, int(number) if number else None)}


def describe(candidate):
    repo = os.environ["GITHUB_REPOSITORY"]
    where = ""
    if candidate.item and candidate.bot == "checks":
        where = f" for [run {candidate.item}](https://github.com/{repo}/actions/runs/{candidate.item})"
    elif candidate.item:
        anchor = f"#issuecomment-{candidate.command['id']}" if candidate.command else ""
        where = f" on [#{candidate.item}](https://github.com/{repo}/issues/{candidate.item}{anchor})"
    if candidate.task == HELD_BACK:
        return f"say that a command{where} is held back"
    if candidate.cause != "command":
        check = f" of `{candidate.extra['check']}`" if "check" in candidate.extra else ""
        return f"`{candidate.task}`{check}{where}"
    return f"{'A `/bot` command' if candidate.task == UNKNOWN else f'`/bot {candidate.task}`'}{where}"


def summarize(chosen, mode, notes, history, commit):
    limit, for_commands = history.daily_limit("automatic"), history.daily_limit("command")
    lines = [f"## Upkeep: {'nothing to do' if chosen is None else 'next step'}", ""]
    if chosen:
        lines += [
            f"- **Step:** {describe(chosen)}",
            f"- **Reason:** {REASONS[chosen.reason]}",
            f"- **Needs Claude:** {'yes' if chosen.claude else 'no'}",
        ]
    lines.append(f"- **Mode:** {mode}{', so nothing is written to GitHub' if mode == 'dry-run' else ''}")
    if history.failed:
        lines.append(
            f"- **Claude runs in the last 24 hours:** the count failed, so the limits of {limit}, and of {for_commands} by command, count as reached"
        )
    else:
        others, commands = history.runs_towards("automatic"), history.runs_towards("command")
        lines.append(
            f"- **Claude runs in the last 24 hours, without those by command:** {len(others)} of {limit}{KEPT if history.kept_runs() else ''}"
        )
        lines.append(f"- **Claude runs by command in the last 24 hours:** {len(commands)} of {for_commands}")
        if both := len(others) + len(commands) - len(history.claude_runs()):
            lines.append(f"- **In both counts:** {both}, because it isn't known whether a command started it")
    if history.pause(None):
        lines.append("- **Paused:** all bots, because Claude couldn't sign in or the plan was used up")
    elif paused := [bot for bot in BOTS if history.pause(bot)]:
        lines.append(f"- **Paused after failed Claude runs:** {', '.join(paused)}")
    lines += [f"- **Passed over:** {describe(candidate)}: {PASSED[why]}" for candidate, why in notes.passed]
    lines += [
        f"- **Never finished:** [#{number}](https://github.com/{os.environ['GITHUB_REPOSITORY']}/issues/{number}): its status comment says that "
        "Claude is working, but no run is. Write `/bot triage` there to start again"
        for number in notes.stuck
    ]
    lines += [f"- **Broken:** {sentence}" for sentence in notes.broken]
    for run in history.runs:
        lines += [f"- **Not readable:** `{name}` of run {run.number}, {UNREADABLE[name]}" for name in run.unreadable]
    lines += [f"- **Problem:** {problem}" for problem in notes.problems]
    if chosen and chosen.task == "report" and mode == "dry-run":
        step = chosen.step(mode, commit)
        lines += ["", "**An issue would say this:**", "", render_without_claude(step, os.environ["GITHUB_REPOSITORY"])]
    return "\n".join([*lines, ""])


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


def is_flooded(now):
    try:
        return too_many_new_issues(now)
    except Unavailable:
        return False


def pick(out, data):
    commit = read_commit()
    modes = read_modes(os.environ)
    if modes[None] == "off":
        show("## Upkeep: off\n\nThe variable `UPKEEP` isn't `on` or `dry-run`, so this run did nothing.\n")
        hand_over(mode="off", commit=commit)
        return 0
    event = os.environ["GITHUB_EVENT_NAME"]
    sources = choose_sources("triage" if event == "issues" else os.environ.get("TASK", ""), os.environ.get("NUMBER", ""))
    now = datetime.now(UTC).replace(microsecond=0)
    if event == "issues" and is_flooded(now):
        show(f"## Upkeep: nothing to do\n\n{FLOODED}\n")
        hand_over(mode=modes[None], commit=commit)
        return 0
    context = Context(now, event, modes, read_history(now, modes["docs"] == "on"), commit)
    chosen, files, notes = choose(sources, context)
    find_stuck(context, notes, chosen)
    mode = modes[chosen.bot] if chosen else modes[None]
    if chosen:
        out.mkdir(parents=True)
        write_step(out / "step.json", chosen.step(mode, commit))
        if files:
            data.mkdir(parents=True)
            for name, text in files.items():
                (data / name).write_text(text, encoding="utf-8")
    show(summarize(chosen, mode, notes, context.history, commit))
    broken = len(notes.broken) or None
    if chosen:
        hand_over(mode=mode, commit=commit, task=chosen.task, item=chosen.item, broken=broken)
        return 0
    hand_over(mode=mode, commit=commit, broken=broken)
    if context.history.failed or notes.problems or broken:
        print("::error::This run may have missed something. The summary says what.")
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
    except (Exception, SystemExit) as error:
        print(f"::error::pick stopped with {where(error)}")
        show(f"## Upkeep: stopped\n\nThe code that chooses a step stopped with an error: {where(error)}.\n")
    return 1


if __name__ == "__main__":
    sys.exit(main())
