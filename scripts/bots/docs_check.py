import argparse
import json
import os
import re
import sys
import traceback
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ask import REASONS, check_shape, read_schema, read_settings
from findings import MAX_COMMENT, escape, leaks, link, plain, read_output
from github_api import Unavailable, load_json, read, write
from inputs import COMMIT, IMAGE_OR_FONT, MAX_DIFF_BYTES, as_text, changed_files, git, inside
from issues import LINE_BREAK, clean
from limits import WINDOW, read_time
from look_first import code_lines, needs_a_look, our_files
from status import GITHUB_ACTIONS, issue_path
from triage import count_lines, read_paths

ROOT = Path(__file__).resolve().parents[2]
TASK = "docs"
MARKER = "<!-- docs-check -->"
STARTED = "docs-task"
REVIEW = ("pull_request_target", ".github/workflows/pr-review.yml")
PAGE = 100
MOST_LOOKUPS = 10
NOT_COVERED = ("tests", "scripts/review")
LOCK_FILE = re.compile(r"(?:.*/)?(?:[^/]*\.lock|package-lock\.json)", re.DOTALL)
DOCUMENTS = re.compile(r"[^/]+\.md|docs/(?:agents/)?[^/]+\.md|skills/[^/]+/SKILL\.md|voice_kit/README\.md")
NO_DOCUMENTS = ("CHANGELOG.md", "CLAUDE.md")
FOR_AGENTS = ("agents.md", "docs/agents", "skills")
DIFF = ["diff-tree", "-r", "-p", "-M", "--ignore-submodules=none", "--submodule=short", "--no-ext-diff", "--no-textconv", "--no-color"]
WITH_TABLES = "README.md"
TABLES = tuple(
    (f"<!-- commands: {name} (written by scripts/dev.py docs) -->", f"<!-- end of commands: {name} -->") for name in ("videos", "voice")
)
MOST_WHY = 300
LOOK_FIRST = "**New link or command: check it first.**"
NOT_CHECKED = {
    "count_failed": "The checks of the last 24 hours couldn't be counted, so none started.",
    "too_large": "The change is too large. Split it into smaller pull requests.",
    "stopped": "The job that prepares the check didn't finish.",
    "sign_in": "Claude couldn't sign in. The token may need to be renewed.",
    "plan_used_up": "The Claude plan is used up for now.",
    "dollar_limit": "Claude reached the cost limit for one check.",
    "turn_limit": "Claude reached the limit of steps for one check.",
    "time_limit": "Claude took too long.",
    "unusable_answer": "Claude's answer didn't pass our checks, so it isn't shown.",
    "other": "Something else went wrong.",
}
FITS = "## No line found that this change makes wrong\n\nClaude found no line that this pull request makes wrong."
ALL_DROPPED = (
    "## No line that can be shown\n\nClaude named lines that no longer fit, but none of them passed our checks, for example because the "
    "old text isn't in the document. So this doesn't say that the documents fit this change. Look at them yourself."
)
DROPPED = "**Lines that Claude named but that didn't pass our checks:** {count}. They aren't shown."
NOTHING = (
    "## No document has to be checked\n\nThis pull request changes only tests, lock files, images, fonts or `scripts/review/`, "
    "so Claude wasn't asked."
)
LIMIT = (
    "## The documents weren't checked\n\nAt most {most} checks start in 24 hours. That many have, or there is too much to count. That isn't the fault of this "
    "pull request, so the check isn't red. Compare the documents with the change yourself, or run the job `docs_prepare` again later."
)
FAILED = "## The documents weren't checked\n\n{why} [See the run]({run}). To try again, run the job `docs_prepare` again."
STALE = (
    "## Lines that no longer fit: {count}\n\nClaude compared the documents with this pull request and can be wrong, so look at each "
    "line yourself. No file was changed, and this check doesn't block the merge."
)
GROUPS = (
    (True, "Documents for agents", "Agents follow these word by word, so the check is red while a line is listed here."),
    (False, "Other documents", "These don't make the check red."),
)


class Outdated(Exception):
    pass


class TooMany(Exception):
    pass


