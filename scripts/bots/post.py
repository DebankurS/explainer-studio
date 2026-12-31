import argparse
import os
import sys
import traceback
from pathlib import Path

import check_report
import docs_check
import triage
from ask import REASONS, check_content, read_settings
from findings import MAX_COMMENT, leaks, read_output
from github_api import Unavailable, load_json, read, write
from status import Damaged, has_no_bots, issue_path, read_check_issue, read_status, write_check_issue, write_status
from steps import check_step

ROOT = Path(__file__).resolve().parents[2]
WRITERS = {triage.TASK: triage, check_report.TASK: check_report}
NEEDED = {
    triage.TASK: ("offered", "comments_left_out", "collapsed"),
    check_report.TASK: ("check", "packages"),
    docs_check.TASK: docs_check.NEEDED,
}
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
ISSUE_NOT_WRITTEN = "GitHub gave no usable answer, so the issue may still say that Claude is working."
WRONG_ISSUE = "The issue isn't the one that was opened or changed for this failure, so nothing was written to it."
DOCS_FAILED = "**The check of the documents wasn't completed.** {why}{more} [See the run]({run})"
DOCS_NEXT = " The next one makes up for it."
DOCS_LIMITS = ("dollar_limit", "turn_limit", "time_limit")
DOCS_SMALLER = (
    "**Another dry run would get the same changes,** because a dry run can't remember that this one failed. Either lower "
    "`docs_dry_run_bytes` in `scripts/bots/settings.json` and try again, or set `UPKEEP_DOCS` to `on`: a check that writes its result "
    "remembers a failure, and the next one gets half as much."
)
DOCS_LEFT_OUT = (
    "Claude got {given} of {all} changes, because a dry run gets at most {most} bytes of them. Left out: {left}. "
    "Only the names of the files: {names_only}."
)
DOCS_DAMAGED = "The first line of the issue about the documents can't be read any more, so nothing was written."
DOCS_COUNT = "New lines: {added}. Dropped by our checks: {dropped}. Without room: {left_out}."
NOT_LABELLED = "The status comment is written. GitHub didn't confirm the label `{label}`, so it may be missing."


class Refused(Exception):
    pass


def read_step(path):
    step = check_step(load_json(path.read_bytes()))
    if (
        step["task"] not in NEEDED
        or (step["item"] is None and step["task"] != docs_check.TASK)
        or any(name not in step for name in NEEDED[step["task"]])
    ):
        raise Refused("This step has no report to write.")
    return step


def read_offered(step):
    if step["task"] == triage.TASK:
        return step["offered"]
    return [package["name"] for package in step.get("packages") or ()]


def read_answer(path, step):
    written = load_json(read_output(path))
    if type(written) is not dict or set(written) != {"task", "answer"} or written["task"] != step["task"]:
        raise ValueError("not an answer to this step")
    answer = check_content(step["task"], written["answer"], read_offered(step), triage.read_paths(ROOT, step["commit"]))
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
        text = WRITERS[step["task"]].render(answer, step, repo, triage.count_all_lines(answer, ROOT, step["commit"]))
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


def publish_check(step, number, answer, text):
    try:
        issue = read_check_issue(number)
        if issue is None or issue.marker is None or (issue.marker["check"], issue.marker["run"]) != (step["check"], step["item"]):
            return False, WRONG_ISSUE
        if issue.left_alone:
            return True, LEFT_ALONE
        write_check_issue(issue, step, "done" if answer else "failed", text)
    except Unavailable:
        return False, ISSUE_NOT_WRITTEN
    return True, f"Issue #{number} is written."


def read_lines(folder, step):
    if not (folder / "answer.json").exists():
        return None, read_reason(folder)
    try:
        return read_answer(folder / "answer.json", step)["lines"], None
    except (OSError, ValueError, RecursionError):
        return None, "unusable_answer"


def count_docs(count):
    return DOCS_COUNT.format(**{name: count[name] for name in ("added", "dropped", "left_out")})


def publish_docs(step, number, items, reason):
    try:
        done, count, reason = docs_check.record(step, number, items, reason)
    except Damaged:
        return False, reason, DOCS_DAMAGED
    except Unavailable:
        return False, reason, ISSUE_NOT_WRITTEN
    if done == "left_alone":
        return True, reason, LEFT_ALONE
    return True, reason, f"Issue #{number} is written.{'' if reason else f' {count_docs(count)}'}"


def show_docs_limit(step, reason):
    if step["given"] < step["all"] or step["names_only"]:
        most, left = read_settings()["limits"]["docs_dry_run_bytes"], step["all"] - step["given"]
        show(DOCS_LEFT_OUT.format(given=step["given"], all=step["all"], most=most, left=left, names_only=step["names_only"]))
    if reason in DOCS_LIMITS:
        show(DOCS_SMALLER)


def post_docs(step, folder, issue, run):
    items, reason = read_lines(folder, step)
    done, note, text = True, "This was a dry run, so nothing was written to GitHub.", None
    if step["mode"] == "on":
        done, reason, note = publish_docs(step, issue, items, reason) if issue else (False, reason, WRONG_ISSUE)
    elif items is not None:
        try:
            text, count = docs_check.preview(items, step["commit"], step["until"])
            note = f"{note} {count_docs(count)}"
        except ValueError:
            reason = "unusable_answer"
    if reason:
        show(DOCS_FAILED.format(why=WHY[reason], more=DOCS_NEXT if step["mode"] == "on" else "", run=run))
    else:
        show("## The documents are checked" if done else "## The result of the check wasn't written")
    show(note)
    if step["mode"] == "dry-run":
        show_docs_limit(step, reason)
    if text and not reason:
        show(f"**An issue would say this:**\n\n{text}")
    print(f"Claude gave no usable answer: {reason}. {note}" if reason else note)
    if done and not reason:
        return 0
    print("::error::The check wasn't completed, or its result couldn't be written. The summary says why.")
    return 1


def show(text):
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
        file.write(text + "\n\n")


def post(step_file, folder, issue):
    step = read_step(step_file)
    run = f"https://github.com/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
    if step["task"] == docs_check.TASK:
        return post_docs(step, folder, issue, run)
    found, reason = build_report(folder, step)
    about_check = step["task"] == check_report.TASK
    if found:
        answer, text = found
    elif about_check:
        answer, text = None, check_report.render_failed(step, os.environ["GITHUB_REPOSITORY"], WHY[reason], run)
    else:
        answer, text = None, FAILED.format(why=WHY[reason], run=run)
    show(text)
    if step["mode"] == "on" and about_check:
        done, note = publish_check(step, issue, answer, text) if issue else (False, WRONG_ISSUE)
    elif step["mode"] == "on":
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
    parser = argparse.ArgumentParser(description="Check Claude's answer again and write it into the status comment or the issue.")
    parser.add_argument("--step", required=True, type=Path, help="step.json from pick")
    parser.add_argument("--answer", required=True, type=Path, help="the folder with answer.json or failure.json")
    parser.add_argument("--issue", type=lambda text: int(text) if text else None, help="the issue that claim opened or changed")
    args = parser.parse_args()
    try:
        return post(args.step, args.answer, args.issue)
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
