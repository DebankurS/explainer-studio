import argparse
import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import docs_issue
from ask import check_shape, read_schema, read_settings
from docs_issue import checksum, read_documents, visible
from findings import read_output
from github_api import load_json
from inputs import COMMIT, as_text, changed_files, git, inside
from limits import DOCS_CHECK, PAUSES_ALL
from status import DOCS, VERSION
from triage import count_lines, read_paths

TASK = DOCS_CHECK
NEEDED = ("from", "until", "document", "amount", "half", "left_over", "given", "all", "names_only")
START_HOUR = 17
MOST_BYTES = 400_000
LEAST_BYTES = 25_000
MOST_NAMES = 1000
NOT_COVERED = ("tests", ".github/workflows", "scripts/review")
LOCK_FILE = re.compile(r"(?:.*/)?(?:[^/]*\.lock|package-lock\.json)", re.DOTALL)
DOCUMENTS = re.compile(r"[^/]+\.md|docs/(?:agents/)?[^/]+\.md|skills/[^/]+/SKILL\.md|voice_kit/README\.md")
NO_DOCUMENTS = ("CHANGELOG.md", "CLAUDE.md")
DIFF = ["diff-tree", "-r", "-p", "-M", "--ignore-submodules=none", "--submodule=short", "--no-ext-diff", "--no-textconv", "--no-color"]
TABLE_START = re.compile(r"<!-- commands: (.+) \(written by scripts/dev\.py docs\) -->")
TABLE_END = "<!-- end of commands: {} -->"
REPO = "DebankurS/explainer-studio"


@dataclass(frozen=True)
class Merge:
    commit: str
    parent: str
    names: tuple
    paths: tuple


@dataclass(frozen=True)
class Share:
    merges: tuple
    diffs: tuple
    size: int
    is_all: bool

    @property
    def half(self):
        return self.size // 2 if len(self.merges) > 1 else 0


def is_complete(step):
    return all(name in step for name in NEEDED)


def bigger(amount):
    return min(MOST_BYTES, max(2 * amount, LEAST_BYTES))


def is_covered(path):
    return not inside(path, NOT_COVERED) and not LOCK_FILE.fullmatch(path)


def list_documents(paths):
    return sorted(path for path in paths if DOCUMENTS.fullmatch(path) and path not in NO_DOCUMENTS)


def choose_document(documents, wanted):
    return next((name for name in documents if wanted is None or name >= wanted), documents[0])


def document_after(documents, name):
    return next((other for other in documents if other > name), documents[0])


def is_part_of(commit, head):
    try:
        git(docs_issue.ROOT, "merge-base", "--is-ancestor", commit, head)
    except SystemExit:
        return False
    return True


def find_merges(start, head):
    rows = git(docs_issue.ROOT, "rev-list", "--first-parent", "--reverse", "--parents", f"{start}..{head}").decode().splitlines()
    for row in rows:
        commit, parent, *_ = row.split()
        files = [(name, path) for name, path, _ in changed_files(docs_issue.ROOT, parent, commit) if is_covered(path)]
        if files:
            yield Merge(commit, parent, *zip(*files, strict=True))


def read_diff(merge, most):
    if sum(len(name) + 1 for name in merge.names) > most:
        return None
    text = as_text(git(docs_issue.ROOT, *DIFF, merge.parent, merge.commit, "--", *merge.names))
    return text if len(text.encode()) <= most else None


def take(merges, amount, most=None):
    most = MOST_BYTES if most is None else most
    diffs, size = [], 0
    for merge in merges:
        diff = read_diff(merge, most) if amount else None
        more = len(diff.encode()) if diff is not None else sum(len(name) + 1 for name in merge.names[:MOST_NAMES])
        if diffs and size + more > amount:
            break
        diffs.append(diff)
        size += more
        if not amount:
            break
    return Share(tuple(merges[: len(diffs)]), tuple(diffs), size, len(diffs) == len(merges))


def build_files(share, document, documents, lines):
    changes, files = [], {}
    for number, (merge, diff) in enumerate(zip(share.merges, share.diffs, strict=True), 1):
        name = f"change-{number:03}.json"
        about = {"commit": merge.commit, "files": list(merge.paths[:MOST_NAMES]), "files_not_named": len(merge.paths[MOST_NAMES:])}
        changes.append(about | {"diff": name if diff is not None else None})
        if diff is not None:
            files[name] = {"commit": merge.commit, "diff": diff.split("\n")}
    listed = [{"document": line.document, "line": line.number, "old": line.old, "new": line.new} for line in lines]
    check = {"read_in_full": document, "documents": documents, "changes": changes}
    return {"check.json": check, "open-lines.json": listed} | files


