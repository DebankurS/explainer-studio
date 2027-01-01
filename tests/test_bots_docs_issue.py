import json
import subprocess
import sys
import time
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from test_bots_claim import MOST_CALLS
from test_bots_limits import ROOT, STRANGER, an_issue, github, when  # noqa: F401
from test_bots_pick import HEAD, ON, start  # noqa: F401

sys.path[:0] = [str(ROOT / "scripts/bots"), str(ROOT / "scripts/review")]

import claim  # noqa: E402
import docs_issue  # noqa: E402
import pick  # noqa: E402
import status  # noqa: E402
from github_api import Unavailable  # noqa: E402
from inputs import GIT_ENV  # noqa: E402

NUMBER = 20
TIME = "2027-01-05T17:30:00Z"
STYLES, NOTES, AGENTS = "docs/STYLES.md", "docs/TECH_NOTES.md", "AGENTS.md"
FILES = {
    STYLES: "# Styles\n\nThe pace is 150 words.\nThe size is 20.\n\n```bash\nexplainer draft topic\n```\n",
    NOTES: "# Notes\n\nThe cache lives in `.cache`.\n",
    AGENTS: "# Agents\n\nRun `explainer draft <topic>` first.\nThen render.\n",
}


class Repo:
    def __init__(self, folder):
        self.folder = folder
        folder.mkdir()
        self.git("init", "-q")
        self.commit(FILES)

    def git(self, *args):
        done = subprocess.run(["git", *args], cwd=self.folder, env=GIT_ENV, capture_output=True, text=True, check=True)
        return done.stdout.strip()

    def commit(self, files):
        for name, text in files.items():
            path = self.folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.unlink(missing_ok=True) if text is None else path.write_bytes(text.encode())
        self.git("add", "-A")
        self.git("-c", "user.name=a", "-c", "user.email=a@example.com", "commit", "-q", "--allow-empty", "-m", "x")
        self.head = self.git("rev-parse", "HEAD")
        return self.head

    def swap(self, name, old, new):
        text = (self.folder / name).read_text()
        assert old in text
        return self.commit({name: text.replace(old, new)})


@pytest.fixture
def repo(tmp_path, monkeypatch):
    made = Repo(tmp_path / "repo")
    monkeypatch.setattr(docs_issue, "ROOT", made.folder)
    return made


class Site:
    def __init__(self, github):  # noqa: F811
        self.github, self.issue, self.others, self.seen, self.comments = github, None, [], 0, []
        github.answer("POST_issues", {"number": NUMBER, "state": "open"})
        github.answer(f"POST_issues_{NUMBER}_comments", {"id": 1})
        self.save()

    def save(self, listed=True):
        if listed:
            self.github.answer("issues_all", [[*self.others, *([self.issue] if self.issue else [])]])
        if self.issue:
            self.github.answer(f"issues_{NUMBER}", self.issue)
            self.expect(self.issue["state"])

    def expect(self, state):
        self.github.answer(f"PATCH_issues_{NUMBER}", {"number": NUMBER, "state": state})

    def follow(self):
        new = self.github.writes()[self.seen :]
        self.seen += len(new)
        for method, path, content in new:
            if path.endswith("/comments"):
                self.comments.append(content["body"])
            elif method == "POST":
                assert self.issue is None and path == "repos/owner/repo/issues"
                self.issue = bot_issue(content["body"], title=content["title"], labels=[{"name": name} for name in content["labels"]])
            else:
                assert path == f"repos/owner/repo/issues/{NUMBER}"
                self.issue |= {"body": content["body"], "state": content.get("state", self.issue["state"])}
        self.save()
        return new

    @property
    def body(self):
        return self.issue["body"]

    def edit(self, old, new, count=1, listed=True):
        assert old in self.body
        self.issue["body"] = self.body.replace(old, new, count)
        self.save(listed)

    def tick(self, place, listed=True):
        self.edit(f"- [ ] **[{place}]", f"- [x] **[{place}]", listed=listed)

    def close(self):
        self.issue["state"] = "closed"
        self.save()

    def places(self):
        return [line["place"] for line in status.read_marker(self.body)["lines"]]


def bot_issue(body, number=NUMBER, **fields):
    known = {"title": docs_issue.TITLE, "body": body, "updated_at": when(1), "user": {"id": status.GITHUB_ACTIONS, "type": "Bot"}}
    return an_issue(number) | known | fields


@pytest.fixture
def site(github):  # noqa: F811
    return Site(github)


def item(document=STYLES, line=3, old="The pace is 150 words.", new="The pace is 140 words.", why="The pace changed.", place=None):
    evidence = place or {"path": "explainer/script.py", "line": 7}
    return {"document": document, "line": line, "old": old, "new": new, "why": why, "evidence": evidence}


SIZE = item(line=4, old="The size is 20.", new="The size is 24.")
CACHE = item(NOTES, 3, "The cache lives in `.cache`.", "The cache lives in `.work`.")
RENDER = item(AGENTS, 4, "Then render.", "Then narrate and render.")


@pytest.fixture
def opened(site, repo):
    def opened(*items, **after):
        assert docs_issue.start(TIME, repo.head, repo.head, 400_000, NOTES) == NUMBER
        site.follow()
        return check(*items, **after)

    def check(*items, result="done", **after):
        site.expect("open" if items else "closed")
        done = docs_issue.finish(NUMBER, repo.head, TIME, result, items, **after)
        site.follow()
        return done

    opened.check = check
    return opened