def is_for_agents(path):
    return inside(path, FOR_AGENTS)


@dataclass(frozen=True)
class Line:
    document: str
    number: int
    old: str
    new: str
    why: str
    path: str
    line: int
    look_first: bool

    @property
    def is_for_agents(self):
        return is_for_agents(self.document)


def is_covered(path):
    return not (inside(path, NOT_COVERED) or LOCK_FILE.fullmatch(path) or path.casefold().endswith(tuple(IMAGE_OR_FONT)))


def list_documents(paths):
    return sorted(path for path in paths if DOCUMENTS.fullmatch(path) and path not in NO_DOCUMENTS)


def build_files(start, head):
    files = [(name, path) for name, path, _ in changed_files(ROOT, start, head) if is_covered(path)]
    if not files:
        return None
    diff = as_text(git(ROOT, *DIFF, start, head, "--", *(name for name, _ in files)))
    if len(diff.encode()) > MAX_DIFF_BYTES:
        raise ValueError("the change is too large")
    documents = list_documents(read_paths(ROOT, head))
    return {
        "check.json": {
            "documents_for_agents": [path for path in documents if is_for_agents(path)],
            "other_documents": [path for path in documents if not is_for_agents(path)],
            "files": [path for _, path in files],
        },
        "change.json": {"diff": diff.split("\n")},
    }


def read_page(path, key=None, **query):
    try:
        found = load_json(read(f"repos/{os.environ['GITHUB_REPOSITORY']}/{path}", per_page=PAGE, **query))
        found = found[key] if key else found
    except (KeyError, TypeError, ValueError):
        raise Unavailable from None
    if type(found) is not list:
        raise Unavailable
    return found


