import hashlib
import os
import re
from collections import Counter
from dataclasses import dataclass, replace
from datetime import timedelta
from pathlib import Path

from check_report import CHECKS
from findings import escape, leaks, link, plain
from github_api import Unavailable, load_json, read, read_list, write
from inputs import git
from issues import LINE_BREAK, clean
from status import DOCS, DOCUMENT, GITHUB_ACTIONS, PLACE, VERSION, Damaged, has_no_bots, issue_path, read_marker, write_marker
from steps import fits, is_number
from triage import read_paths

ROOT = Path(__file__).resolve().parents[2]
UPDATE = "docs-update"
REMIND = "docs-remind"
REMIND_DAYS = 7
TITLE = "Documents that no longer match the code"
LABELS = ["documentation"]
MAY_CHANGE = ("README.md", "docs/STYLES.md", "docs/TECH_NOTES.md")
MOST_OPEN = 30
MOST_TEXT = 60_000
MOST_LINE = 3_000
MOST_WHY = 300
ITEM = re.compile(rf"- \[([ xX])\] \*\*\[({PLACE.pattern})\]\(.*", re.ASCII)
FENCE = re.compile(r"`{3,}")
CODE_BLOCK = re.compile(r"[\s>]*(?:[-*+]\s+|\d+[.)]\s+)?(`{3,}|~{3,})(.*)", re.DOTALL)
INDENTED = re.compile(r"(?:> ?)*(?: {4}| {0,3}\t)(?!\s*(?:[-*+]|\d+[.)])\s)")
NOW, PROPOSED = "Now:", "Proposed:"
CHANGED = "**This text was changed by hand, so the bots don't use it.** Compare the document with the code yourself."
LOOK_FIRST = "**New link or command: check it first.**"
LINKS = (
    re.compile(r"(?:(?<![\w+.-])[\w+.-]+://|www\.|mailto:)[^\s<>\"'`)\]]+", re.IGNORECASE),
    re.compile(r"\]\s*\(\s*([^\s)]*)"),
    re.compile(r"\]\s*\[([^\]]*)\]"),
    re.compile(r"^\s*\[[^\]]+\]:\s*(\S+)"),
    re.compile(r"\b(?:href|src)\s*=\s*([^\s>]+)", re.IGNORECASE),
    re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+\.[\w.-]+"),
)
COMMANDS = (
    re.compile(r"(?<!\w)--?[A-Za-z][\w-]*"),
    re.compile(r"\$\([^)]*\)?"),
    re.compile(r"(?<![\w./-])(?:bash|brew|claude|curl|explainer|gh|git|node|npm|npx|pip3?|python3?|sh|sudo|uv|uvx|wget)\s+[^\s.,;:]+"),
)
INTRO = (
    "**These lines of the documents on `main` may no longer fit the code.** Claude found them and can be wrong, "
    "so compare each one yourself. No document changes because of this issue alone.\n\n"
    "- **To accept a line,** correct it in the document. Once that is merged, the bots take it off this list.\n"
    "- **If a line is fine as it is,** tick it. It isn't listed again until its text changes.\n"
    "- **The bots close this issue** when no line is left, and open it again when there is something new or a line is still open. "
    "The label `no-bots` keeps them away.\n"
    "- **Change nothing here except the ticks.** The bots write this text again and again."
)
STATES = {
    "started": "**Claude is checking the documents now.** If this text stays, the run was stopped.",
    "done": "**The last check was complete.**",
    "failed": "**The last check wasn't completed.**",
    "room": "**There is room again.** The next check looks for what was left out.",
    "full": "**This list is full, correct some lines first.** Until then, no new check starts.",
}
FULL_OF_TICKS = (
    "**This list is full, mostly because of the lines ticked as fine.** Until there is room, no new check starts. "
    "A ticked line makes room when its text in the document changes. If that isn't enough, delete this issue: "
    "the next check then opens a new one, starts from the beginning and forgets every tick."
)
GROUPS = (
    ("Documents that a bot may change", "`/bot fix` doesn't work here yet, so correct these yourself for now."),
    ("Documents that only the maintainer may change", "Bots never change these."),
)
REOPENED = {
    "new": "**There is something new on this list,** so the issue is open again.",
    "unfinished": "**This issue was closed, but some lines are neither corrected nor ticked,** so it is open again. "
    "Tick the lines that are fine as they are.",
}

REMINDER = (
    "**Lines that have been open for more than a week: {count}.** Correct them in the documents, or tick the ones that are fine as they are. "
    "This reminder comes once a week."
)