@pytest.fixture
def update(site, repo, tmp_path, monkeypatch, capfd):
    def update(state=None, **fields):
        summary, output = tmp_path / "claim-summary", tmp_path / "claim-output"
        for name, path in {"GITHUB_STEP_SUMMARY": summary, "GITHUB_OUTPUT": output}.items():
            path.write_text("")
            monkeypatch.setenv(name, str(path))
        step = {"version": 1, "mode": "on", "bot": "docs", "task": "docs-update", "cause": "automatic", "claude": False, "item": NUMBER}
        step |= {"state": "x", "commit": repo.head, "command": None, "reason": "docs_changed"} | fields
        (tmp_path / "step.json").write_text(json.dumps(step))
        monkeypatch.setattr(sys, "argv", ["claim.py", "--step", str(tmp_path / "step.json")])
        if state:
            site.expect(state)
        before = len(site.github.calls())
        code = claim.main()
        assert len(site.github.calls()) - before <= MOST_CALLS and not output.read_text()
        capfd.readouterr()
        return {"code": code, "summary": summary.read_text(), "writes": site.follow()}

    return update


def candidates(repo, mode="on"):
    now = datetime.now(UTC)
    context = pick.Context(now, "schedule", {None: "on", "docs": mode}, pick.History(now), repo.head)
    return [found for found in pick.find_docs(context) if found.task == docs_issue.UPDATE]


def test_the_issue_opens_with_a_start_and_no_lines(site, repo):
    assert docs_issue.start(TIME, repo.head, repo.head, 400_000, NOTES) == NUMBER
    ((method, path, content),) = site.follow()
    assert (method, path) == ("POST", "repos/owner/repo/issues")
    assert content["title"] == "Documents that no longer match the code" and content["labels"] == ["documentation"]
    known = {"version": 1, "kind": "docs", "command": None, "result": "started", "checked": repo.head, "started": TIME, "amount": 400_000}
    assert status.read_marker(site.body) == known | {"next_document": NOTES, "lines": []}
    assert "Claude is checking the documents now" in site.body and "No line is open" in site.body


def test_a_later_start_keeps_everything_and_opens_no_second_issue(site, repo, opened):
    opened(item())
    before = status.read_marker(site.body)
    later = "2027-01-06T17:30:00Z"
    assert docs_issue.start(later, repo.head, "b" * 40, 5) == NUMBER
    ((method, _, content),) = site.follow()
    assert method == "PATCH" and set(content) == {"body"}
    assert status.read_marker(site.body) == before | {"result": "started", "started": later}
    assert docs_issue.find().lines[0].is_intact


def test_a_start_takes_corrected_lines_off_too(site, repo, opened):
    opened(item(), item(line=7, old="explainer draft topic", new="explainer render topic"))
    repo.swap(STYLES, "150 words", "140 words")
    docs_issue.start(TIME, repo.head, repo.head, 1)
    site.follow()
    assert site.places() == [f"{STYLES}:7"] and docs_issue.LOOK_FIRST in site.body


def test_an_answer_about_another_issue_isnt_used(site, repo, opened):
    opened(item())
    site.github.answer(f"issues_{NUMBER}", site.issue | {"number": 21})
    with pytest.raises(status.Damaged):
        docs_issue.update(NUMBER, repo.head)
    assert not site.follow()


def test_a_check_writes_two_lists_with_code_blocks(site, repo, opened):
    new = "c" * 40
    done, count = opened(RENDER, item(), CACHE, checked=new, amount=200_000, next_document=AGENTS)
    assert done == "changed" and count == {"added": 3, "left_out": 0, "dropped": 0}
    marker = status.read_marker(site.body)
    assert (marker["result"], marker["checked"], marker["amount"], marker["next_document"]) == ("done", new, 200_000, AGENTS)
    first = marker["lines"][1]
    assert set(first) == {"place", "added", "ticked", "old", "new"} and first["place"] == f"{STYLES}:3" and first["added"] == TIME
    assert first["ticked"] is False and first["old"] != first["new"]
    bots, maintainers = site.body.split("## Documents that only the maintainer may change")
    assert f"- [ ] **[{STYLES}:3](https://github.com/owner/repo/blob/{repo.head}/{STYLES}?plain=1#L3)**" in bots
    assert (
        f"**[{NOTES}:3]" in bots and f"**[{AGENTS}:4]" in maintainers and AGENTS not in bots.split("## Documents that a bot may change")[1]
    )
    assert "  Now:\n  ```\n  The pace is 150 words.\n  ```\n  Proposed:\n  ```\n  The pace is 140 words.\n  ```\n" in bots
    assert "**Why:** The pace changed." in bots and f"blob/{repo.head}/explainer/script.py?plain=1#L7" in bots


def test_the_issue_closes_if_a_first_check_finds_nothing(site, repo, opened):
    assert opened()[0] == "closed" and site.issue["state"] == "closed" and not site.comments
    assert site.github.writes()[-1][2]["state_reason"] == "completed"
    assert opened.check()[0] == "changed" and "state" not in site.github.writes()[-1][2] and not candidates(repo)