def build(start, head, merges, amount, wanted, lines=(), most=None):
    share = take(merges, amount, most)
    documents = list_documents(read_paths(docs_issue.ROOT, head))
    document = choose_document(documents, wanted)
    until = head if share.is_all else share.merges[-1].commit
    facts = {"from": start, "until": until, "document": document, "amount": amount, "half": share.half, "left_over": not share.is_all}
    facts |= {"given": len(share.merges), "all": len(merges), "names_only": share.diffs.count(None)}
    return build_files(share, document, documents, lines), facts


def is_due(context, marker):
    today = context.now.strftime("%Y-%m-%d")
    steps = [run.step for run in context.history.runs if run.claude and run.step is not None and f"{run.created:%Y-%m-%d}" == today]
    started = sum(step["task"] == TASK and step["mode"] == "on" for step in steps)
    if marker and (marker["started"] or "").startswith(today):
        started = max(started, 1)
    more = marker is not None and marker["result"] == "done" and marker.get("left_over", False)
    most = context.history.limits["docs_checks_per_day_with_merges_left" if more else "docs_checks_per_day"]
    return context.now.hour >= START_HOUR and started < most


def find(context, issue, by_hand=False):
    marker = issue.marker if issue else None
    if not by_hand and not is_due(context, marker):
        return
    start = marker["checked"] if marker else read_settings()["docs_from"]
    step = {"task": TASK, "bot": "docs", "cause": "manual" if by_hand else "automatic", "reason": "docs_due", "claude": True}
    step |= {"item": issue.number if issue else None, "state": f"{context.now:%Y-%m-%d}/{start}"}
    if start is None:
        yield step | {"blocked": "no_docs_start"}
        return
    if not is_part_of(start, context.commit):
        yield step | {"blocked": "docs_start_unknown"}
        return
    merges = list(find_merges(start, context.commit))
    if not merges:
        if by_hand:
            yield step | {"blocked": "nothing_to_do"}
        return
    if issue and (issue.left_alone or marker["result"] == "full"):
        yield step | {"blocked": "no_bots" if issue.left_alone else "docs_full"}
        return
    most = context.history.limits["docs_dry_run_bytes"] if context.modes["docs"] == "dry-run" else MOST_BYTES
    amount = min(docs_issue.amount_left(marker), most) if marker else most
    lines = docs_issue.refresh(issue.lines, context.commit) if issue else []
    wanted = marker["next_document"] if marker else None
    shown = [line for line in lines if line.is_intact and not line.ticked]
    files, facts = build(start, context.commit, merges, amount, wanted, shown, most)
    yield step | {"state": f"{step['state']}/{amount}", "data": lambda: files, "extra": facts}


def find_waiting(now, days, branch):
    issue = docs_issue.find()
    start = issue.marker["checked"] if issue else read_settings()["docs_from"]
    head = git(docs_issue.ROOT, "rev-parse", "--verify", f"{branch}^{{commit}}").decode().strip()
    if start is None or not is_part_of(start, head):
        raise ValueError("the first commit to check isn't on main")
    oldest = next(find_merges(start, head), None)
    if oldest is None:
        return None
    seconds = int(git(docs_issue.ROOT, "show", "--no-patch", "--format=%ct", oldest.commit))
    merged = datetime.fromtimestamp(seconds, UTC)
    return merged if (now - merged).days >= days else None


def generated_lines(lines):
    found, end = set(), None
    for number, line in enumerate(lines, 1):
        start = TABLE_START.fullmatch(line.strip())
        if start and end is None:
            end = TABLE_END.format(start[1])
        if end is not None:
            found.add(number)
        if line.strip() == end:
            end = None
    return found


def is_generated(item, lines):
    old = checksum(visible(item["old"]))
    numbers = [number for number, line in enumerate(lines, 1) if checksum(line) == old]
    nearest = min(numbers, key=lambda number: (abs(number - item["line"]), number), default=None)
    return nearest in generated_lines(lines)


