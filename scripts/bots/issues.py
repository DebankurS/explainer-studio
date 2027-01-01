import os
import re
import unicodedata
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser

from github_api import Unavailable, load_json, read, read_list
from limits import read_time
from status import GITHUB_ACTIONS, issue_path

RENDERED = ("-H", "Accept: application/vnd.github.full+json")
CLOSED_DAYS = 90
MOST_TITLE = 200
MOST_BODY = 12_000
MOST_FIELD = 2_000
MOST_COMMENT = 4_000
FORM_FIELDS = ("Area", "What happened?", "Output", "Environment", "Kind", "What would you like?")
FIELD = re.compile(rf"^### ({'|'.join(map(re.escape, FORM_FIELDS))})$", re.MULTILINE)
EMPTY = "No response"
HEADINGS = {f"h{level}": "#" * level + " " for level in range(1, 7)}
BLOCKS = {"blockquote", "br", "dd", "details", "div", "dl", "dt", "hr", "li", "ol", "p", "pre", "section", "summary", "table", "tr", "ul"}
CELLS = {"td", "th"}
STRUCK = {"del", "s", "strike"}
VOID = {"br", "col", "hr", "img", "input", "source", "wbr"}
INLINE = set(
    "a abbr b bdi bdo big caption cite code dfn em figcaption figure g-emoji i ins kbd mark picture q rt ruby samp small span strong sub "
    "sup tbody tfoot thead tt var markdown-accessiblity-table themed-picture".split()
)
KNOWN = {*INLINE, *VOID, *STRUCK, *BLOCKS, *CELLS, *HEADINGS}
LEFT_OUT = "[embedded content]"
EMBEDDED = {"math-renderer": "[formula]", "video": "[video]", "svg": "", "rp": ""}
DRAWN = {"mermaid": "[diagram]", "geojson": "[map]", "topojson": "[map]", "stl": "[3D model]"}
LINE_BREAK = re.compile("[\u2028\u2029]")
HIDDEN = {"Cc", "Cf", "Cs", "Co", "Cn"}
IGNORABLE = re.compile(
    "[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\u3164\ufe00-\ufe0f\uffa0\U000e0000-\U000e0fff]",
)


def left_out(tag, attrs):
    if tag not in KNOWN:
        return EMBEDDED.get(tag, LEFT_OUT)
    drawn = "enrichment" in (attrs.get("class") or "") or not {"data-json", "data-plain"}.isdisjoint(attrs)
    if drawn or (tag == "section" and "data-footnotes" not in attrs):
        return DRAWN.get(attrs.get("data-type"), LEFT_OUT)
    return None


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.outer, self.skipped, self.collapsed = [], [], [], False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        instead = left_out(tag, attrs)
        if self.skipped or instead is not None:
            if not self.skipped:
                self.parts.append(instead)
            if tag not in VOID:
                self.skipped.append(tag)
            return
        if tag == "details" and "open" not in attrs:
            self.collapsed = True
        if tag == "blockquote":
            self.outer.append(self.parts)
            self.parts = []
        elif tag in STRUCK:
            self.parts.append("~~")
        elif tag in HEADINGS:
            self.parts.append(f"\n\n{HEADINGS[tag]}")
        elif tag == "pre":
            self.parts.append("\n```\n")
        elif tag == "li":
            self.parts.append("\n- ")
        elif tag in CELLS:
            self.parts.append(" | ")
        elif tag in BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.skipped:
            if tag in self.skipped:
                del self.skipped[len(self.skipped) - 1 - self.skipped[::-1].index(tag) :]
        elif tag == "blockquote" and self.outer:
            self.end_quote()
        elif tag in STRUCK:
            self.parts.append("~~")
        elif tag == "pre":
            self.parts.append("\n```\n")
        elif tag in BLOCKS or tag in HEADINGS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skipped:
            self.parts.append(LINE_BREAK.sub("\n", data))

    def end_quote(self):
        quoted = tidy("".join(self.parts))
        self.parts = [*self.outer.pop(), "\n", *(f"> {line}\n" for line in quoted.split("\n")), "\n"]

    def read(self):
        self.close()
        while self.outer:
            self.end_quote()
        return tidy("".join(self.parts))