def test_something_new_opens_the_closed_issue_with_a_comment(site, repo, opened):
    opened()
    assert opened.check(item())[0] == "opened"
    assert site.issue["state"] == "open" and len(site.comments) == 1 and "something new" in site.comments[0]


def test_a_corrected_line_is_taken_off_and_the_issue_closes(site, repo, opened, update):
    opened(item(), CACHE)
    assert candidates(repo) == []
    repo.swap(STYLES, "150 words", "140 words")
    (found,) = candidates(repo)
    step = found.step("on", repo.head)
    assert pick.check_new_step(step) and not step["claude"] and step["item"] == NUMBER and step["bot"] == "docs"
    done = update()
    assert done["code"] == 0 and site.places() == [f"{NOTES}:3"] and site.issue["state"] == "open" and "150 words" not in site.body
    assert candidates(repo) == []
    repo.swap(NOTES, ".cache", ".work")
    done = update("closed")
    assert done["code"] == 0 and "closed" in done["summary"] and site.issue["state"] == "closed" and site.places() == []
    assert candidates(repo) == [] and not site.comments


@pytest.mark.parametrize("text", [None, "# Something else\n"])
def test_a_line_goes_with_its_document(site, repo, opened, update, text):
    opened(item())
    repo.commit({STYLES: text})
    assert len(candidates(repo)) == 1 and update("closed")["code"] == 0 and site.places() == []


def test_a_line_that_only_moved_stays_and_gets_its_new_number(site, repo, opened, update):
    opened(item(), SIZE, CACHE)
    repo.swap(STYLES, "# Styles\n", "# Styles\n\nOne more.\n")
    assert candidates(repo) == []
    repo.swap(NOTES, ".cache", ".work")
    site.tick(f"{STYLES}:3")
    assert update()["code"] == 0
    marker = status.read_marker(site.body)
    assert [(line["place"], line["ticked"]) for line in marker["lines"]] == [(f"{STYLES}:5", True), (f"{STYLES}:6", False)]
    assert f"/{repo.head}/{STYLES}?plain=1#L6" in site.body


def test_of_two_equal_lines_the_nearest_counts(site, repo, opened):
    repo.commit({STYLES: "same\n" + "x\n" * 5 + "same\nsame\n"})
    opened(item(line=6, old="same", new="other"))
    assert site.places() == [f"{STYLES}:7"]


def test_a_ticked_line_doesnt_come_back_until_its_text_changes(site, repo, opened, update):
    opened(item(), SIZE)
    site.tick(f"{STYLES}:3")
    assert candidates(repo) == []
    assert opened.check(item(new="Another proposal."), SIZE)[1]["added"] == 0
    marker = status.read_marker(site.body)
    assert [line["ticked"] for line in marker["lines"]] == [True, False]
    assert "150 words" not in site.body and "Another proposal" not in site.body and "**Ticked as fine:** 1 line," in site.body
    assert site.body.count("The size is 20.") == 1
    opened.check(item(line=1), SIZE)
    assert site.places() == [f"{STYLES}:3", f"{STYLES}:4"]
    repo.swap(STYLES, "150 words", "160 words")
    assert update()["code"] == 0 and site.places() == [f"{STYLES}:4"]
    assert opened.check(item(old="The pace is 160 words."))[1]["added"] == 1


def test_the_issue_closes_when_every_line_is_ticked(site, repo, opened, update):
    opened(item(), CACHE)
    for place in (f"{STYLES}:3", f"{NOTES}:3"):
        site.tick(place)
    assert len(candidates(repo)) == 1 and update("closed")["code"] == 0
    assert site.issue["state"] == "closed" and all(line["ticked"] for line in status.read_marker(site.body)["lines"])
    assert "**Ticked as fine:** 2 lines," in site.body and candidates(repo) == []


def test_an_issue_that_was_closed_too_early_opens_again(site, repo, opened, update):
    opened(item(), CACHE)
    site.tick(f"{STYLES}:3")
    site.close()
    (first,) = candidates(repo)
    done = update("open")
    assert done["code"] == 0 and "open again" in done["summary"] and site.issue["state"] == "open"
    assert len(site.comments) == 1 and "neither corrected nor ticked" in site.comments[0] and candidates(repo) == []
    site.close()
    site.issue["updated_at"] = when(0)
    site.save()
    (second,) = candidates(repo)
    assert first.state != second.state


def test_a_tick_made_while_claude_works_isnt_lost(site, repo, opened):
    opened(item(), SIZE)
    docs_issue.start("2027-01-06T17:30:00Z", repo.head, repo.head, 1)
    site.follow()
    site.tick(f"{STYLES}:4")
    opened.check(CACHE)
    lines = status.read_marker(site.body)["lines"]
    assert [(line["place"], line["ticked"]) for line in lines] == [(f"{STYLES}:3", False), (f"{STYLES}:4", True), (f"{NOTES}:3", False)]


@pytest.mark.parametrize("way", ["start", "update", "finish"])
def test_every_write_reads_the_issue_itself_and_not_the_list(site, repo, opened, update, way):
    opened(item(), SIZE, CACHE)
    repo.swap(NOTES, ".cache", ".work")
    site.tick(f"{STYLES}:4", listed=False)
    if way == "start":
        docs_issue.start(TIME, repo.head, repo.head, 1)
        site.follow()
    elif way == "update":
        assert update()["code"] == 0
    else:
        opened.check(CACHE)
    lines = status.read_marker(site.body)["lines"]
    assert [(line["place"], line["ticked"]) for line in lines] == [(f"{STYLES}:3", False), (f"{STYLES}:4", True)]


