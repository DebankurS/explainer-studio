import argparse
import os
import sys
import traceback
from pathlib import Path

from github_api import Unavailable, load_json
from status import leave_alone, read_status, write_status
from steps import check_step

STARTS = ("triage",)
TEXTS = {
    "started": "**Claude is looking into this.** The result will replace this text. [See the run]({run})",
    "stopped": "**The upkeep bots leave this alone.** The maintainer asked for it with [`/bot stop`]({command}), "
    "so it has the label `no-bots`. The bots can work here again once the maintainer removes the label.",
    "failed": "**`/bot stop` didn't work.** GitHub didn't confirm the label `no-bots`, so the upkeep bots may still work here. "
    "The maintainer can add the label by hand, or write [the command]({command}) again. [See the run]({run})",
}
SUMMARIES = {
    "started": "The status comment on #{item} says that Claude has started.",
    "stopped": "#{item} has the label `no-bots`, and its status comment says so.",
    "failed": "GitHub didn't confirm the label `no-bots` on #{item}. Its status comment says so. Add the label by hand.",
}


class Refused(Exception):
    pass


def try_to_stop(number):
    try:
        leave_alone(number)
    except Unavailable:
        return "failed"
    return "stopped"


def claim(step):
    number, command = step["item"], step["command"]
    if step["mode"] != "on" or number is None or step["task"] not in ("stop", *STARTS):
        raise Refused("This step can't be recorded on an issue or a pull request.")
    if step["task"] == "stop" and command is None:
        raise Refused("Only a command can stop the bots.")
    status = read_status(number)
    if command and command["id"] <= status.last_command:
        raise Refused("This command was already answered.")
    result = try_to_stop(number) if step["task"] == "stop" else "started"
    site = f"https://github.com/{os.environ['GITHUB_REPOSITORY']}"
    links = {"run": f"{site}/actions/runs/{os.environ['GITHUB_RUN_ID']}"}
    if command:
        links["command"] = f"{site}/issues/{number}#issuecomment-{command['id']}"
    write_status(number, status, TEXTS[result].format(**links), command or status.command, result)
    return result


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
        if result != "failed":
            show("recorded on GitHub", text)
            return 0
    except Refused as reason:
        text = str(reason)
    except Unavailable:
        text = "GitHub didn't give a usable answer, so the step may be only partly recorded. Look at the issue or pull request."
    except Exception as error:
        place = traceback.extract_tb(error.__traceback__)[-1]
        text = f"The code that records a step stopped with an error: {type(error).__name__} at {Path(place.filename).name}:{place.lineno}."
    print("::error::The step wasn't recorded as planned. The summary says why.")
    show("not recorded", text)
    return 1


if __name__ == "__main__":
    sys.exit(main())