class Unfit(ValueError):
    pass


class NotCommented(Exception):
    pass


@dataclass(frozen=True)
class Line:
    document: str
    number: int
    added: str
    old_sum: str
    new_sum: str
    ticked: bool = False
    just_ticked: bool = False
    old: str | None = None
    new: str | None = None
    reason: str | None = None
    in_code: bool = False

    @property
    def place(self):
        return f"{self.document}:{self.number}"

    @property
    def is_intact(self):
        return None not in (self.old, self.new) and (checksum(self.old), checksum(self.new)) == (self.old_sum, self.new_sum)

    def as_field(self):
        return {"place": self.place, "added": self.added, "ticked": self.ticked, "old": self.old_sum, "new": self.new_sum}


@dataclass(frozen=True)
class DocsIssue:
    number: int
    is_open: bool
    left_alone: bool
    updated: str
    marker: dict
    lines: tuple


def visible(text):
    return clean(LINE_BREAK.sub("", text))


def checksum(text):
    return hashlib.sha256(text.encode()).hexdigest()[:32]


def read_documents(names, commit):
    known = read_paths(ROOT, commit) if names else set()
    texts = {}
    for name in names:
        data = git(ROOT, "cat-file", "blob", f"{commit}:{name}") if name in known else b""
        texts[name] = [visible(line) for line in data.decode(errors="replace").split("\n")]
    return texts


def code_lines(lines):
    found, fence = set(), None
    for number, line in enumerate(lines, 1):
        mark = CODE_BLOCK.fullmatch(line)
        if fence:
            found.add(number)
            if mark and mark[1].startswith(fence) and not mark[2].strip():
                fence = None
        elif mark and not (mark[1][0] == "`" and "`" in mark[2]):
            found.add(number)
            fence = mark[1]
    return found


def refresh(lines, commit):
    texts = read_documents({line.document for line in lines}, commit)
    sums = {name: [checksum(text) for text in found] for name, found in texts.items()}
    in_code = {name: code_lines(found) for name, found in texts.items()}
    kept = []
    for line in lines:
        numbers = [number for number, found in enumerate(sums[line.document], 1) if found == line.old_sum]
        if numbers:
            number = min(numbers, key=lambda number: (abs(number - line.number), number))
            kept.append(replace(line, number=number, in_code=number in in_code[line.document]))
    return kept


def find_all(patterns, text):
    return {found.casefold() for pattern in patterns for found in pattern.findall(text)}


def code_spans(text):
    return {part.strip() for part in re.split("`+", text)[1::2]}


def needs_a_look(line):
    if line.in_code or INDENTED.match(line.old) or INDENTED.match(line.new) or len(re.findall("`+", line.new)) % 2:
        return True
    return any(find(line.new) - find(line.old) for find in (code_spans, lambda text: find_all((*LINKS, *COMMANDS), text)))


def read_block(rows, label):
    if len(rows) < 3 or rows[0] != label or not FENCE.fullmatch(rows[1]) or rows[1] not in rows[2:]:
        raise Unfit("this isn't one of our code blocks")
    end = rows.index(rows[1], 2)
    return "\n".join(rows[2:end]), rows[end + 1 :]


def read_item(rows):
    rows = [row.removeprefix("  ") for row in rows]
    reason = rows[0] if rows and rows[0] not in ("", NOW, CHANGED, LOOK_FIRST) else None
    try:
        old, rest = read_block(rows[rows.index(NOW) :], NOW)
        new, _ = read_block(rest, PROPOSED)
    except ValueError:
        return {"reason": reason}
    return {"reason": reason, "old": old, "new": new}


def read_items(body):
    items, rows = {}, None
    for row in body.replace("\r\n", "\n").split("\n")[1:]:
        if found := ITEM.fullmatch(row):
            rows = []
            items.setdefault(found[2], (found[1] != " ", rows))
        elif row and not row.startswith("  "):
            rows = None
        elif rows is not None:
            rows.append(row)
    return {place: {"ticked": ticked} | read_item(rows) for place, (ticked, rows) in items.items()}


def read_lines(marker, body):
    items = read_items(body)
    lines = []
    for field in marker["lines"]:
        document, number = PLACE.fullmatch(field["place"]).groups()
        item = items.get(field["place"], {})
        ticked = item.pop("ticked", False) or field["ticked"]
        known = {"added": field["added"], "old_sum": field["old"], "new_sum": field["new"]}
        lines.append(Line(document, int(number), ticked=ticked, just_ticked=ticked and not field["ticked"], **known, **item))
    return tuple(lines)