def test_a_label_that_the_list_doesnt_show_yet_stops_a_start(site, repo, opened):
    opened(item())
    site.issue["labels"] = [{"name": "no-bots"}]
    site.save(listed=False)
    assert docs_issue.start(TIME, repo.head, repo.head, 1) is None and not site.follow()


def test_an_answer_that_confirms_another_issue_is_red(site, repo, opened, update):
    opened(item(), CACHE)
    repo.swap(STYLES, "150 words", "140 words")
    site.github.answer(f"PATCH_issues_{NUMBER}", {"number": 21, "state": "open"})
    assert update()["code"] == 1


def test_documents_are_read_at_the_recorded_commit(site, repo, opened, update):
    opened(item())
    recorded = repo.head
    repo.swap(STYLES, "150 words", "140 words")
    assert candidates(repo) and update(commit=recorded)["writes"] == []
    assert docs_issue.finish(NUMBER, recorded, TIME, "done", [SIZE])[1]["added"] == 1
    site.follow()
    assert site.places() == [f"{STYLES}:3", f"{STYLES}:4"]
    repo.commit({STYLES: None})
    assert candidates(repo) and update(commit=recorded)["writes"] == []


@pytest.mark.parametrize("items", [[], [item()]])
def test_a_check_that_was_stopped_is_called_failed_and_still_counts(site, repo, opened, update, items):
    opened(*items)
    later = "2027-01-06T17:30:00Z"
    docs_issue.start(later, repo.head, repo.head, 1)
    site.issue["state"] = "open"
    site.follow()
    before = status.read_marker(site.body)
    assert before["result"] == "started" and len(candidates(repo)) == 1
    assert update("open" if items else "closed")["code"] == 0
    assert status.read_marker(site.body) == before | {"result": "failed"} and before["started"] == later
    assert "Claude is checking" not in site.body and "wasn't completed" in site.body and candidates(repo) == []
    assert site.issue["state"] == ("open" if items else "closed")


def test_line_ends_from_a_browser_change_nothing(site, repo, opened):
    opened(item(), CACHE)
    site.edit("\n", "\r\n", -1)
    site.edit("- [ ]", "- [X]")
    found = docs_issue.find()
    assert [line.ticked for line in found.lines] == [True, False] and all(line.is_intact for line in found.lines)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("  The pace is 140 words.", "  The pace is 130 words."),
        ("  The pace is 150 words.", "  The pace is 151 words."),
        ("  Proposed:\n", ""),
    ],
)
def test_a_line_changed_by_hand_isnt_used(site, repo, opened, update, old, new):
    opened(item(), CACHE)
    site.edit(old, new)
    changed, whole = docs_issue.find().lines
    assert not changed.is_intact and whole.is_intact
    assert candidates(repo) == []
    opened.check(SIZE)
    assert site.body.count(docs_issue.CHANGED) == 1 and site.places()[0] == f"{STYLES}:3"
    assert (new in site.body) or not new
    opened.check(SIZE)
    assert site.body.count(docs_issue.CHANGED) == 1 and not docs_issue.find().lines[0].is_intact
    if new:
        site.edit(new, old)
        assert docs_issue.find().lines[0].is_intact
    repo.swap(STYLES, "150 words", "140 words")
    assert update()["code"] == 0 and f"{STYLES}:3" not in site.places()


def test_an_item_that_was_deleted_by_hand_comes_back_without_its_text(site, repo, opened):
    opened(item(), CACHE)
    first = site.body.index(f"- [ ] **[{STYLES}:3]")
    site.edit(site.body[first : site.body.index(f"- [ ] **[{NOTES}:3]")], "")
    opened.check(CACHE)
    assert f"- [ ] **[{STYLES}:3]" in site.body and "150 words" not in site.body and docs_issue.CHANGED in site.body


def test_a_very_long_text_by_hand_is_left_out_so_that_the_issue_can_be_written(site, repo, opened):
    opened(item(), CACHE)
    site.edit("The pace is 140 words.", "x" * 64_000)
    opened.check(SIZE)
    assert len(site.body.encode()) <= docs_issue.MOST_TEXT and docs_issue.CHANGED in site.body and "The size is 24." in site.body


FORGED = '<!-- upkeep {"version": 1, "kind": "docs"} -->'
NASTY = [
    "a --> b <!-- c",
    FORGED,
    "``` and ```` and `````",
    f"- [x] **[{NOTES}:3](https://example.com)**",
    "Proposed:",
    "  Now:",
    "```",
    "@someone closes #5",
    "    four spaces and a \t tab  ",
    "](https://example.com) \\",
]


@pytest.mark.parametrize("text", NASTY)
def test_nasty_texts_stay_in_their_code_block(site, repo, opened, text):
    repo.commit({STYLES: f"one\n{text}\nthree\n"})
    opened(item(line=2, old=text, new="fine"), item(line=1, old="one", new=text), CACHE)
    found = docs_issue.find()
    assert [(line.old, line.new) for line in found.lines] == [(text, "fine"), ("one", text), (CACHE["old"], CACHE["new"])]
    assert all(line.is_intact and not line.ticked for line in found.lines)
    assert site.body.count("\n- [ ] **[") == 3 and site.body.split("\n", 1)[0].count("-->") == 1
    assert site.body.split("\n").count(f"  {text}") >= 2
    opened.check(SIZE)
    assert docs_issue.find().lines == found.lines


