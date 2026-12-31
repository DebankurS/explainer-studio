import argparse
import os
import sys
import traceback
from pathlib import Path

import triage
from ask import REASONS, check_content
from findings import MAX_COMMENT, leaks, read_output
from github_api import Unavailable, load_json, read, write
from status import has_no_bots, issue_path, read_status, write_status
from steps import check_step

ROOT = Path(__file__).resolve().parents[2]
NEEDED = ("offered", "comments_left_out", "collapsed")
FAILED = "**Claude couldn't finish.** {why} [See the run]({run})\n\n**For the maintainer:** `/bot triage` tries again."
WHY = {
    "sign_in": "It couldn't sign in, so all bots that start by themselves pause for a day. The Claude token may need to be renewed.",
    "plan_used_up": "The Claude plan is used up, so all bots that start by themselves pause for a day.",
    "dollar_limit": "It reached the cost limit for one report.",
    "turn_limit": "It reached the limit of steps for one report.",
    "time_limit": "It took too long.",
    "unusable_answer": "Its answer didn't pass our checks, so it isn't shown.",
    "other": "Something else went wrong.",
}
LEFT_ALONE = "The label `no-bots` was added in the meantime, so nothing was written to GitHub."
NOT_WRITTEN = "GitHub gave no usable answer, so the status comment may still say that Claude is working."
NOT_LABELLED = "The status comment is written. GitHub didn't confirm the label `{label}`, so it may be missing."


class Refused(Exception):
    pass


def read_step(path):
    step = check_step(load_json(path.read_bytes()))
    if step["task"] != triage.TASK or step["item"] is None or any(name not in step for name in NEEDED):
        raise Refused("This step has no report to write.")
    return step


def read_answer(path, step):
    written = load_json(read_output(path))
    if type(written) is not dict or set(written) != {"task", "answer"} or written["task"] != step["task"]:
        raise ValueError("not an answer to this step")
    answer = check_content(step["task"], written["answer"], step["offered"], triage.read_paths(ROOT, step["commit"]))
    if answer != written["answer"]:
        raise ValueError("the answer holds more than it may")
    return answer


def read_reason(folder):
    try:
        reason = load_json((folder / "failure.json").read_bytes())["reason"]
    except (OSError, KeyError, TypeError, ValueError):
        return "other"
    return reason if reason in REASONS else "other"


def build_report(folder, step):
    repo = os.environ["GITHUB_REPOSITORY"]
    if not (folder / "answer.json").exists():
        return None, read_reason(folder)
    try:
        answer = read_answer(folder / "answer.json", step)
        text = triage.render(answer, step, repo, triage.count_all_lines(answer, ROOT, step["commit"]))
        if len(text.encode()) > MAX_COMMENT:
            raise ValueError("the report is too long for a comment")
        if leaks(text):
            raise ValueError("the report holds something that looks like a credential")
    except (OSError, ValueError, RecursionError):
        return None, "unusable_answer"
    return (answer, text), None


def choose_label(answer, labels):
    if {label["name"].casefold() for label in labels} & set(triage.LABELS.values()):
        return None
    return triage.LABELS.get(answer.get("kind"))


def add_label(number, label):
    added = write("POST", f"{issue_path(number)}/labels", {"labels": [label]})
    if type(added) is not list or not any(type(item) is dict and item.get("name") == label for item in added):
        raise Unavailable


def publish(step, answer, text):
    number = step["item"]
    try:
        labels = load_json(read(issue_path(number)))["labels"]
        if has_no_bots(labels):
            return True, LEFT_ALONE
        status = read_status(number)
        write_status(number, status, text, step["command"] or status.command, "done" if answer else "failed")
    except (KeyError, TypeError, ValueError, Unavailable):
        return False, NOT_WRITTEN
    label = answer and choose_label(answer, labels)
    if label:
        try:
            add_label(number, label)
        except Unavailable:
            return False, NOT_LABELLED.format(label=label)
    return True, f"The status comment on #{number} is written{f', and the label `{label}` is added' if label else ''}."


def show(text):
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
        file.write(text + "\n\n")


def post(step_file, folder):
    step = read_step(step_file)
    found, reason = build_report(folder, step)
    run = f"https://github.com/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
    answer, text = found or (None, FAILED.format(why=WHY[reason], run=run))
    show(text)
    if step["mode"] == "on":
        done, note = publish(step, answer, text)
    else:
        done, note = True, "This was a dry run, so nothing was written to GitHub."
    show(note)
    print(note if answer else f"Claude gave no report: {reason}. {note}")
    if answer and done:
        return 0
    print("::error::There is no report, or it couldn't be written. The summary says why.")
    return 1


def main():
    parser = argparse.ArgumentParser(description="Check Claude's answer again and write it into the status comment.")
    parser.add_argument("--step", required=True, type=Path, help="step.json from pick")
    parser.add_argument("--answer", required=True, type=Path, help="the folder with answer.json or failure.json")
    args = parser.parse_args()
    try:
        return post(args.step, args.answer)
    except Refused as reason:
        text = str(reason)
    except (Exception, SystemExit) as error:
        place = traceback.extract_tb(error.__traceback__)[-1]
        text = (
            f"The code that writes the report stopped with an error: {type(error).__name__} at {Path(place.filename).name}:{place.lineno}."
        )
    print(f"::error::{text}")
    show(f"## Upkeep: no report\n\n{text}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
