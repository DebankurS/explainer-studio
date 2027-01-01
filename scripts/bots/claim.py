import argparse
import os
import sys
import traceback
from datetime import UTC, datetime
from pathlib import Path

import docs_check
import docs_issue
from check_report import CHECKS
from github_api import Unavailable, load_json
from plain_report import render_passed, render_started, render_without_claude
from status import Damaged, find_open, is_left_alone, leave_alone, list_check_issues, read_status, write_check_issue, write_status
from steps import HELD_BACK, check_step

STARTS = ("triage",)
CHECK_STEPS = {"checks": "started", "report": "done", "passed": "passed"}
TEXTS = {
    "started": "**Claude is looking into this.** The result will replace this text. "
    "If this text stays, the run was stopped. [See the run]({run})",
    "held_back": "**[This command]({command}) was held back.** {when} Then write the command again. [See the run]({run})",
    "stopped": "**The upkeep bots leave this alone.** The maintainer asked for it with [`/bot stop`]({command}), "
    "so it has the label `no-bots`. The bots can work here again once the maintainer removes the label.",
    "failed": "**`/bot stop` didn't work.** GitHub didn't confirm the label `no-bots`, so the upkeep bots may still work here. "
    "The maintainer can add the label by hand, or write [the command]({command}) again. [See the run]({run})",
}
SUMMARIES = {
    "started": "The status comment on #{item} says that Claude has started.",
    "held_back": "The status comment on #{item} says that the command was held back.",
    "left_alone": "#{item} has the label `no-bots` by now, so nothing was recorded and Claude doesn't start.",
    "has_status": "#{item} has a status comment by now, so nothing was recorded, and it isn't looked at a second time.",
    "stopped": "#{item} has the label `no-bots`, and its status comment says so.",
    "failed": "GitHub didn't confirm the label `no-bots` on #{item}. Its status comment says so. Add the label by hand.",
    "not_answered": "#{item} has the label `no-bots`. Only the status comment may be missing, because GitHub gave no usable answer.",
    "nothing_confirmed": "GitHub gave no usable answer about #{item}, so the label `no-bots` may be missing. Add it by hand to be sure.",
}
CHECK_SUMMARIES = {
    "started": "Issue #{issue} says that Claude has started.",
    "done": "Issue #{issue} says what failed. Claude wasn't needed.",
    "passed": "Issue #{issue} says that the check passes again.",
    "left_alone": "Issue #{issue} has the label `no-bots` by now, so nothing was recorded and Claude doesn't start.",
}
DOCS_SUMMARIES = {
    "changed": "Issue #{issue} is up to date.",
    "closed": "Issue #{issue} is up to date and closed, because no line is left.",
    "opened": "Issue #{issue} is open again, because some lines are neither corrected nor ticked.",
    "nothing_to_do": "Issue #{issue} is up to date already, so nothing was written.",
    "left_alone": "Issue #{issue} has the label `no-bots` by now, so nothing was written.",
    "reminded": "A comment on issue #{issue} reminds the maintainer of the lines that are still open.",
    "started": "Issue #{issue} says that Claude is checking the documents.",
    "not_started": "The issue about the documents has the label `no-bots` by now, so nothing was recorded and Claude doesn't start.",
}
DOCS_NOT_CONFIRMED = (
    "GitHub gave no usable answer, so the issue about the documents may be out of date, or the comment that it is open again may be missing. "
    "A later run looks at it again, after a day at the latest."
)
NOT_REMINDED = (
    "GitHub didn't confirm the weekly comment, so it may be missing. It isn't tried again, and the next one comes in a week. "
    "Look at the open lines of issue #{issue} now."
)
WENT_WELL = ("started", "not_started", "held_back", "left_alone", "has_status", "stopped")
LIMIT_REACHED = "The Claude runs for commands are used up for now. They can start again on {day} at {time} UTC at the earliest."
COUNT_FAILED = "The bots couldn't count their Claude runs of the last 24 hours, so none starts. Wait until a run can count them again."


class Refused(Exception):
    pass


def refuse_answered(command, status):
    if command and command["id"] <= status.last_command:
        raise Refused("This command was already answered.")


def say_when(retry_at):
    return LIMIT_REACHED.format(day=retry_at[:10], time=retry_at[11:16]) if retry_at else COUNT_FAILED


def answer(number, command, status, result, retry_at=None):
    site = f"https://github.com/{os.environ['GITHUB_REPOSITORY']}"
    links = {"run": f"{site}/actions/runs/{os.environ['GITHUB_RUN_ID']}", "when": say_when(retry_at)}
    if command:
        links["command"] = f"{site}/issues/{number}#issuecomment-{command['id']}"
    write_status(number, status, TEXTS[result].format(**links), command or status.command, result)
    return result


def record(number, command, result, retry_at=None, only_first=False):
    status = read_status(number)
    refuse_answered(command, status)
    if only_first and status.comment is not None:
        return "has_status"
    if is_left_alone(number):
        return "left_alone"
    return answer(number, command, status, result, retry_at)