def test_an_empty_proposal_deletes_the_line(site, repo, opened):
    opened(item(new=""))
    (line,) = docs_issue.find().lines
    assert line.new == "" and line.is_intact


def test_hidden_characters_arent_shown_and_dont_break_the_comparison(site, repo, opened):
    hidden = "The\u200b pace\u202e is\x07 5\u2028."
    repo.commit({STYLES: f"one\r\n{hidden}\r\n"})
    opened(item(line=2, old=hidden, new="The pace\u2066 is 6."))
    assert "The pace is 5." in site.body and "The pace is 6." in site.body
    assert not set("\u200b\u202e\x07\u2028\u2066\r") & set(site.body)
    assert docs_issue.find().lines[0].is_intact and candidates(repo) == []


@pytest.mark.parametrize(
    "wrong",
    [
        item(old="This isn't in the document."),
        item(document="docs/MISSING.md"),
        item(document="../STYLES.md"),
        item(document="explainer/app.py"),
        item(new="The pace is 150 words."),
        item(new="The pace is\u200b 150 words."),
        item(new="two\nlines"),
        item(old="The pace is 150 words.\nThe size is 20."),
        item(line=2, old=""),
    ],
)
def test_an_unusable_line_is_dropped(site, repo, opened, wrong):
    assert opened(wrong, CACHE)[1] == {"added": 1, "left_out": 0, "dropped": 1}
    assert site.places() == [f"{NOTES}:3"]


@pytest.mark.parametrize("field", ["old", "new", "why"])
def test_a_credential_is_never_written(site, repo, opened, field):
    secret = "ghp_" + "a1B2c3D4e5F6" * 3
    with pytest.raises(ValueError):
        opened(CACHE, item(**{field: secret}))
    assert len(site.github.writes()) == 1


@pytest.mark.parametrize("hidden", ["\u034f", "\u3164", "\ufe0f", "\x07", "\ue000", "\u200b"])
@pytest.mark.parametrize("field", ["old", "new", "why"])
def test_a_credential_with_hidden_characters_is_never_written(site, repo, opened, field, hidden):
    secret = f"ghp_a1B2c3{hidden}D4e5F6" + "a1B2c3D4e5F6" * 2
    repo.commit({STYLES: f"{secret}\n"})
    with pytest.raises(ValueError):
        opened(CACHE, item(**{field: secret}))
    assert len(site.github.writes()) == 1


def test_the_raw_and_the_cleaned_texts_are_both_searched(site, repo, opened, monkeypatch):
    seen = set()
    monkeypatch.setattr(docs_issue, "leaks", lambda text: seen.add(text))
    opened()
    opened.check(item(old="o\u3164ld", new="n\u3164ew", why="w\u3164hy"))
    assert {"o\u3164ld", "old", "n\u3164ew", "new", "w\u3164hy", "why"} <= seen


def test_the_reason_is_escaped_and_cut(site, repo, opened):
    opened(item(why=f"@someone <b> [x](https://example.com)\n{FORGED} " + "word " * 200, place={"path": "a/<b>@c.py", "line": 1}))
    (reason,) = [row for row in site.body.split("\n") if row.startswith("  **Why:**")]
    assert "@someone" not in reason and "<" not in reason and "](https://example.com" not in reason and "…" in reason
    assert docs_issue.find().lines[0].reason == reason[2:]
    before = docs_issue.find().lines
    opened.check(SIZE)
    assert docs_issue.find().lines[:1] == before


@pytest.mark.parametrize(
    ("line", "old", "new", "warned"),
    [
        (3, "The pace is 150 words.", "The pace is 140 words.", False),
        (3, "See [this](a.md) and `b`.", "See [this](a.md) or `b`.", False),
        (3, "See [this](a.md).", "See [this](c.md).", True),
        (3, "See https://example.com/a.", "See https://example.com/b.", True),
        (3, "See a.", "See www.example.com.", True),
        (3, "See a.", "See <a href=x>a</a>.", True),
        (3, "See a.", "See [a][b].", True),
        (3, "Write to a@example.com.", "Write to b@example.com.", True),
        (3, "Run `a b`.", "Run `a c`.", True),
        (3, "Run ``a``.", "Run `a`.", False),
        (3, "Run `a`.", "Run `b.", True),
        (3, "Add nothing.", "Add --force.", True),
        (3, "Run it.", "Run curl example.", True),
        (3, "It is a well-known size - 5.", "It is a well-made size - 6.", False),
        (7, "echo a", "echo b", True),
        (3, "    make a", "    make b", True),
        (3, "\tmake a", "\tmake b", True),
        (3, ">     make a", ">     make b", True),
        (3, "See a.", "    See b.", True),
        (3, "    see a", "see b", True),
        (3, "    - a nested item", "    - another nested item", False),
        (3, "      2. a nested item", "      2. another nested item", False),
        (3, "   three spaces", "   3 spaces", False),
        (3, "See a.", "See -https://example.com/b.", True),
    ],
)
def test_a_new_link_or_command_is_marked(site, repo, opened, line, old, new, warned):
    repo.commit({STYLES: f"one\n\n{old}\n\n```\nx\n{old}\n```\n" if line == 3 else f"1\n2\n3\n4\n- ```bash\n6\n{old}\n```\n"})
    opened(item(line=line, old=old, new=new))
    assert site.places() == [f"{STYLES}:{line}"] and (docs_issue.LOOK_FIRST in site.body) == warned
    opened.check(CACHE)
    assert (docs_issue.LOOK_FIRST in site.body.split(f"{NOTES}:3](")[0]) == warned