def as_docs_issue(issue):
    try:
        if issue["user"] is None or issue["user"]["id"] != GITHUB_ACTIONS or "pull_request" in issue:
            return None
        try:
            marker = read_marker(issue["body"])
        except Damaged:
            if issue["title"] in {check.title for check in CHECKS.values()}:
                return None
            raise Damaged(issue["number"]) from None
        if marker is None and issue["title"] == TITLE:
            raise Damaged(issue["number"])
        if marker is None or marker["kind"] != DOCS:
            return None
        lines = read_lines(marker, issue["body"])
        return DocsIssue(issue["number"], issue["state"] == "open", has_no_bots(issue["labels"]), issue["updated_at"], marker, lines)
    except (KeyError, TypeError):
        raise Unavailable from None


def find():
    listed = read_list(f"repos/{os.environ['GITHUB_REPOSITORY']}/issues", state="all")
    found = [issue for entry in listed if (issue := as_docs_issue(entry))]
    if len(found) > 1:
        raise Damaged(max(issue.number for issue in found))
    return found[0] if found else None


def read_again(number):
    try:
        found = as_docs_issue(load_json(read(issue_path(number))))
    except ValueError:
        raise Unavailable from None
    if found is None or found.number != number:
        raise Damaged(number)
    return found


def show_block(label, text):
    fence = "`" * max(3, 1 + max(map(len, re.findall("`+", text)), default=0))
    return [label, fence, *text.split("\n"), fence]


def show_line(line, commit, repo, with_changed):
    url = f"https://github.com/{repo}/blob/{commit}/{line.document}?plain=1#L{line.number}"
    rows = [line.reason] if line.reason else []
    if not line.is_intact:
        rows.append(CHANGED)
    elif needs_a_look(line):
        rows.append(LOOK_FIRST)
    if line.is_intact or (with_changed and None not in (line.old, line.new)):
        rows += show_block(NOW, line.old) + show_block(PROPOSED, line.new)
    return [f"- [ ] **[{line.place}]({url})**", *(f"  {row}" if row else "" for row in rows)]


def render(marker, lines, commit, with_changed=True):
    repo, checked = os.environ["GITHUB_REPOSITORY"], marker["checked"]
    left = sorted((line for line in lines if not line.ticked), key=lambda line: (line.document, line.number))
    ticked = len(lines) - len(left)
    first = write_marker(marker | {"lines": [line.as_field() for line in lines]})
    full_of_ticks = marker["result"] == "full" and (not left or len(first) > MOST_TEXT / 2)
    state = f"{FULL_OF_TICKS if full_of_ticks else STATES[marker['result']]} Checked so far: everything up to [`{checked[:7]}`](https://github.com/{repo}/commit/{checked})."
    parts = [first, INTRO, "", state, ""]
    for (title, note), may_change in zip(GROUPS, (True, False), strict=True):
        group = [line for line in left if (line.document in MAY_CHANGE) == may_change]
        if group:
            rows = [row for line in group for row in show_line(line, commit, repo, with_changed)]
            parts += [f"## {title}", "", note, "", *rows, ""]
    if not left:
        parts += ["**No line is open.**", ""]
    if ticked:
        parts += [f"**Ticked as fine:** {ticked} line{'s' * (ticked != 1)}, not shown here any more.", ""]
    return "\n".join(parts)


def has_space(marker, lines, commit):
    left = sum(not line.ticked for line in lines)
    return left <= MOST_OPEN and len(render(marker | {"result": "full"}, lines, commit, with_changed=False).encode()) <= MOST_TEXT


def holds_credential(text):
    return any(map(leaks, {text, visible(text), plain(text)}))


def as_line(item, time, commit):
    old, new, why, evidence = (item[name] for name in ("old", "new", "why", "evidence"))
    if max(len(old), len(new)) > MOST_LINE:
        return None
    if any(map(holds_credential, (old, new, why))):
        raise Unfit("a line holds something that looks like a credential")
    if not fits(DOCUMENT, item["document"]) or "\n" in old + new:
        return None
    old, new = visible(old), visible(new)
    if not old.strip() or old == new:
        return None
    place = {"repo": os.environ["GITHUB_REPOSITORY"], "head": commit}
    reason = f"**Why:** {escape(why, MOST_WHY)} **In the code:** {link(place, evidence['path'], evidence['line'])}"
    return Line(item["document"], item["line"], time, checksum(old), checksum(new), old=old, new=new, reason=reason)