def stop(number, command):
    try:
        status = read_status(number)
    except Unavailable:
        status = None
    if status:
        refuse_answered(command, status)
    try:
        leave_alone(number)
        labelled = True
    except Unavailable:
        labelled = False
    try:
        if status:
            return answer(number, command, status, "stopped" if labelled else "failed")
    except Unavailable:
        pass
    return "not_answered" if labelled else "nothing_confirmed"


def record_check(step):
    if step["mode"] != "on" or step["item"] is None or step.get("check") not in CHECKS:
        raise Refused("This step can't be recorded in an issue.")
    if step["task"] == "report" and step["check"] == "reminders" and "reminders" not in step:
        raise Refused("This step doesn't say which reminders failed.")
    title, repo = CHECKS[step["check"]].title, os.environ["GITHUB_REPOSITORY"]
    found = find_open(list_check_issues(state="open"), step["check"], title)
    if found and found.left_alone:
        return "left_alone", found.number
    if found and found.marker is None:
        raise Refused("The first line of the open issue about this can't be read. Close that issue.")
    if found and (found.marker["run"] > step["item"] or (step["task"] != "passed" and found.has_seen(step["item"]))):
        raise Refused("The open issue already tells about this run or a newer one.")
    if step["task"] == "passed":
        if not found:
            raise Refused("There is no open issue about this check.")
        text = render_passed(step, repo)
    elif step["task"] == "checks":
        text = render_started(step, repo, f"https://github.com/{repo}/actions/runs/{os.environ['GITHUB_RUN_ID']}")
    else:
        text = render_without_claude(step, repo)
    result = CHECK_STEPS[step["task"]]
    return result, write_check_issue(found, step, result, text, title)


def update_docs(step):
    starts, now = step["task"] == docs_check.TASK, datetime.now(UTC)
    if step["mode"] != "on" or (step["item"] is None and not starts) or (starts and not docs_check.is_complete(step)):
        raise Refused("This step can't be done on the issue about the documents.")
    try:
        if starts:
            known = (step["from"], step["amount"], step["document"], step["half"])
            number = docs_issue.start(now.strftime("%Y-%m-%dT%H:%M:%SZ"), step["commit"], *known)
            return ("started", number) if number else ("not_started", step["item"])
        if step["task"] == docs_issue.REMIND:
            return docs_issue.remind(step["item"], step["commit"], now), step["item"]
        return docs_issue.update(step["item"], step["commit"]), step["item"]
    except docs_issue.NotCommented:
        raise Refused(NOT_REMINDED.format(issue=step["item"])) from None
    except Damaged:
        raise Refused("The first line of the issue about the documents can't be read, so nothing was written.") from None
    except Unavailable:
        if starts:
            raise
        raise Refused(DOCS_NOT_CONFIRMED) from None


def claim(step):
    number, command = step["item"], step["command"]
    if step["mode"] != "on" or number is None or step["task"] not in ("stop", HELD_BACK, *STARTS):
        raise Refused("This step can't be recorded on an issue or a pull request.")
    if step["task"] in STARTS:
        return record(number, command, "started", only_first=step["cause"] == "automatic")
    if command is None:
        raise Refused("Only a command can stop the bots or be held back.")
    return stop(number, command) if step["task"] == "stop" else record(number, command, "held_back", step.get("retry_at"))


def show(title, text):
    print(text)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
        file.write(f"## Upkeep: {title}\n\n{text}\n")


def main():
    parser = argparse.ArgumentParser(description="Record the chosen step on its issue or pull request, and do /bot stop.")
    parser.add_argument("--step", required=True, type=Path, help="step.json from pick")
    args = parser.parse_args()
    try:
        step, issue = check_step(load_json(args.step.read_bytes())), None
        if step["task"] in CHECK_STEPS:
            result, issue = record_check(step)
            text = CHECK_SUMMARIES[result].format(issue=issue)
        elif step["task"] in (docs_check.TASK, docs_issue.UPDATE, docs_issue.REMIND):
            result, issue = update_docs(step)
            text = DOCS_SUMMARIES[result].format(issue=issue)
        else:
            result = claim(step)
            text = SUMMARIES[result].format(item=step["item"])
        if issue or result in WENT_WELL:
            show(
                "nothing recorded" if result in ("left_alone", "has_status", "not_started", "nothing_to_do") else "recorded on GitHub", text
            )
            if result == "started":
                with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
                    file.write("started=true\n")
                    if issue:
                        file.write(f"issue={issue}\n")
            return 0
    except Refused as reason:
        text = str(reason)
    except Unavailable:
        text = "GitHub gave no usable answer, so Claude doesn't start. The status comment or the issue may already say that it has."
    except (Exception, SystemExit) as error:
        place = traceback.extract_tb(error.__traceback__)[-1]
        text = f"The code that records a step stopped with an error: {type(error).__name__} at {Path(place.filename).name}:{place.lineno}."
    print("::error::The step wasn't recorded as planned. The summary says why.")
    show("not recorded", text)
    return 1


if __name__ == "__main__":
    sys.exit(main())