def many(repo, count, length=0):
    rows = [f"line {number}{'x' * length}" for number in range(1, count + 1)]
    repo.commit({STYLES: "\n".join(rows) + "\n"})
    return [item(line=number, old=row, new=f"new {number}") for number, row in enumerate(rows, 1)]


def assert_room(site):
    assert status.read_marker(site.body)["result"] == "room" and "There is room again" in site.body
    assert "was complete" not in site.body and "is full" not in site.body


LONG = docs_issue.MOST_LINE


@pytest.mark.parametrize("field", ["old", "new"])
def test_a_text_that_is_too_long_is_dropped_before_any_pattern_runs(site, repo, opened, monkeypatch, field):
    seen = []
    real = docs_issue.leaks
    monkeypatch.setattr(docs_issue, "leaks", lambda text: seen.append(len(text)) or real(text))
    monkeypatch.setattr(docs_issue, "needs_a_look", lambda line: seen.extend((len(line.old), len(line.new))))
    repo.commit({STYLES: f"{'y' * (LONG + 1)}\n{'z' * LONG}\n"})
    too_long = item(line=1, old="y" * (LONG + 1)) if field == "old" else item(line=2, old="z" * LONG, new="x" * (LONG + 1))
    opened()
    assert opened.check(too_long)[1] == {"added": 0, "left_out": 0, "dropped": 1}
    assert status.read_marker(site.body)["result"] == "done" and max(seen, default=0) <= LONG


def test_the_longest_line_always_fits_into_an_empty_issue(site, repo, opened):
    old, new = "\U00020000" * LONG, "`" * LONG
    repo.commit({STYLES: f"{old}\n"})
    place = {"path": "a/" + "\u00e9" * 5000, "line": docs_issue.MOST_OPEN}
    assert opened(item(line=1, old=old, new=new, why="@" * 5000, place=place))[1] == {"added": 1, "left_out": 0, "dropped": 0}