def read_run(number):
    return load_json(read(f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{number}"))


def count_checks(now, most, only_earlier=False):
    own, count, lookups = int(os.environ["GITHUB_RUN_ID"]), 0, 0
    try:
        started = read_page("actions/artifacts", "artifacts", name=STARTED)
        recent = [item for item in started if read_time(item["created_at"]) >= now - WINDOW]
        if len(recent) >= PAGE:
            raise TooMany
        if not recent:
            return 0
        runs = {run["id"]: run for run in read_page("actions/workflows/pr-review.yml/runs", "workflow_runs", event=REVIEW[0])}
        mine = [item["id"] for item in recent if item["workflow_run"]["id"] == own]
        if only_earlier and mine:
            recent = [item for item in recent if item["id"] <= max(mine)]
        for item in recent:
            number = item["workflow_run"]["id"]
            if number not in runs:
                lookups += 1
                if lookups > MOST_LOOKUPS:
                    raise TooMany
                runs[number] = read_run(number)
            if (runs[number]["event"], runs[number]["path"]) == REVIEW:
                count += runs[number]["run_attempt"] - (number == own)
            if count >= most:
                break
    except (KeyError, TypeError, ValueError):
        raise Unavailable from None
    return count


def count_state(now, only_earlier=False):
    most = read_settings()["limits"]["docs_checks_per_day"]
    try:
        count = count_checks(now, most, only_earlier)
    except TooMany:
        print("There is too much to count, so this check counts as over the limit")
        return "limit"
    except Unavailable:
        return "count_failed"
    print(f"At least {count} of {most} checks in the last 24 hours, without this one")
    return "limit" if count >= most else "check"


def choose_state(start, head, fits, now):
    try:
        files = build_files(start, head) if fits else None
    except ValueError:
        fits = False
    if not fits:
        return "too_large", None
    if files is None:
        return "nothing", None
    state = count_state(now)
    return state, files if state == "check" else None


def write_files(folder, files):
    folder.mkdir(parents=True)
    for name, content in files.items():
        (folder / name).write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")


def prepare(args):
    state, files = choose_state(args.start, args.head, args.fits == "true", datetime.now(UTC))
    if files:
        write_files(args.out, files)
    return hand_over(state)


def confirm(args):
    return hand_over(count_state(datetime.now(UTC), only_earlier=True))


def hand_over(state):
    print(f"Result: {state}")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
        file.write(f"state={state}\n")
    return 0


def visible(text):
    return clean(LINE_BREAK.sub("", text))


def holds_credential(text):
    return any(map(leaks, {text, visible(text), plain(text)}))


def generated_lines(name, lines):
    found = set()
    for start, end in TABLES if name == WITH_TABLES else ():
        if lines.count(start) == lines.count(end) == 1:
            found |= set(range(lines.index(start) + 1, lines.index(end) + 2))
    return found


def read_document(name, commit):
    return [visible(line) for line in git(ROOT, "cat-file", "blob", f"{commit}:{name}").decode(errors="replace").split("\n")]


def check_line(item, documents, paths, commit):
    place, old, new = item["evidence"], visible(item["old"]), visible(item["new"])
    if item["document"] not in documents or "\n" in item["old"] + item["new"] or not old.strip() or old == new:
        return None
    if place["path"] not in paths or place["line"] > count_lines(ROOT, commit, place["path"]):
        return None
    text = read_document(item["document"], commit)
    numbers = [number for number, line in enumerate(text, 1) if line == old]
    nearest = min(numbers, key=lambda number: (abs(number - item["line"]), number), default=None)
    if nearest is None or nearest in generated_lines(item["document"], text):
        return None
    look_first = needs_a_look(old, new, visible(item["why"]), our_files(paths), nearest in code_lines(text))
    return Line(item["document"], nearest, old, new, item["why"], place["path"], place["line"], look_first)


def check_lines(answer, commit):
    check_shape(answer, read_schema(TASK))
    paths = read_paths(ROOT, commit)
    documents = list_documents(paths)
    checked = [check_line(item, documents, paths, commit) for item in answer["lines"]]
    found = {}
    for line in filter(None, checked):
        found.setdefault((line.document, line.number), line)
    return sorted(found.values(), key=lambda line: not line.is_for_agents), checked.count(None)


def show_block(label, text):
    fence = "`" * max(3, 1 + max(map(len, re.findall("`+", text)), default=0))
    return [label, fence, text, fence]


def show_line(line, place):
    rows = [LOOK_FIRST] if line.look_first else []
    rows += [f"**Why:** {escape(line.why, MOST_WHY)} **In the code:** {link(place, line.path, line.line)}", *show_block("Now:", line.old)]
    rows += show_block("Proposed:", line.new) if line.new.strip() else ["Proposed: delete this line."]
    return "\n".join([f"- **{link(place, line.document, line.number)}**", *(f"  {row}" for row in rows)])


def render_lines(lines, place):
    parts, left, room = [STALE.format(count=len(lines))], len(lines), MAX_COMMENT - 2_000
    for for_agents, title, note in GROUPS:
        group = [line for line in lines if line.is_for_agents == for_agents]
        shown = []
        for text in (show_line(line, place) for line in group):
            room -= len(text.encode())
            if room < 0:
                break
            shown.append(text)
        left -= len(shown)
        if group:
            parts.append("\n\n".join([f"### {title}", note, *shown]))
    if left:
        parts.append(f"{left} more aren't shown, because GitHub limits the length of a comment.")
    return "\n\n".join(parts)


def read_reason(folder):
    try:
        reason = load_json((folder / "failure.json").read_bytes())["reason"]
    except (OSError, KeyError, TypeError, ValueError):
        return "other"
    return reason if reason in REASONS else "other"


def read_lines(folder, commit):
    if not (folder / "answer.json").exists():
        return [], 0, read_reason(folder)
    try:
        written = load_json(read_output(folder / "answer.json"))
        if type(written) is not dict or set(written) != {"task", "answer"} or written["task"] != TASK:
            raise ValueError("not an answer to this task")
        return *check_lines(written["answer"], commit), None
    except (OSError, ValueError, RecursionError):
        return [], 0, "unusable_answer"


@dataclass(frozen=True)
class Result:
    text: str
    is_red: bool = False
    is_news: bool = True


def build_result(state, folder, place, run):
    if state == "nothing":
        return Result(NOTHING, is_news=False)
    if state == "limit":
        return Result(LIMIT.format(most=read_settings()["limits"]["docs_checks_per_day"]))
    if state == "check":
        lines, dropped, reason = read_lines(folder, place["head"])
    else:
        lines, dropped, reason = [], 0, state if state in NOT_CHECKED else "stopped"
    if not (lines or dropped or reason):
        return Result(FITS, is_news=False)
    text = render_lines(lines, place) if lines else ALL_DROPPED
    if dropped:
        text = f"{text}\n\n{DROPPED.format(count=dropped)}"
    if holds_credential(text):
        reason = "unusable_answer"
    if reason:
        return Result(FAILED.format(why=NOT_CHECKED[reason], run=run), is_red=True)
    return Result(text, is_red=any(line.is_for_agents for line in lines))


def find_comment(number):
    page = 0
    try:
        while True:
            page += 1
            comments = read_page(f"issues/{number}/comments", page=page)
            for comment in comments:
                by_us = comment["user"] is not None and comment["user"]["id"] == GITHUB_ACTIONS
                if by_us and comment["body"].startswith(MARKER):
                    return comment["id"]
            if len(comments) < PAGE:
                return None
    except (AttributeError, KeyError, TypeError):
        raise Unavailable from None


def is_newest(number, head):
    try:
        return load_json(read(f"repos/{os.environ['GITHUB_REPOSITORY']}/pulls/{number}"))["head"]["sha"] == head
    except (KeyError, TypeError, ValueError):
        raise Unavailable from None


def publish(number, head, text, is_news):
    if not is_newest(number, head):
        raise Outdated
    old = find_comment(number)
    if old:
        write("PATCH", f"repos/{os.environ['GITHUB_REPOSITORY']}/issues/comments/{old}", {"body": text})
    elif is_news:
        write("POST", f"{issue_path(number)}/comments", {"body": text})


def post(args):
    repo = os.environ["GITHUB_REPOSITORY"]
    run = f"https://github.com/{repo}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
    result = build_result(args.state, args.answer, {"repo": repo, "head": args.head}, run)
    text = f"{result.text}\n\nThis is about commit `{args.head[:7]}`.\n"
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
        file.write(text)
    try:
        publish(args.number, args.head, f"{MARKER}\n{text}", result.is_news)
    except Outdated:
        print("::error::The pull request has a newer commit, so this result isn't posted.")
        return 1
    except Unavailable:
        print("::error::GitHub gave no usable answer, so the comment may be missing or old. The summary has the result.")
        return 1
    if result.is_red:
        print("::error::A document for agents no longer fits, or the documents weren't checked. The comment and the summary say more.")
    return int(result.is_red)


def full_commit(text):
    if not COMMIT.fullmatch(text):
        raise argparse.ArgumentTypeError("not a full commit SHA")
    return text


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check the documents in a pull request.")
    tasks = parser.add_subparsers(required=True)
    first = tasks.add_parser("prepare", help="decide whether Claude is asked, and write the files that Claude gets")
    first.add_argument("--start", required=True, type=full_commit, help="the commit before the change")
    first.add_argument("--fits", required=True, help="true if the change is small enough for the review")
    first.add_argument("--out", required=True, type=Path, help="a new folder for the files")
    first.set_defaults(run=prepare)
    last = tasks.add_parser("post", help="check Claude's answer again and write the comment")
    last.add_argument("--state", required=True, help="what prepare decided; empty if it didn't finish")
    last.add_argument("--number", required=True, type=int, help="the pull request")
    last.add_argument("--answer", required=True, type=Path, help="the folder with answer.json or failure.json")
    last.set_defaults(run=post)
    again = tasks.add_parser("confirm", help="count again once this check is recorded, in case others started at the same moment")
    again.set_defaults(run=confirm)
    for task in (first, last):
        task.add_argument("--head", required=True, type=full_commit, help="the newest commit of the pull request")
    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except (Exception, SystemExit) as error:
        place = traceback.extract_tb(error.__traceback__)[-1]
        print(f"::error::The check stopped with an error: {type(error).__name__} at {Path(place.filename).name}:{place.lineno}.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