def add(marker, lines, items, time, commit):
    usable = refresh([line for item in items if (line := as_line(item, time, commit))], commit)
    lines, left_out = list(lines), 0
    for line in usable:
        if any((known.document, known.old_sum) == (line.document, line.old_sum) for known in lines):
            continue
        if has_space(marker, [*lines, line], commit):
            lines.append(line)
        else:
            left_out += 1
    return lines, left_out, len(items) - len(usable)


def save(number, marker, lines, commit, **fields):
    body = render(marker, lines, commit)
    if len(body.encode()) > MOST_TEXT:
        body = render(marker, lines, commit, with_changed=False)
    method, path = ("PATCH", issue_path(number)) if number else ("POST", f"repos/{os.environ['GITHUB_REPOSITORY']}/issues")
    written = write(method, path, {"body": body} | fields)
    if type(written) is not dict or not is_number(written.get("number")) or number not in (None, written["number"]):
        raise Unavailable
    if "state" in fields and written.get("state") != fields["state"]:
        raise Unavailable
    return written["number"]


def is_unfinished(lines):
    return any(not line.ticked for line in lines)


def has_new_room(issue, lines):
    return len(lines) < len(issue.lines) or any(line.just_ticked for line in lines)


def needs_update(issue, commit):
    lines = refresh(issue.lines, commit)
    if len(lines) < len(issue.lines) or is_unfinished(lines) != issue.is_open:
        return True
    return result_after(issue, lines) != issue.marker["result"]


def result_after(issue, lines):
    result = issue.marker["result"]
    if result == "started":
        return "failed"
    return "room" if result == "full" and has_new_room(issue, lines) else result


def amount_left(marker):
    return marker.get("half", marker["amount"]) if marker["result"] == "started" else marker["amount"]


def start(time, commit, checked, amount, next_document=None, half=None):
    begun = {"result": "started", "started": time} | ({} if half is None else {"half": half})
    issue = find()
    if issue is None:
        marker = {"version": VERSION, "kind": DOCS, "command": None, "checked": checked} | begun
        return save(None, marker | {"amount": amount, "next_document": next_document}, [], commit, title=TITLE, labels=LABELS)
    issue = read_again(issue.number)
    if issue.left_alone:
        return None
    return save(issue.number, issue.marker | begun, refresh(issue.lines, commit), commit)


def write_down(issue, commit, lines, marker, why="unfinished"):
    is_open = is_unfinished(lines)
    state = {"state": "open"} if is_open else {"state": "closed", "state_reason": "completed"}
    save(issue.number, marker, lines, commit, **(state if is_open != issue.is_open else {}))
    if is_open and not issue.is_open:
        write("POST", f"{issue_path(issue.number)}/comments", {"body": REOPENED[why]})
    return "opened" if is_open > issue.is_open else "closed" if is_open < issue.is_open else "changed"


def update(number, commit):
    issue = read_again(number)
    if issue.left_alone:
        return "left_alone"
    if not needs_update(issue, commit):
        return "nothing_to_do"
    lines = refresh(issue.lines, commit)
    return write_down(issue, commit, lines, issue.marker | {"result": result_after(issue, lines), "amount": amount_left(issue.marker)})


def lines_to_remind_of(issue, now):
    week_ago = (now - timedelta(days=REMIND_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not issue.is_open or issue.marker.get("reminded", "") > week_ago:
        return []
    return [line for line in issue.lines if not line.ticked and line.added <= week_ago]


def remind(number, commit, now):
    issue = read_again(number)
    if issue.left_alone:
        return "left_alone"
    lines = refresh(issue.lines, commit)
    late = lines_to_remind_of(replace(issue, lines=tuple(lines)), now)
    if not late:
        return "nothing_to_do"
    marker = issue.marker | {"result": result_after(issue, lines), "amount": amount_left(issue.marker)}
    save(number, marker | {"reminded": now.strftime("%Y-%m-%dT%H:%M:%SZ")}, lines, commit)
    try:
        write("POST", f"{issue_path(number)}/comments", {"body": REMINDER.format(count=len(late))})
    except Unavailable:
        raise NotCommented from None
    return "reminded"


def finish(number, commit, time, result, items=(), **after):
    issue = read_again(number)
    if issue.left_alone:
        return "left_alone", Counter()
    known = refresh(issue.lines, commit)
    lines, left_out, dropped = add(issue.marker, known, items, time, commit)
    marker = issue.marker | ({"result": "full"} if left_out else after | {"result": result})
    count = Counter(added=len(lines) - len(known), left_out=left_out, dropped=dropped)
    return write_down(issue, commit, lines, marker, "new" if count["added"] else "unfinished"), count