def test_every_line_of_our_documents_is_short_enough():
    listed = subprocess.run(["git", "ls-files", "*.md"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")[:-1]
    assert max(len(line) for name in listed for line in (ROOT / name).read_text(encoding="utf-8").split("\n")) <= LONG


@pytest.mark.parametrize("part", ["a", "a.", "-a", "://", "a@", "] ", "][", "src ", "$(", "sh ", "`", "[", "www.", "=", "> ", "\t"])
def test_no_pattern_is_slow(part):
    line = docs_issue.Line(STYLES, 1, TIME, "", "", old="a", new=(part * 40_000)[:40_000] + "!")
    begin = time.monotonic()
    docs_issue.needs_a_look(line)
    assert time.monotonic() - begin < 2


def test_a_list_filled_by_ticks_says_what_to_do_and_isnt_stuck(site, repo, opened, update):
    rows = [f"row {number}" for number in range(330)]
    repo.commit({STYLES: "\n".join([*rows, "q" * LONG]) + "\n"})
    opened(CACHE)
    ticked = [docs_issue.Line(STYLES, n, TIME, docs_issue.checksum(row), "0" * 32, ticked=True) for n, row in enumerate(rows, 1)]
    marker = status.read_marker(site.body)
    site.issue |= {"body": docs_issue.render(marker, ticked, repo.head), "state": "closed"}
    site.save()
    assert opened.check(item(line=331, old="q" * LONG, new="r" * LONG))[1] == {"added": 0, "left_out": 1, "dropped": 0}
    assert status.read_marker(site.body)["result"] == "full" and site.issue["state"] == "closed"
    assert "correct some lines first" not in site.body and "delete this issue" in site.body and "Until there is room" in site.body
    with_open = docs_issue.render(marker | {"result": "full"}, [*ticked, replace(ticked[0], number=331, ticked=False)], repo.head)
    assert "correct some lines first" not in with_open and "delete this issue" in with_open
    assert candidates(repo) == []
    repo.swap(STYLES, "row 7\n", "row seven\n")
    assert len(candidates(repo)) == 1 and update()["code"] == 0
    assert_room(site)


@pytest.mark.parametrize(("count", "length", "fitting"), [(33, 0, 30), (30, 2900, None)])
def test_a_full_issue_takes_no_more_lines_and_keeps_its_place(site, repo, opened, update, count, length, fitting):
    lines = many(repo, count, length)
    first = repo.head
    _, done = opened(*lines, checked="c" * 40, amount=9, next_document=AGENTS)
    fitting = fitting or done["added"]
    assert done == {"added": fitting, "left_out": count - fitting, "dropped": 0} and 10 < fitting < count
    marker = status.read_marker(site.body)
    assert (marker["result"], marker["checked"], marker["amount"], marker["next_document"]) == ("full", first, 400_000, NOTES)
    assert "full, correct some lines first" in site.body and len(site.body.encode()) <= docs_issue.MOST_TEXT and candidates(repo) == []
    site.tick(f"{STYLES}:1")
    assert len(candidates(repo)) == 1 and update()["code"] == 0
    assert_room(site)
    assert candidates(repo) == []


def test_a_correction_makes_room_too(site, repo, opened, update):
    lines = many(repo, 31)
    opened(*lines)
    repo.commit({STYLES: "\n".join(line["old"] for line in lines[1:]) + "\n"})
    assert update()["code"] == 0
    assert_room(site)
    opened.check()
    assert status.read_marker(site.body)["result"] == "done"


def test_a_failed_check_changes_only_what_it_is_told(site, repo, opened):
    opened(item())
    done, count = docs_issue.finish(NUMBER, repo.head, TIME, "failed", amount=200_000)
    site.follow()
    marker = status.read_marker(site.body)
    assert done == "changed" and not +count and (marker["result"], marker["checked"], marker["amount"]) == ("failed", repo.head, 200_000)
    assert "wasn't completed" in site.body and site.places() == [f"{STYLES}:3"]


def test_the_label_no_bots_keeps_everyone_away(site, repo, opened, update):
    opened(item())
    site.issue["labels"] = [{"name": "No-Bots"}]
    site.close()
    (found,) = candidates(repo)
    assert found.blocked == "no_bots"
    done = update()
    assert done["code"] == 0 and not done["writes"] and "`no-bots`" in done["summary"]
    assert docs_issue.finish(NUMBER, repo.head, TIME, "done", [CACHE])[0] == "left_alone"
    assert docs_issue.start(TIME, repo.head, repo.head, 1) is None and not site.follow()


def test_an_issue_by_someone_else_is_ignored(site, repo, opened):
    opened(item())
    copy = site.issue | {"id": 5, "number": 5, "user": {"id": STRANGER, "type": "User"}}
    ghost, request = copy | {"id": 6, "number": 6, "user": None}, site.issue | {"id": 7, "number": 7, "pull_request": {}}
    real = site.issue
    site.issue, site.others = None, [copy, ghost, request]
    site.save()
    assert docs_issue.find() is None and candidates(repo) == []
    site.issue = real
    site.save()
    assert docs_issue.find().number == NUMBER
    site.github.answer(f"issues_{NUMBER}", copy | {"number": NUMBER})
    with pytest.raises(status.Damaged):
        docs_issue.update(NUMBER, repo.head)


def breakages():
    return {
        "no marker": lambda body: body.split("\n", 1)[1],
        "text above it": lambda body: "Hello\n" + body,
        "broken": lambda body: body.replace("{", "{{", 1),
        "a commit": lambda body: body.replace('"checked": "', '"checked": "x', 1),
        "a line": lambda body: body.replace('"ticked": false', '"ticked": 0', 1),
        "a result": lambda body: body.replace('"result": "done"', '"result": "stopped"', 1),
        "a place twice": lambda body: body.replace(f'"place": "{NOTES}:3"', f'"place": "{STYLES}:3"', 1),
        "nothing": lambda body: None,
    }


@pytest.mark.parametrize("way", breakages())
@pytest.mark.parametrize("is_open", [True, False])
def test_a_damaged_marker_never_leads_to_a_second_issue(site, repo, opened, update, way, is_open):
    opened(item(), CACHE)
    before = site.body
    site.issue |= {"body": breakages()[way](before), "state": "open" if is_open else "closed"}
    assert site.body != before
    site.save()
    (found,) = candidates(repo)
    assert found.blocked == "damaged_docs_issue" and found.item == NUMBER and pick.PASSED[found.blocked]
    done = update()
    assert done["code"] == 1 and "can't be read" in done["summary"]
    for write in (
        lambda: docs_issue.start(TIME, repo.head, repo.head, 1),
        lambda: docs_issue.finish(NUMBER, repo.head, TIME, "done", [SIZE]),
    ):
        with pytest.raises(status.Damaged):
            write()
    assert not site.follow()


def test_a_damaged_marker_counts_also_under_another_title(site, repo, opened):
    opened(item())
    site.issue |= {"title": "My list", "body": site.body.replace("{", "{{", 1)}
    site.save()
    assert candidates(repo)[0].blocked == "damaged_docs_issue"
    site.issue["title"] = "CI failed on main: check"
    site.save()
    assert candidates(repo) == []


def test_a_new_title_alone_changes_nothing(site, repo, opened):
    opened(item())
    site.issue["title"] = "My list"
    site.save()
    assert docs_issue.find().number == NUMBER


def test_two_issues_with_a_marker_stop_everything(site, repo, opened):
    opened(item())
    site.others = [site.issue | {"id": 5, "number": 25}]
    site.save()
    assert candidates(repo)[0].blocked == "damaged_docs_issue" and candidates(repo)[0].item == 25


@pytest.mark.parametrize("answer", [b"oops", b"{}", [[{"id": 1}]]])
def test_an_unreadable_list_is_never_no_issue(site, repo, answer):
    site.github.answer("issues_all", answer)
    with pytest.raises(Unavailable):
        docs_issue.start(TIME, repo.head, repo.head, 1)
    with pytest.raises(Unavailable):
        candidates(repo)
    assert not site.github.writes()


def test_the_checks_dont_take_the_docs_issue_for_theirs(site, repo, opened):
    opened(item())
    assert status.as_check_issue(site.issue) is None
    broken = status.as_check_issue(site.issue | {"body": "<!-- upkeep {} -->"})
    assert not any(broken.is_about(name, check.title) for name, check in claim.CHECKS.items())


def test_nothing_is_asked_while_the_bot_is_off(site, repo):
    assert candidates(repo, "off") == [] and not site.github.calls()


def test_without_an_issue_there_is_nothing_to_do(site, repo):
    assert candidates(repo) == [] and len(site.github.calls()) == 1


def test_an_update_that_isnt_needed_any_more_writes_nothing(site, repo, opened, update):
    opened(item())
    done = update()
    assert done["code"] == 0 and not done["writes"] and "nothing was written" in done["summary"]


@pytest.mark.parametrize("fields", [{"mode": "dry-run"}, {"item": None}])
def test_a_wrong_step_writes_nothing(site, repo, opened, update, fields):
    opened(item())
    site.close()
    done = update(**fields)
    assert done["code"] == 1 and not done["writes"]


@pytest.mark.parametrize("name", [f"issues_{NUMBER}", f"PATCH_issues_{NUMBER}", f"POST_issues_{NUMBER}_comments"])
def test_an_update_that_isnt_confirmed_is_red(site, repo, opened, update, name):
    opened(item())
    site.close()
    site.expect("open")
    site.github.answer(name, b"oops")
    done = update()
    assert done["code"] == 1 and "may be out of date" in done["summary"]


def test_a_state_that_github_doesnt_confirm_is_red(site, repo, opened, update):
    opened(item())
    site.close()
    assert update("closed")["code"] == 1 and not site.comments


def test_git_that_cant_read_takes_nothing_off(site, repo, opened, update):
    opened(item())
    done = update(commit="f" * 40)
    assert done["code"] == 1 and "SystemExit" in done["summary"] and not done["writes"]


def a_marker(*lines, **fields):
    known = {"version": 1, "kind": "docs", "command": None, "result": "done", "checked": HEAD, "started": TIME, "amount": 1}
    known |= {"next_document": None, "lines": [line.as_field() for line in lines]}
    return docs_issue.render(known | fields, lines, HEAD)


def test_pick_chooses_the_update_without_claude(site, start):  # noqa: F811
    old, new = "This line was never in the document.", "New."
    line = docs_issue.Line("README.md", 5, when(1), docs_issue.checksum(old), docs_issue.checksum(new), old=old, new=new)
    site.issue = bot_issue(a_marker(line))
    site.save()
    done = start("schedule", **ON)
    assert done["code"] == 0 and done["output"] == {"mode": "on", "commit": HEAD, "task": "docs-update", "item": str(NUMBER)}
    assert done["step"]["state"] == f"issue-{NUMBER}/{when(1)}/{HEAD}" and done["step"]["claude"] is False and not done["data"].exists()
    assert f"`docs-update` on [#{NUMBER}]" in done["summary"] and not site.github.writes()
    site.github.run("skipped", step=done["step"])
    assert start("schedule", **ON)["step"] is None
    site.issue["updated_at"] = when(0)
    site.save()
    assert start("schedule", **ON)["step"]["task"] == "docs-update"
    assert start("schedule", **ON | {"UPKEEP_DOCS": "dry-run"})["step"] is None
    assert start("schedule", **ON | {"UPKEEP_DOCS": "off"})["step"] is None


def test_pick_names_a_damaged_issue_and_goes_on(site, start):  # noqa: F811
    site.issue = bot_issue("<!-- upkeep {} -->")
    site.save()
    new = an_issue(21, created_at="2028-01-01T00:00:00Z")
    site.github.answer("issues_open", [[new]])
    site.github.answer("issues_21", new)
    site.github.answer("issues_21_comments", [[]])
    done = start("schedule", **ON)
    assert (
        done["code"] == 0 and done["step"]["item"] == 21 and "can't read the first line of the issue about the documents" in done["summary"]
    )


def test_pick_goes_on_without_an_unreadable_answer(site, start):  # noqa: F811
    site.github.answer("issues_all", b"oops")
    done = start("schedule", **ON)
    assert done["code"] == 1 and done["step"] is None and "about the docs issue" in done["summary"]


def test_every_result_has_its_sentence():
    assert set(docs_issue.STATES) <= set(status.RESULTS)
    texts = [docs_issue.TITLE, docs_issue.INTRO, *docs_issue.REOPENED.values(), *docs_issue.STATES.values()]
    assert not any(word in text.casefold() for text in texts for word in ("<!--", "fixes #", "closes #"))
    assert docs_issue.TITLE not in {check.title for check in claim.CHECKS.values()}
    assert set(claim.DOCS_SUMMARIES) == {
        *("changed", "closed", "opened", "nothing_to_do", "left_alone", "reminded", "started", "not_started")
    }


def test_the_documents_that_a_bot_may_change_exist_and_every_document_has_a_place():
    listed = subprocess.run(["git", "ls-files", "*.md"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")[:-1]
    assert set(docs_issue.MAY_CHANGE) <= set(listed)
    assert all(status.PLACE.fullmatch(f"{name}:1").group(1) == name for name in listed)
    for wrong in ("../a.md", "a/../b.md", "/a.md", "a//b.md", "./a.md", "a.py", "a b.md", "a.md\n"):
        assert not status.DOCUMENT.fullmatch(wrong)