def clean(text):
    kept = "".join(char for char in text if char in "\n\t" or unicodedata.category(char) not in HIDDEN)
    return IGNORABLE.sub("", kept)


def tidy(text):
    text = re.sub(r"[ \t]+\n", "\n", clean(text))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def read_page(html):
    page = Page()
    page.feed(html or "")
    return page.read(), page.collapsed


def clean_title(title):
    return " ".join(clean(title.replace("\n", " ")).split())


def cut(text, limit):
    return {"text": text[:limit], "cut": len(text) > limit}


def read_fields(text):
    parts = FIELD.split(text)[1:]
    fields = {}
    for name, value in zip(parts[::2], parts[1::2], strict=True):
        if (value := value.strip()) and value != EMPTY:
            fields.setdefault(name, cut(value, MOST_FIELD))
    return fields


def read_issue(number):
    try:
        issue = load_json(read(issue_path(number), *RENDERED))
        if issue["number"] != number or type(issue["labels"]) is not list:
            raise Unavailable
    except (KeyError, TypeError, ValueError):
        raise Unavailable from None
    return issue


def is_by_bot(issue):
    return issue["user"] is not None and issue["user"]["type"] == "Bot"


def why_no_triage(issue):
    try:
        if "pull_request" in issue:
            return "pull_request"
        if is_by_bot(issue):
            return "by_a_bot"
        return None if issue["state"] == "open" else "closed"
    except (KeyError, TypeError):
        raise Unavailable from None


def list_issues(**query):
    listed = read_list(f"repos/{os.environ['GITHUB_REPOSITORY']}/issues", **query)
    return [issue for issue in listed if "pull_request" not in issue]


def find_new(since, owner):
    first = datetime.fromisoformat(since).replace(tzinfo=UTC)
    found = []
    try:
        for issue in list_issues(state="open", since=first.strftime("%Y-%m-%dT%H:%M:%SZ")):
            by_owner = issue["user"] is not None and issue["user"]["id"] == owner
            if not by_owner and not is_by_bot(issue) and read_time(issue["created_at"]) >= first:
                found.append(issue)
        return sorted(found, key=lambda issue: (issue["created_at"], issue["number"]))
    except (KeyError, TypeError, ValueError):
        raise Unavailable from None


def list_others(number, now):
    since = now - timedelta(days=CLOSED_DAYS)
    opened = list_issues(state="open")
    closed = list_issues(state="closed", since=since.strftime("%Y-%m-%dT%H:%M:%SZ"))
    known = {issue["number"]: issue for issue in opened + [issue for issue in closed if read_time(issue["closed_at"]) >= since]}
    return [
        {"number": other, "title": clean_title(issue["title"])[:MOST_TITLE], "state": issue["state"]}
        for other, issue in sorted(known.items())
        if other != number
    ]


def read_comments(number, owner):
    kept, left_out = [], 0
    for comment in read_list(f"{issue_path(number)}/comments", options=RENDERED):
        author = comment["user"]["id"] if comment["user"] is not None else None
        if author == owner:
            kept.append({"time": comment["created_at"]} | cut(read_page(comment["body_html"])[0], MOST_COMMENT))
        elif author != GITHUB_ACTIONS:
            left_out += 1
    return kept, left_out


def triage_files(issue, owner, now):
    try:
        body, collapsed = read_page(issue["body_html"])
        comments, left_out = read_comments(issue["number"], owner)
        about = {
            "number": issue["number"],
            "title": cut(clean_title(issue["title"]), MOST_TITLE),
            "author": issue["user"]["login"] if issue["user"] is not None else None,
            "by_the_maintainer": issue["user"] is not None and issue["user"]["id"] == owner,
            "opened": issue["created_at"],
            "form_fields": read_fields(body),
            "body": cut(body, MOST_BODY),
            "collapsed_section": collapsed,
            "comments_left_out": left_out,
        }
        return {"issue.json": about, "maintainer-comments.json": comments, "issues.json": list_others(issue["number"], now)}
    except (AttributeError, KeyError, TypeError, ValueError):
        raise Unavailable from None


def triage_facts(files):
    about = files["issue.json"]
    return {
        "offered": [issue["number"] for issue in files["issues.json"]],
        "comments_left_out": about["comments_left_out"],
        "collapsed": about["collapsed_section"],
    }
