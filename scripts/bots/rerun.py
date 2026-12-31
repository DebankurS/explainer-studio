import argparse
import os
import re
import sys
import traceback
from pathlib import Path

from checks import EVENTS, FAILED, RERUNS
from github_api import Unavailable, call, load_json, read
from limits import counts

NUMBER = re.compile(r"[1-9][0-9]{0,14}", re.ASCII)
FOLDER = ".github/workflows/"


class Refused(Exception):
    pass


def check_run(run, number):
    if run["id"] != number:
        raise Unavailable
    workflow = run["path"].split("@")[0].removeprefix(FOLDER)
    if workflow not in RERUNS or run["path"].split("@")[0] != FOLDER + workflow:
        raise Refused("It doesn't belong to a workflow that may be rerun.")
    if not any(counts(run, event) for event in EVENTS[workflow]):
        raise Refused("It isn't one of this repo's own runs on main.")
    if run["status"] != "completed" or run["conclusion"] not in FAILED:
        raise Refused("It hasn't failed.")
    if run["run_attempt"] != 1:
        raise Refused("It was rerun already.")


def rerun(text):
    if not NUMBER.fullmatch(text):
        raise Refused("The number isn't a plain number.")
    path = f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{int(text)}"
    try:
        check_run(load_json(read(path)), int(text))
    except (AttributeError, KeyError, TypeError, ValueError):
        raise Unavailable from None
    call("POST", f"{path}/rerun-failed-jobs")


def show(title, text):
    print(text)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
        file.write(f"## Upkeep: {title}\n\n{text}\n")


def main():
    parser = argparse.ArgumentParser(description="Run the failed jobs of one of our own runs once more.")
    parser.add_argument("--run", required=True, help="the ID of the failed run")
    args = parser.parse_args()
    try:
        rerun(args.run)
        show("failed jobs run again", "GitHub runs the failed jobs once more. If they fail again, a later run reports it.")
        return 0
    except Refused as reason:
        text = f"The run wasn't rerun. {reason}"
    except Unavailable:
        text = "GitHub gave no usable answer, so the failed jobs may not run again. If they don't, a later run reports the failure."
    except Exception as error:
        place = traceback.extract_tb(error.__traceback__)[-1]
        text = f"The code that reruns jobs stopped with an error: {type(error).__name__} at {Path(place.filename).name}:{place.lineno}."
    print("::error::The failed jobs weren't rerun as planned. The summary says why.")
    show("not rerun", text)
    return 1


if __name__ == "__main__":
    sys.exit(main())
