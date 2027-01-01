import argparse
import os
import sys
import traceback
from pathlib import Path

from github_api import Unavailable, load_json
from status import is_left_alone, leave_alone, read_status, write_status
from steps import HELD_BACK, check_step

STARTS = ("triage",)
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
    "stopped": "#{item} has the label `no-bots`, and its status comment says so.",
    "failed": "GitHub didn't confirm the label `no-bots` on #{item}. Its status comment says so. Add the label by hand.",
    "not_answered": "#{item} has the label `no-bots`. Only the status comment may be missing, because GitHub gave no usable answer.",
    "nothing_confirmed": "GitHub gave no usable answer about #{item}, so the label `no-bots` may be missing. Add it by hand to be sure.",
}
WENT_WELL = ("started", "held_back", "left_alone", "stopped")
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


def record(number, command, result, retry_at=None):
    status = read_status(number)
    refuse_answered(command, status)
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


def claim(step):
    number, command = step["item"], step["command"]
    if step["mode"] != "on" or number is None or step["task"] not in ("stop", HELD_BACK, *STARTS):
        raise Refused("This step can't be recorded on an issue or a pull request.")
    if step["task"] in STARTS:
        return record(number, command, "started")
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
        step = check_step(load_json(args.step.read_bytes()))
        result = claim(step)
        text = SUMMARIES[result].format(item=step["item"])
        if result in WENT_WELL:
            show("nothing recorded" if result == "left_alone" else "recorded on GitHub", text)
            if result == "started":
                with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
                    file.write("started=true\n")
            return 0
    except Refused as reason:
        text = str(reason)
    except Unavailable:
        text = "GitHub gave no usable answer, so Claude doesn't start. The status comment may already say that it has."
    except Exception as error:
        place = traceback.extract_tb(error.__traceback__)[-1]
        text = f"The code that records a step stopped with an error: {type(error).__name__} at {Path(place.filename).name}:{place.lineno}."
    print("::error::The step wasn't recorded as planned. The summary says why.")
    show("not recorded", text)
    return 1


if __name__ == "__main__":
    sys.exit(main())