def keep(items, commit):
    paths = read_paths(docs_issue.ROOT, commit)
    documents = list_documents(paths)
    texts = read_documents({item["document"] for item in items if item["document"] in documents}, commit)
    kept = []
    for item in items:
        place = item["evidence"]
        if item["document"] not in documents or place["path"] not in paths:
            continue
        if place["line"] <= count_lines(docs_issue.ROOT, commit, place["path"]) and not is_generated(item, texts[item["document"]]):
            kept.append(item)
    return kept


def right_now():
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def preview(items, commit, until):
    marker = {"version": VERSION, "kind": DOCS, "command": None, "result": "done", "checked": until, "started": None}
    marker |= {"amount": 0, "next_document": None}
    kept = keep(items, commit)
    lines, left_out, dropped = docs_issue.add(marker, [], kept, right_now(), commit)
    text = docs_issue.render(marker, lines, commit).split("\n", 1)[1]
    return text, Counter(added=len(lines), left_out=left_out, dropped=dropped + len(items) - len(kept))


def record(step, number, items, reason):
    commit = step["commit"]
    after = document_after(list_documents(read_paths(docs_issue.ROOT, commit)), step["document"])
    if items is not None:
        kept = keep(items, commit)
        fields = {"checked": step["until"], "amount": bigger(step["amount"]), "next_document": after, "left_over": step["left_over"]}
        try:
            done, count = docs_issue.finish(number, commit, right_now(), "done", kept, **fields)
            return done, count + Counter(dropped=len(items) - len(kept)), None
        except docs_issue.Unfit:
            reason = "unusable_answer"
    fields = {"amount": step["amount"] if reason in PAUSES_ALL else step["half"]}
    if reason not in PAUSES_ALL and not step["amount"]:
        fields["next_document"] = after
    return docs_issue.finish(number, commit, right_now(), "failed", **fields)[0], Counter(), reason


def full_commit(text):
    if not COMMIT.fullmatch(text):
        raise argparse.ArgumentTypeError("not a full commit SHA")
    return text


def write_data(args):
    if not is_part_of(args.start, args.until):
        raise SystemExit("--from isn't part of the history of --until")
    merges = list(find_merges(args.start, args.until))
    if not merges:
        raise SystemExit("nothing that the check covers changed between these commits")
    files, facts = build(args.start, args.until, merges, MOST_BYTES, args.document)
    if args.document not in (None, facts["document"]):
        raise SystemExit("--document isn't one of the documents at --until")
    args.data.mkdir(parents=True)
    for name, content in files.items():
        (args.data / name).write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")
    left = f" Only the changes up to {facts['until']} fit." if facts["left_over"] else ""
    print(f"{len(files)} files in {args.data}, with {len(files['check.json']['changes'])} of {len(merges)} changes.{left}")


def show_answer(args):
    os.environ.setdefault("GITHUB_REPOSITORY", REPO)
    answer = load_json(read_output(args.answer / "answer.json"))["answer"]
    check_shape(answer, read_schema(TASK))
    text, count = preview(answer["lines"], args.until, args.until)
    print(text)
    print(f"{count['added']} lines, {count['dropped']} dropped by our checks, {count['left_out']} without room")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Try the check of the documents on this computer. Nothing is written to GitHub.")
    tasks = parser.add_subparsers(required=True)
    data = tasks.add_parser("data", help="write the files that Claude gets for the changes between two commits")
    data.add_argument("--from", dest="start", required=True, type=full_commit, help="the commit before the first change")
    data.add_argument("--until", required=True, type=full_commit, help="the last change; its documents are checked")
    data.add_argument("--data", required=True, type=Path, help="a new folder for the files")
    data.add_argument("--document", type=lambda text: str(PurePosixPath(text)), help="the document to read in full")
    data.set_defaults(run=write_data)
    show = tasks.add_parser("show", help="show what the issue would say about an answer")
    show.add_argument("--until", required=True, type=full_commit, help="the same commit as before")
    show.add_argument("--answer", required=True, type=Path, help="the folder with answer.json")
    show.set_defaults(run=show_answer)
    args = parser.parse_args(argv)
    try:
        args.run(args)
    except FileExistsError:
        raise SystemExit("the folder for the files already exists") from None
    except (OSError, ValueError) as error:
        raise SystemExit(f"stopped: {type(error).__name__}") from None
    return 0


if __name__ == "__main__":
    sys.exit(main())
