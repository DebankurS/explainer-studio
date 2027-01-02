import html
import json
import os
import re
import subprocess
import sys

import pytest
from test_bots_limits import OWNER, ROOT, STRANGER, a_step, an_issue, github, when  # noqa: F401
from test_bots_pick import HEAD, ON, comment, fill_up, start, status_comment  # noqa: F401
from test_review_evals import answered, claude  # noqa: F401

sys.path[:0] = [str(ROOT / "scripts/bots"), str(ROOT / "scripts/review")]

import ask  # noqa: E402
import claim  # noqa: E402
import github_api  # noqa: E402
import issues  # noqa: E402
import pick  # noqa: E402
import post  # noqa: E402
import status  # noqa: E402
import triage  # noqa: E402

from explainer import app  # noqa: E402

MOST_CALLS = 4
TOKEN = "sk-ant-" + "oat01-" + "xY9z" * 20
COMMENTS = "repos/owner/repo/issues/12/comments"
FACTS = {"offered": [3, 4, 5, 6], "comments_left_out": 0, "collapsed": False}
LENGTHS = {"explainer/voice.py": 9}
OPTIONS = [{"text": "Check it first", "recommended": True}, {"text": "Do nothing", "recommended": False}]
ANSWER = {
    "kind": "bug",
    "verdict": "likely_bug",
    "summary": "The pace is wrong.",
    "cause": "A constant is too high.",
    "evidence": [{"path": "explainer/voice.py", "line": 3, "text": "The constant"}],
    "missing": ["Which voice was it?"],
    "duplicates": [4],
    "next": {"kind": "small_fix", "options": OPTIONS},
    "commands": [],
}
WORKER = ANSWER | {"verdict": "needs_worker", "commands": [{"subcommand": "draft", "options": ["--vertical", "--remote"]}]}
RENDERED = """<h3 dir="auto">Area</h3>
<p dir="auto">Docs</p>
<h3 dir="auto">What happened?</h3>
<p dir="auto">Hello  world <a href="https://camo.example/HIDDEN-1"><img src="https://camo.example/x" alt="HIDDEN-2" title="HIDDEN-3"
 style="max-width: 100%;"></a> <a href="https://example.com" title="HIDDEN-4" rel="nofollow">text</a></p>
<details><summary>More</summary>
<p dir="auto">inside</p>
</details>
<p dir="auto"><code class="notranslate">List&lt;int&gt;</code> and i &lt;n
<math-renderer class="js-inline-math">$\\phantom{HIDDEN-5}$</math-renderer></p>
<div class="highlight"><pre class="notranslate">explainer draft <span class="pl-k">&lt;</span>name<span class="pl-k">&gt;</span></pre></div>
<ul class="contains-task-list">
<li class="task-list-item"><input type="checkbox" aria-label="HIDDEN-6"> task</li>
</ul>
<a name="user-content-hidden-7"></a><!-- HIDDEN-8 -->
<h3 dir="auto">Output</h3>
<p dir="auto"><em>No response</em></p>"""


def read_task(done, name):
    return json.loads((done["data"] / f"{name}.json").read_text())


def test_hidden_text_doesnt_reach_the_files(start, github):  # noqa: F811
    github.answer("issues_12", an_issue(12, body="[x]: y 'HIDDEN-RAW'", body_html=RENDERED, title="Ti\u200btle\u202e\U000e0041\ufe0f"))
    done = start(task="triage", number="12", **ON)
    files = "".join(path.read_text() for path in done["data"].iterdir())
    assert "HIDDEN" not in files.upper()
    about = read_task(done, "issue")
    assert about["title"] == {"text": "Title", "cut": False} and about["author"] == "someone" and about["by_the_maintainer"] is False
    assert about["form_fields"]["Area"] == {"text": "Docs", "cut": False} and "Output" not in about["form_fields"]
    assert "Hello  world  text" in about["body"]["text"] and "```\nexplainer draft <name>\n```" in about["body"]["text"]
    assert "List<int> and i <n\n[formula]" in about["body"]["text"] and "\n- " in about["body"]["text"]
    assert done["step"]["collapsed"] is True and "inside" in about["body"]["text"]


DRAWN = """<p dir="auto">Before</p><section class="js-render-needs-enrichment render-needs-enrichment" data-type="{kind}" aria-label="HIDDEN">
  <div class="js-render-enrichment-target" data-json="HIDDEN" data-plain="HIDDEN" dir="auto">
    <div class="render-plaintext-hidden" dir="auto"><pre lang="{kind}" class="notranslate">graph TD
  %% HIDDEN
  A--&gt;B</pre></div>
  </div>
  <span class="js-render-enrichment-loader" role="presentation"><span><svg viewBox="0 0 16 16"><circle cx="8"></circle><path d="M1"/></svg>
  <span class="sr-only">HIDDEN</span></span></span>
</section><p dir="auto">After</p>"""


@pytest.mark.parametrize(
    ("kind", "word"),
    [("mermaid", "[diagram]"), ("geojson", "[map]"), ("topojson", "[map]"), ("stl", "[3D model]"), ("later", "[embedded content]")],
)
def test_a_drawing_is_left_out_as_a_whole(kind, word):
    text, _ = issues.read_page(DRAWN.replace("{kind}", kind))
    assert text.split() == ["Before", *word.split(), "After"]


@pytest.mark.parametrize(
    ("page", "text"),
    [
        ("a<later-widget>HIDDEN<br><b>HIDDEN</b><later-widget>HIDDEN</later-widget>HIDDEN</later-widget>b", "a[embedded content]b"),
        ("a<section>HIDDEN</section>b", "a[embedded content]b"),
        ('a<div data-plain="x">HIDDEN<div>HIDDEN</div>HIDDEN</div>b', "a[embedded content]b"),
        ('a<span class="x-enrichment-y">HIDDEN</span>b', "a[embedded content]b"),
        ('a<video src="x">HIDDEN</video>b', "a[video]b"),
        ("a<svg><title>HIDDEN</title><text>HIDDEN</text></svg>b", "ab"),
        ("a<later-widget><p>HIDDEN", "a[embedded content]"),
        ("<ruby>a<rp>HIDDEN <b>HIDDEN</b></rp><rt>top</rt><rp>HIDDEN</rp></ruby>b", "atopb"),
        ('a<img data-json="HIDDEN">b', "a[embedded content]b"),
        ('<section data-footnotes=""><ol><li>note</li></ol></section>', "- note"),
        ('<themed-picture><picture><source srcset="x"><img alt="HIDDEN"></picture></themed-picture>b', "b"),
        ("<p>a <img> <input> b</p><p>c</p>", "a   b\n\nc"),
    ],
)
def test_only_known_content_is_passed_on(page, text):
    assert issues.read_page(page)[0] == text


NEVER_SHOWN = "area base basefont datalist dialog head link meta noembed noframes noscript param rp script style template title".split()


@pytest.mark.parametrize("tag", NEVER_SHOWN)
def test_text_that_a_browser_never_shows_isnt_passed_on(tag):
    assert "HIDDEN" not in issues.read_page(f"<p>a<{tag}>HIDDEN</{tag}>b</p>")[0]


QUOTES = [
    ("<blockquote>\n<p>THEIRS</p>\n<p>more</p>\n</blockquote>\n<p>mine</p>", ["> THEIRS", ">", "> more", "mine"]),
    ("<blockquote><p>a</p><blockquote><p>b</p></blockquote></blockquote>c", ["> a", ">", "> > b", "c"]),
    ("<blockquote>a<br>b\u2028c<pre>d\ne</pre></blockquote>f", ["> a", "> b", "> c", "> ```", "> d", "> e", "> ```", "f"]),
    ("<blockquote><p>never ends", ["> never ends"]),
    ("<p>I say <del>this</del> <s>and</s> <strike>that</strike></p>", ["I say ~~this~~ ~~and~~ ~~that~~"]),
]


@pytest.mark.parametrize(("page", "lines"), QUOTES)
def test_quotes_and_struck_out_text_keep_their_mark(page, lines):
    assert [line for line in issues.read_page(page)[0].splitlines() if line] == lines


def test_a_quote_doesnt_look_like_the_maintainers_words(start, github):  # noqa: F811
    said = a_comment(1, "x") | {"body_html": QUOTES[0][0]}
    github.answer("issues_12_comments", [[said]])
    (item,) = read_task(start(task="triage", number="12", **ON), "maintainer-comments")
    assert "\n> more\n" in item["text"] and item["text"].endswith("\nmine")
    prompt = ask.read_prompt("triage")
    words = {issues.LEFT_OUT, *issues.EMBEDDED.values(), *issues.DRAWN.values()} - {""}
    assert "starts with `>`" in prompt and "`~~`" in prompt and all(f"`{word}`" in prompt for word in words)


def test_the_rendered_page_is_asked_for(github, monkeypatch):  # noqa: F811
    seen = []
    monkeypatch.setattr(issues, "read", lambda path, *options, **query: seen.append(options) or json.dumps(an_issue(12)).encode())
    monkeypatch.setattr(github_api, "read", lambda path, *options, **query: seen.append(options) or b"[[]]")
    issues.read_issue(12)
    issues.read_comments(12, OWNER)
    header = ("-H", "Accept: application/vnd.github.full+json")
    assert seen == [header, ("--paginate", "--slurp", *header)]


@pytest.mark.parametrize(
    "char", ["\x00", "\x1b", "\u00ad", "\u200b", "\u2066", "\u3164", "\u2800", "\ufe0f", "\ufeff", "\U000e0041", "\ue000"]
)
def test_invisible_characters_are_removed(char):
    assert issues.read_page(f"<p>a{char}b</p>")[0] == issues.clean_title(f"a{char}b") == "ab"


@pytest.mark.parametrize(("page", "collapsed"), [("<details>x</details>", True), ('<details open="">x</details>', False), (None, False)])
def test_a_collapsed_section_is_noticed(page, collapsed):
    assert issues.read_page(page)[1] is collapsed


def test_long_texts_are_cut_and_say_so(start, github):  # noqa: F811
    long = "<h3>What happened?</h3><p>" + "x" * 20_000 + "</p>"
    github.answer("issues_12", an_issue(12, body_html=long, title="y" * 256))
    github.answer("issues_12_comments", [[a_comment(1, "z" * 5000)]])
    done = start(task="triage", number="12", **ON)
    about, (said,) = read_task(done, "issue"), read_task(done, "maintainer-comments")
    for text, limit in ((about["title"], 200), (about["body"], 12_000), (about["form_fields"]["What happened?"], 2_000), (said, 4_000)):
        assert len(text["text"]) == limit and text["cut"] is True


def test_the_form_fields_are_the_ones_in_the_templates():
    import yaml

    labels = set()
    for path in (ROOT / ".github/ISSUE_TEMPLATE").glob("*.yml"):
        labels |= {item["attributes"]["label"] for item in yaml.safe_load(path.read_text())["body"]}
    assert labels == set(issues.FORM_FIELDS)


def a_comment(number, text, user=OWNER):
    return {"id": number, "user": user and {"id": user}, "created_at": when(1), "body": text, "body_html": f"<p>{text}</p>"}


def test_comments_by_others_are_only_counted(start, github):  # noqa: F811
    said = [a_comment(1, "MINE"), a_comment(2, "THEIRS", STRANGER), a_comment(3, "GONE", None), a_comment(4, "BOT", status.GITHUB_ACTIONS)]
    github.answer("issues_12_comments", [said[:2], said[2:]])
    done = start(task="triage", number="12", **ON)
    assert [item["text"] for item in read_task(done, "maintainer-comments")] == ["MINE"]
    assert done["step"]["comments_left_out"] == read_task(done, "issue")["comments_left_out"] == 2
    files = "".join(path.read_text() for path in done["data"].iterdir())
    assert not any(word in files for word in ("THEIRS", "GONE", "BOT"))


def test_the_other_issues_are_offered(start, github):  # noqa: F811
    github.answer("issues_open", [[an_issue(12, user=OWNER), an_issue(3, user=OWNER), an_issue(4, user=OWNER, pull_request={})]])
    closed = [an_issue(5, state="closed", closed_at=when(89 * 24)), an_issue(6, state="closed", closed_at=when(91 * 24))]
    github.answer("issues_closed", [closed])
    done = start(task="triage", number="12", **ON)
    assert done["step"]["offered"] == [3, 5]
    assert read_task(done, "issues") == [
        {"number": 3, "title": "Issue 3", "state": "open"},
        {"number": 5, "title": "Issue 5", "state": "closed"},
    ]


def offer_new(github, *found):  # noqa: F811
    github.answer("issues_open", [list(found)])
    for issue in found:
        github.answer(f"issues_{issue['number']}", issue)
        github.answer(f"issues_{issue['number']}_comments", [[]])


@pytest.fixture(autouse=True)
def since(monkeypatch):
    settings = ask.read_settings() | {"triage_from": when(48)[:10]}
    monkeypatch.setattr(pick, "read_settings", lambda: settings)


def test_a_new_issue_starts_only_triage(start, github):  # noqa: F811
    offer_new(github, an_issue(21), an_issue(22, hours=2))
    done = start("issues", **ON)
    assert (done["step"]["item"], done["step"]["cause"], done["step"]["task"]) == (21, "automatic", "triage")


def test_an_issue_that_is_gone_when_its_run_starts_changes_nothing(start, github):  # noqa: F811
    done = start("issues", **ON)
    assert done["code"] == 0 and done["step"] is None and "nothing to do" in done["summary"]
    offer_new(github, an_issue(21), an_issue(22, hours=2))
    (github.folder / "issues_22").unlink()
    (github.folder / "issues_21").unlink()
    done = start("issues", **ON)
    assert done["code"] == 1 and done["step"] is None and "task" not in done["output"]


def test_a_command_waits_for_its_own_run(start, github):  # noqa: F811
    github.answer("issues_comments", [[comment(1, "/bot stop")]])
    assert start("issues", **ON)["step"] is None
    assert start("schedule", **ON)["step"]["task"] == "stop"


def test_many_new_issues_start_three_triages_and_then_cost_one_call_each(start, github):  # noqa: F811
    waiting = [an_issue(number, hours=5) for number in range(21, 41)]
    offer_new(github, *waiting)
    triaged = []
    for _ in waiting:
        before = len(github.calls())
        done = start("issues", **ON)
        cost = len(github.calls()) - before
        assert done["code"] == 0
        if done["step"]:
            triaged.append(done["step"]["item"])
        github.run("success" if done["step"] else "skipped", done["step"], event="issues", actor={"id": STRANGER})
    assert triaged == [21, 22, 23] and cost == 1 and pick.FLOODED in done["summary"]
    github.answer("issues_comments", [[comment(1, "/bot triage")]])
    done = start("issue_comment", **ON)
    assert done["step"]["item"] == 12 and done["step"]["cause"] == "command" and "3 of 10" in done["summary"]


def test_the_biggest_flood_costs_one_call_too(start, github):  # noqa: F811
    offer_new(github, an_issue(21))
    github.run("skipped", event="issues", actor={"id": STRANGER})
    (run,) = github.runs["issues"]
    github.runs["issues"] = [run | {"id": number} for number in range(2000, 3000)]
    github.save_runs()
    done = start("issues", **ON)
    assert done["code"] == 0 and done["step"] is None and pick.FLOODED in done["summary"] and len(github.calls()) == 1


def test_a_failed_count_starts_no_claude_for_a_new_issue(start, github):  # noqa: F811
    offer_new(github, an_issue(21))
    (github.folder / "actions_workflows_upkeep.yml_runs_issues").unlink()
    done = start("issues", **ON)
    assert done["code"] == 1 and done["step"] is None and "task" not in done["output"] and "the count failed" in done["summary"]


def test_new_issues_by_others_are_looked_at_oldest_first(start, github):  # noqa: F811
    offer_new(github, an_issue(22, hours=2), an_issue(21, hours=3), an_issue(20, hours=9, user=OWNER))
    done = start("schedule", **ON)
    assert done["step"] == {
        **{"version": 1, "mode": "on", "bot": "triage", "task": "triage", "cause": "automatic", "claude": True, "item": 21},
        **{"state": "issue-21", "commit": HEAD, "command": None, "reason": "new_issue"},
        **{"offered": [20, 22], "comments_left_out": 0, "collapsed": False},
    }
    assert done["output"]["task"] == "triage" and {path.name for path in done["data"].iterdir()} == {
        "issue.json",
        "issues.json",
        "maintainer-comments.json",
    }


@pytest.mark.parametrize(
    "fields",
    [
        {"user": OWNER},
        {"hours": 100},
        {"pull_request": {}},
        {"user": {"id": 5, "login": "x[bot]", "type": "Bot"}},
        {"labels": [{"name": "no-bots"}]},
    ],
)
def test_other_issues_arent_looked_at(start, github, fields):  # noqa: F811
    bot = fields if type(fields.get("user")) is dict else None
    offer_new(github, an_issue(21) | bot if bot else an_issue(21, **fields))
    done = start("schedule", **ON)
    assert done["code"] == 0 and done["step"] is None


@pytest.mark.parametrize("result", status.RESULTS)
def test_an_issue_with_a_status_comment_isnt_looked_at_again(start, github, result):  # noqa: F811
    offer_new(github, an_issue(21, comments=1), an_issue(22, hours=2, comments=1))
    github.answer("issues_21_comments", [[status_comment(7, None, result=result)]])
    assert start("schedule", **ON)["step"]["item"] == 22


def test_a_status_that_cant_be_read_holds_up_only_its_issue(start, github):  # noqa: F811
    offer_new(github, an_issue(21, comments=1), an_issue(22, hours=2))
    github.answer("issues_21_comments", b"oops")
    done = start("schedule", **ON)
    assert done["step"]["item"] == 22 and pick.PASSED["unreadable"] in done["summary"]
    offer_new(github, an_issue(21, comments=1))
    github.answer("issues_21_comments", b"oops")
    done = start("schedule", **ON)
    assert done["code"] == 1 and done["step"] is None and "about new issues" in done["summary"]


def reported(issue, ident=None, **fields):
    url = f"https://api.github.com/repos/owner/repo/issues/{issue}"
    return status_comment(ident or issue + 500, None, result="done") | {"issue_url": url, "created_at": when(30)} | fields


def old_reports(github, *numbers):  # noqa: F811
    for number in numbers:
        github.answer(f"issues_{number}_comments", [[reported(number)]])
    github.answer("issues_comments", [[reported(number) for number in numbers]])


@pytest.mark.parametrize("event", ["schedule", "issues"])
@pytest.mark.parametrize("old", [1, 30])
def test_old_issues_with_a_report_cost_one_listing(start, github, event, old):  # noqa: F811
    numbers = range(100, 100 + old)
    offer_new(github, *(an_issue(number, comments=2, hours=9) for number in numbers))
    old_reports(github, *numbers)
    done = start(event, **ON)
    assert done["code"] == 0 and done["step"] is None and "Passed over" not in done["summary"]
    read = [path for path, _ in github.calls() if re.search(r"issues/\d+", path)]
    oldest = [query["since"] for path, query in github.calls() if path.endswith("issues/comments")]
    assert read == [] and oldest.count(when(9)) == 1


def test_the_listing_begins_with_the_oldest_issue_that_has_comments(start, github):  # noqa: F811
    offer_new(
        github,
        an_issue(21, hours=20, labels=[{"name": "no-bots"}], comments=1),
        an_issue(22, hours=7, comments=1),
        an_issue(23, comments=1),
    )
    old_reports(github, 22, 23)
    assert start("issues", **ON)["step"] is None
    listings = [query["since"] for path, query in github.calls() if path.endswith("issues/comments")]
    assert when(7) in listings and not {when(20), when(5)} & set(listings)


def test_an_old_issue_without_comments_doesnt_make_the_listing_longer(start, github):  # noqa: F811
    github.run(step=a_step(item=20, state="issue-20"))
    offer_new(github, an_issue(20, hours=20), an_issue(21, hours=7, comments=1))
    old_reports(github, 21)
    assert start("issues", **ON)["step"] is None
    listings = [query["since"] for path, query in github.calls() if path.endswith("issues/comments")]
    assert when(7) in listings and when(20) not in listings


def test_an_issue_with_only_other_comments_is_found_among_old_ones(start, github):  # noqa: F811
    offer_new(github, *(an_issue(number, comments=1, hours=9) for number in (21, 22, 23)), an_issue(24, comments=1))
    copied = reported(24, 900, user={"id": STRANGER})
    old_reports(github, 21, 22, 23)
    github.answer("issues_comments", [[reported(21), copied], [reported(22), reported(23)]])
    github.answer("issues_24_comments", [[copied]])
    done = start("schedule", **ON)
    assert done["step"]["item"] == 24
    assert len({path for path, _ in github.calls() if re.search(r"issues/2[123]", path)}) == 0


def test_a_report_that_the_listing_missed_isnt_triaged_again(start, github):  # noqa: F811
    offer_new(github, an_issue(21, comments=1), an_issue(22, hours=2, comments=1))
    old_reports(github, 21)
    github.answer("issues_comments", [[]])
    done = start("schedule", **ON)
    assert done["step"]["item"] == 22 and "[#21]" not in done["summary"]


@pytest.mark.parametrize("answer", [None, b"oops", b"[]", b"[[{}]]", b'{"message": "SECRET-ERROR"}'])
def test_without_the_listing_issues_with_comments_wait_and_others_dont(start, github, monkeypatch, answer):  # noqa: F811
    monkeypatch.setattr(pick, "find_commands", lambda context: [])
    offer_new(github, *(an_issue(number, comments=1) for number in (21, 22, 23)), an_issue(24, hours=2))
    (github.folder / "issues_comments").unlink()
    if answer:
        github.answer("issues_comments", answer)
    done = start("issues", **ON)
    assert done["step"]["item"] == 24 and done["summary"].count(pick.PASSED["unreadable"]) == 3
    listings = [query["since"] for path, query in github.calls() if path.endswith("issues/comments")]
    assert listings.count(when(5)) == 1 and not [path for path, _ in github.calls() if re.search(r"issues/2[123]", path)]
    offer_new(github, an_issue(21, comments=1))
    done = start("issues", **ON)
    assert done["code"] == 1 and done["step"] is None and "SECRET-ERROR" not in done["log"]
    github.answer("issues_comments", [[]])
    assert start("issues", **ON)["step"]["item"] == 21


def test_the_comments_of_waiting_issues_arent_read_at_the_limit(start, github):  # noqa: F811
    offer_new(github, an_issue(21, comments=1), an_issue(22))
    read_one = "repos/owner/repo/issues/21/comments"
    assert start("schedule", **ON)["step"]["item"] == 21
    assert read_one in [path for path, _ in github.calls()]
    for number in range(3):
        github.run(step=a_step(item=number + 1, state=f"issue-{number + 1}"))
    before = len(github.calls())
    done = start("schedule", **ON)
    assert done["code"] == 0 and done["step"] is None and "[#22]" in done["summary"] and "[#21]" not in done["summary"]
    assert read_one not in [path for path, _ in github.calls()[before:]]


def test_a_tried_issue_with_a_report_isnt_named(start, github):  # noqa: F811
    github.run(step=a_step(item=21, state="issue-21"))
    offer_new(github, an_issue(21, comments=1))
    old_reports(github, 21)
    done = start("schedule", **ON)
    assert done["code"] == 0 and "[#21]" not in done["summary"]
    github.answer("issues_comments", [[]])
    assert pick.PASSED["tried"] in start("schedule", **ON)["summary"]


def left_behind(issue, result="started", **fields):
    url = f"https://api.github.com/repos/owner/repo/issues/{issue}"
    return status_comment(issue + 50, None, result=result) | {"issue_url": url, "created_at": when(30)} | fields


def test_a_report_that_was_never_finished_is_named(start, github):  # noqa: F811
    others = [left_behind(9, "done"), left_behind(9, id=60, user={"id": STRANGER}), left_behind(9, id=61, body=None)]
    github.answer("issues_comments", [[left_behind(12), *others]])
    done = start("schedule", UPKEEP="on")
    assert done["code"] == 0 and done["step"] is None
    assert "- **Never finished:** [#12](https://github.com/owner/repo/issues/12): " in done["summary"] and "[#9]" not in done["summary"]
    assert "/bot triage" in done["summary"] and "::warning::Claude was stopped before the report was finished: #12" in done["log"]
    asked_for = [
        pick.datetime.fromisoformat(query["since"]).timestamp() for path, query in github.calls() if path.endswith("issues/comments")
    ]
    assert abs(max(asked_for) - min(asked_for) - 6 * 24 * 3600) < 5


@pytest.mark.parametrize("fields", [{"state": "closed"}, {"labels": [{"name": "no-bots"}]}])
def test_a_closed_or_stopped_issue_isnt_named(start, github, fields):  # noqa: F811
    github.answer("issues_comments", [[left_behind(12)]])
    github.answer("issues_12", an_issue(12, **fields))
    assert "Never finished" not in start("schedule", UPKEEP="on")["summary"]


def test_the_issue_of_this_run_isnt_named(start, github):  # noqa: F811
    github.answer("issues_comments", [[left_behind(12), left_behind(9)]])
    done = start(task="triage", number="12", **ON)
    assert done["step"]["item"] == 12 and "Never finished:** [#9]" in done["summary"] and "Never finished:** [#12]" not in done["summary"]


def test_an_unfinished_report_that_cant_be_read_is_a_problem(start, github):  # noqa: F811
    github.answer("issues_comments", [[left_behind(12)]])
    github.answer("issues_12", b"oops")
    done = start("schedule", UPKEEP="on")
    assert done["code"] == 1 and "reports that were never finished" in done["summary"]


def test_a_fourth_new_issue_waits_but_a_command_doesnt(start, github):  # noqa: F811
    for number in range(3):
        github.run(step=a_step(item=number + 1, state=f"issue-{number + 1}"))
    offer_new(github, an_issue(21))
    done = start("schedule", **ON)
    assert done["code"] == 0 and done["step"] is None and pick.PASSED["bot_limit"] in done["summary"]
    github.answer("issues_comments", [[comment(6, "/bot triage")]])
    done = start("issue_comment", **ON)
    assert done["step"]["task"] == "triage" and done["step"]["item"] == 12 and done["step"]["command"]["id"] == 6


@pytest.mark.parametrize(
    ("fields", "why"),
    [
        ({"pull_request": {}}, "pull_request"),
        ({"state": "closed"}, "closed"),
        ({"labels": [{"name": "no-bots"}]}, "no_bots"),
        ({"user": {"id": 5, "login": "x[bot]", "type": "Bot"}}, "by_a_bot"),
    ],
)
def test_triage_looks_only_at_open_issues_by_people(start, github, fields, why):  # noqa: F811
    github.answer("issues_12", an_issue(12) | fields)
    github.answer("issues_comments", [[comment(6, "/bot triage")]])
    for done in (start("issue_comment", **ON), start(task="triage", number="12", **ON)):
        assert done["code"] == 0 and done["step"] is None and pick.PASSED[why] in done["summary"]


def test_a_start_by_hand(start, github):  # noqa: F811
    github.answer("issues_12", an_issue(12, user=OWNER))
    done = start(task="triage", number="12", UPKEEP="on", UPKEEP_TRIAGE="dry-run")
    assert done["step"]["cause"] == "manual" and done["output"]["mode"] == "dry-run"
    offer_new(github, an_issue(21))
    done = start(task="triage", UPKEEP="on", UPKEEP_TRIAGE="dry-run")
    assert done["step"]["item"] == 21 and done["step"]["cause"] == "automatic"


@pytest.mark.parametrize("answer", [b"oops", b"{}", b"[]"])
def test_an_issue_that_cant_be_read_isnt_triaged(start, github, answer):  # noqa: F811
    github.answer("issues_12", answer)
    done = start(task="triage", number="12", **ON)
    assert done["code"] == 1 and done["step"] is None


@pytest.mark.parametrize("name", ["issues_12_comments", "issues_open", "issues_closed"])
def test_data_that_cant_be_read_is_a_problem(start, github, name):  # noqa: F811
    github.answer(name, b"oops")
    done = start(task="triage", number="12", **ON)
    assert done["code"] == 1 and done["step"] is None and "about one step from this task" in done["summary"]


def test_the_first_day_is_a_date():
    assert pick.datetime.fromisoformat(json.loads((ROOT / "scripts/bots/settings.json").read_text())["triage_from"])


@pytest.fixture
def run(github, tmp_path, monkeypatch, capfd):  # noqa: F811
    github.answer("POST_issues_12_comments", {"id": 50})
    github.answer("PATCH_issues_comments_40", {"id": 40})
    folder = tmp_path / "answer"
    folder.mkdir()

    def run(answer=None, failure=None, script=post, **fields):
        for path in folder.iterdir():
            path.unlink()
        step = a_step(**{"item": 12, "commit": HEAD} | FACTS | fields)
        (tmp_path / "step.json").write_text(json.dumps(step))
        if answer is not None:
            (folder / "answer.json").write_text(json.dumps({"task": "triage", "answer": answer}) if type(answer) is dict else answer)
        if failure is not None:
            (folder / "failure.json").write_text(json.dumps({"task": "triage", "reason": failure}))
        for name in ("GITHUB_STEP_SUMMARY", "GITHUB_OUTPUT"):
            (tmp_path / name).write_text("")
            monkeypatch.setenv(name, str(tmp_path / name))
        more = ["--answer", str(folder)] if script is post else []
        monkeypatch.setattr(sys, "argv", ["x.py", "--step", str(tmp_path / "step.json"), *more])
        before, written = len(github.calls()), len(github.writes())
        code = script.main()
        assert len(github.calls()) - before <= MOST_CALLS
        done = {"code": code, "summary": (tmp_path / "GITHUB_STEP_SUMMARY").read_text(), "log": "".join(capfd.readouterr())}
        return done | {"writes": github.writes()[written:], "output": (tmp_path / "GITHUB_OUTPUT").read_text()}

    return run


def held(github, start, run):  # noqa: F811
    github.answer("issues_comments", [[comment(6, "/bot triage")]])
    done = start("issue_comment", **ON)
    assert done["code"] == 0 and done["step"]["task"] == "held-back" and done["step"]["claude"] is False
    assert done["output"]["task"] == "held-back" and not done["data"].exists()
    fields = {name: done["step"][name] for name in ("bot", "task", "cause", "claude", "state", "command", "reason", "retry_at")}
    answer = run(script=claim, **fields)
    assert answer["code"] == 0 and not answer["output"]
    ((method, path, body),) = answer["writes"]
    assert (method, path) == ("POST", COMMENTS) and status.read_marker(body["body"])["result"] == "held_back"
    github.answer("issues_12_comments", [[{"id": 40, "user": {"id": status.GITHUB_ACTIONS}, "body": body["body"]}]])
    assert start("schedule", **ON)["step"] is None
    return done["step"]["retry_at"], body["body"]


def test_a_command_at_the_limit_gets_one_answer(github, start, run):  # noqa: F811
    for hours in (23, 21):
        github.run(step=a_step(bot="checks", task="checks"), hours=hours)
    for hours in (22, 20, *[5] * 29):
        github.run(step=a_step(bot="checks", task="checks", cause="command"), hours=hours)
    retry_at, body = held(github, start, run)
    free = pick.datetime.fromisoformat(when(-4)).timestamp()
    assert retry_at.endswith(":00Z") and 0 < pick.datetime.fromisoformat(retry_at).timestamp() - free <= 60
    assert f"on {retry_at[:10]} at {retry_at[11:16]} UTC" in body and "write the command again" in body


def test_a_command_with_a_failed_count_gets_one_answer(github, start, run):  # noqa: F811
    for number in range(30):
        github.run(step=a_step(bot="checks", task="checks", cause="command", state=f"x-{number}"), event="workflow_dispatch")
    (github.folder / "actions_workflows_upkeep.yml_runs_schedule").unlink()
    github.answer("issues_comments", [[comment(6, "/bot triage")]])
    done = start("issue_comment", **ON)
    assert done["step"]["task"] == "held-back" and done["step"]["retry_at"] is None
    fields = {name: done["step"][name] for name in ("task", "cause", "claude", "state", "command", "retry_at")}
    assert "couldn't count" in run(script=claim, **fields)["writes"][0][2]["body"]


def test_at_the_limit_an_automatic_or_manual_start_gets_no_answer(start, github):  # noqa: F811
    fill_up(github)
    offer_new(github, an_issue(21))
    for done in (start("schedule", **ON), start(task="triage", number="12", **ON)):
        assert done["step"] is None and pick.PASSED["daily_limit"] in done["summary"]


def test_a_report_is_written_into_the_one_comment(run, github):  # noqa: F811
    command = {"id": 6, "time": when(1)}
    started = status.write_marker({"version": 1, "kind": "status", "command": command, "result": "started"})
    github.answer("issues_12_comments", [[{"id": 40, "user": {"id": status.GITHUB_ACTIONS}, "body": f"{started}\nOld"}]])
    github.answer("POST_issues_12_labels", [{"name": "bug"}])
    done = run(ANSWER)
    edit, label = done["writes"]
    assert done["code"] == 0 and edit[:2] == ["PATCH", "repos/owner/repo/issues/comments/40"]
    assert label == ["POST", "repos/owner/repo/issues/12/labels", {"labels": ["bug"]}]
    body = edit[2]["body"]
    assert status.read_marker(body)["result"] == "done" and status.read_marker(body)["command"] == command and "Old" not in body
    for part in ("Claude wrote this", "Nothing was run", "The maintainer decides", "Which voice was it?", "Possibly the same as:** #4"):
        assert part in html.unescape(body)
    assert f"https://github.com/owner/repo/blob/{HEAD}/explainer/voice.py?plain=1#L3" in body
    assert "1. Check it first **(recommended)**\n2. Do nothing\n" in body
    assert body.rstrip().splitlines()[-1].startswith("**For the maintainer:** `/bot triage`")
    assert "The pace is wrong" in done["summary"]
    assert done["log"] == "The status comment on #12 is written, and the label `bug` is added.\n"


def test_a_new_comment_still_answers_the_command(run):
    command = {"id": 6, "time": when(1)}
    ((method, path, body), *_) = run(ANSWER, cause="command", command=command)["writes"]
    assert (method, path) == ("POST", COMMENTS) and status.read_marker(body["body"])["command"] == command


def test_a_line_that_doesnt_exist_isnt_linked(run):
    last = len((ROOT / "CONTRIBUTING.md").read_text().splitlines())
    for line, linked in ((last, True), (last + 1, False)):
        done = run(place("CONTRIBUTING.md", line))
        link = f"[CONTRIBUTING.md](https://github.com/owner/repo/blob/{HEAD}/CONTRIBUTING.md)"
        body = html.unescape(done["writes"][0][2]["body"]).replace("\u200b", "")
        assert (link in body) != linked and (f"CONTRIBUTING.md?plain=1#L{line})" in body) == linked and (f"line {line}" in body) == linked


@pytest.mark.parametrize(("content", "lines"), [(b"", 0), (b"a", 1), (b"a\n", 1), (b"a\nb", 2)])
def test_the_lines_of_a_file_are_counted(monkeypatch, content, lines):
    monkeypatch.setattr(triage, "git", lambda *_, **__: content)
    assert triage.count_lines(ROOT, HEAD, "x") == lines


def test_a_dry_run_writes_only_the_summary(run, github):  # noqa: F811
    done = run(ANSWER, mode="dry-run")
    assert done["code"] == 0 and not github.calls() and "The pace is wrong" in done["summary"] and "dry run" in done["summary"]
    assert run(None, "turn_limit", mode="dry-run")["code"] == 1 and not github.calls()


def test_what_wasnt_read_or_shown_is_said():
    text = triage.render(ANSWER, a_step(**FACTS), "owner/repo", LENGTHS)
    assert "Not read" not in text and "collapsed" not in text and "```" not in text
    text = triage.render(ANSWER, a_step(**FACTS | {"comments_left_out": 3, "collapsed": True}), "owner/repo", LENGTHS)
    assert "**Not read:** 3 comments by other people." in text and "Open it before you use a command" in text


@pytest.mark.parametrize("reason", ask.REASONS)
def test_a_failure_is_explained(run, reason):
    done = run(None, reason)
    ((_, path, body),) = done["writes"]
    assert done["code"] == 1 and path == COMMENTS and post.WHY[reason] in body["body"]
    assert status.read_marker(body["body"])["result"] == "failed" and "actions/runs/1000" in body["body"]


@pytest.mark.parametrize("failure", [None, "SECRET-MADE-UP"])
def test_a_missing_or_unknown_reason_is_another_reason(run, failure):
    done = run(None, failure)
    assert post.WHY["other"] in done["writes"][0][2]["body"] and "SECRET" not in done["summary"] + done["log"]


def changed(**fields):
    return ANSWER | fields


def command(subcommand, *options):
    return WORKER | {"commands": [{"subcommand": subcommand, "options": list(options)}]}


def place(path, line=1):
    return changed(evidence=[{"path": path, "line": line, "text": "x"}])


REFUSED = [
    changed(more="x"),
    {name: value for name, value in ANSWER.items() if name != "missing"},
    changed(kind="spam"),
    changed(verdict="done"),
    changed(verdict="security"),
    changed(summary="\u200b"),
    changed(summary="x" * 601),
    changed(duplicates=[7]),
    changed(duplicates=[4, 4]),
    changed(duplicates=[3, 4, 5, 6]),
    changed(missing=["x"] * 6),
    changed(kind="feature"),
    changed(next={"kind": "maintainer", "options": [OPTIONS[1]]}),
    changed(next={"kind": "maintainer", "options": [OPTIONS[0], OPTIONS[0]]}),
    changed(commands=WORKER["commands"]),
    *(place(path) for path in ("made/up.py", "../secret", "/etc/passwd", "./README.md", "explainer", "task/issue.json", ".git/config")),
    place("README.md", 0),
    place("README.md", 10**8),
    changed(evidence=ANSWER["evidence"] * 6),
    command("draft", "--remote; rm -rf ~"),
    command("draft", "$(id)"),
    command("draft", "--remote\nid"),
    command("draft; id"),
    command("draft $(id)"),
    command("draft\nid"),
    command("setup", "--gpu"),
    command("setup"),
    command("setup", "--check", "--remote"),
    command("render"),
    command("finish"),
    command("sheet", "--remote"),
    command("narrate", "--publish"),
    command("draft", "--live"),
    command("draft", "--vertical", "--landscape"),
    command("draft", "--remote", "--remote"),
    WORKER | {"commands": WORKER["commands"] * 4},
    changed(summary=f"It says {'ghp_' + 'a1B2' * 9}"),
    "oops",
    "[]",
    json.dumps({"task": "fix", "answer": ANSWER}),
    json.dumps({"task": "triage", "answer": ANSWER, "more": 1}),
    json.dumps({"task": "triage", "answer": []}),
]


@pytest.mark.parametrize("answer", REFUSED)
def test_a_wrong_answer_is_refused(run, answer):
    done = run(answer)
    ((_, _, body),) = done["writes"]
    assert done["code"] == 1 and post.WHY["unusable_answer"] in body["body"] and "The pace is wrong" not in done["summary"]


OTHER_KEY = "ghp_" + "a1B2" * 9


def test_a_credential_is_looked_for_in_the_answer_and_in_the_report(run, tmp_path, monkeypatch):
    path = tmp_path / "leak.json"
    path.write_text(json.dumps({"task": "triage", "answer": changed(summary=f"It says {OTHER_KEY}")}))
    with pytest.raises(ValueError, match="credential"):
        post.read_answer(path, a_step(commit=HEAD, **FACTS))
    monkeypatch.setattr(triage, "render", lambda *_: f"It says {OTHER_KEY}")
    done = run(ANSWER)
    assert done["code"] == 1 and OTHER_KEY not in json.dumps(done) and post.WHY["unusable_answer"] in done["summary"]


@pytest.mark.parametrize(
    ("chosen", "line"),
    [
        (("draft", "--vertical", "--remote"), "uv run explainer draft <name> --vertical --remote"),
        (("sheet",), "uv run explainer sheet <name>"),
        (("narrate", "--names-only"), "uv run explainer narrate <name> --names-only"),
        (("setup", "--check"), "uv run explainer setup --check"),
    ],
)
def test_code_builds_the_commands(run, chosen, line):
    body = run(command(*chosen))["writes"][0][2]["body"]
    assert f"```bash\n{line}\n```" in body
    assert ("Replace `<name>`" in body) == ("<name>" in line)


def test_the_commands_exist_and_the_schema_lists_the_same():
    parsers = app.build_parser()[1]
    for name, options in triage.SUBCOMMANDS.items():
        known = {option for action in parsers[name]._actions for option in action.option_strings}
        assert set(options) <= known, name
    listed = ask.read_schema("triage")["properties"]["commands"]["items"]["properties"]
    assert listed["subcommand"]["enum"] == list(triage.SUBCOMMANDS)
    assert set(listed["options"]["items"]["enum"]) == {option for options in triage.SUBCOMMANDS.values() for option in options}


def test_every_value_has_its_words():
    known = ask.read_schema("triage")["properties"]
    assert set(known["kind"]["enum"]) == set(triage.KINDS) and set(triage.LABELS) == set(triage.KINDS) - {"other"}
    assert set(known["verdict"]["enum"]) == set(triage.VERDICTS)
    assert set(known["next"]["properties"]["kind"]["enum"]) == set(triage.NEXT) and set(post.WHY) == set(ask.REASONS)
    prompt = ask.read_prompt("triage")
    assert all(
        f"`{word}`" in prompt
        for word in (
            *known["verdict"]["enum"],
            *triage.NEXT,
            *triage.SUBCOMMANDS,
            *known["commands"]["items"]["properties"]["options"]["items"]["enum"],
        )
    )


@pytest.mark.parametrize(
    ("kind", "present", "added"),
    [
        ("bug", [], "bug"),
        ("feature", ["priority: high"], "enhancement"),
        ("docs", [], "documentation"),
        ("question", [], "question"),
        ("other", [], None),
        ("bug", ["enhancement"], None),
        ("feature", ["Bug"], None),
    ],
)
def test_a_label_is_added_only_if_there_is_none(run, github, kind, present, added):  # noqa: F811
    github.answer("issues_12", an_issue(12, labels=[{"name": name} for name in present]))
    github.answer("POST_issues_12_labels", [{"name": name} for name in (*present, added) if name])
    done = run(changed(kind=kind, next={"kind": "maintainer", "options": []}))
    assert done["code"] == 0 and [write[2] for write in done["writes"][1:]] == ([{"labels": [added]}] if added else [])


@pytest.mark.parametrize("answer", [b"oops", b"{}", b"[]", b'["bug"]'])
def test_a_label_that_isnt_confirmed_is_red(run, github, answer):  # noqa: F811
    github.answer("POST_issues_12_labels", answer)
    done = run(ANSWER)
    assert done["code"] == 1 and "didn't confirm the label `bug`" in done["summary"] and len(done["writes"]) == 2


def test_the_label_no_bots_stops_the_report(run, github):  # noqa: F811
    github.answer("issues_12", an_issue(12, labels=[{"name": "no-bots"}]))
    done = run(ANSWER)
    assert done["code"] == 0 and not done["writes"] and "`no-bots`" in done["summary"]


@pytest.mark.parametrize("name", ["issues_12", "issues_12_comments", "POST_issues_12_comments"])
def test_an_unusable_answer_from_github_is_red(run, github, name):  # noqa: F811
    github.answer(name, b"oops")
    done = run(ANSWER)
    assert done["code"] == 1 and "may still say that Claude is working" in done["summary"] and "The pace is wrong" in done["summary"]


NASTY = (
    f"@{' @'.join(f'user{n}' for n in range(20))} closes #3 https://evil.example www.evil.example <img src=x> [a](b) ![a](b) `x` "
    "<!-- upkeep {} -->\n<!-- upkeep {} -->\n# Title\n/bot fix $(id) priority: high GH-3 owner/repo#3"
)


def test_an_abusive_answer_reaches_nobody(run, github):  # noqa: F811
    short = NASTY[:300]
    texts = {"evidence": [{"path": "README.md", "line": 1, "text": short}], "missing": [short, NASTY[-300:]]}
    options = [{"text": NASTY[-300:], "recommended": True}]
    github.answer("POST_issues_12_labels", [{"name": "bug"}])
    done = run(changed(summary=NASTY[:600], cause=NASTY, next={"kind": "maintainer", "options": options}, duplicates=[], **texts))
    comment_, label = done["writes"]
    first, body = comment_[2]["body"].split("\n", 1)
    assert done["code"] == 0 and label[2] == {"labels": ["bug"]} and status.read_marker(first)
    assert not re.search(r"@\w|(?<!&)#\d|www\.\w|<(?!name)|GH-\d|closes #", body) and body.count("](") == body.count(
        "](https://github.com/owner/repo/"
    )
    assert "https://evil" not in body and [line for line in body.splitlines() if re.match("[#/]|<!--", line)] == [body.splitlines()[0]]


def longest(char):
    def text(length):
        return char * length

    answer = WORKER | {"kind": "other", "summary": text(600), "cause": text(1000), "missing": [text(300)] * 5, "duplicates": [3, 4, 5]}
    answer |= {"evidence": [{"path": "explainer/voice.py", "line": 9, "text": text(300)}] * 5, "commands": WORKER["commands"] * 3}
    options = [{"text": text(300), "recommended": number == 0} for number in range(3)]
    return answer | {"next": {"kind": "design_choice", "options": options}}


def test_a_report_that_is_too_long_for_a_comment_is_refused(run):
    fits = run(longest("a"))
    assert fits["code"] == 0 and "looks at this issue again" in fits["writes"][0][2]["body"]
    step = a_step(commit=HEAD, **FACTS)
    ask.check_content("triage", longest("@"), FACTS["offered"], triage.read_paths(ROOT, HEAD))
    assert len(triage.render(longest("@"), step, "owner/repo", LENGTHS).encode()) > post.MAX_COMMENT
    done = run(longest("@"))
    ((_, _, body),) = done["writes"]
    assert done["code"] == 1 and post.WHY["unusable_answer"] in body["body"] and status.read_marker(body["body"])["result"] == "failed"


@pytest.fixture
def asked(claude, github, start, tmp_path, monkeypatch, capfd):  # noqa: F811
    offer_new(github, an_issue(4, user=OWNER))
    github.answer("issues_12", an_issue(12, body_html="<p>SECRET-ISSUE</p>"))
    data = start(task="triage", number="12", **ON)["data"]
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", TOKEN)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")

    def asked(answer):
        claude.will_say(answered(answer))
        out = tmp_path / "answered"
        monkeypatch.setattr(sys, "argv", ["ask.py", "--task", "triage", "--commit", HEAD, "--data", str(data), "--out", str(out)])
        code = ask.main()
        (path,) = out.iterdir()
        return code, path.name, json.loads(path.read_text()), "".join(capfd.readouterr())

    return asked


def test_claude_gets_the_issue_only_as_files(asked, claude):  # noqa: F811
    code, name, written, shown = asked(ANSWER)
    assert (code, name, written) == (0, "answer.json", {"task": "triage", "answer": ANSWER})
    (call,) = claude.calls
    assert "SECRET-ISSUE" in call["files"]["task/issue.json"] and "SECRET-ISSUE" not in shown
    assert "SECRET-ISSUE" not in json.dumps([call["args"], call["prompt"], call["env"]])


@pytest.mark.parametrize("answer", [place("made/up.py"), changed(duplicates=[9]), command("render"), changed(missing=["x"] * 6)])
def test_ask_already_refuses_a_wrong_answer(asked, answer):
    assert asked(answer)[:3] == (1, "failure.json", {"task": "triage", "reason": "unusable_answer"})


def test_post_runs_as_the_workflow_starts_it(github, tmp_path):  # noqa: F811
    import yaml

    job = yaml.safe_load((ROOT / ".github/workflows/upkeep.yml").read_text())["jobs"]["post"]
    for folder, name, content in (
        ("step", "step.json", a_step(mode="dry-run", commit=HEAD, **FACTS)),
        ("answer", "answer.json", {"task": "triage", "answer": ANSWER}),
    ):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / name).write_text(json.dumps(content))
    env = os.environ | {"RUNNER_TEMP": str(tmp_path), "GITHUB_STEP_SUMMARY": str(tmp_path / "summary")}
    done = subprocess.run(["bash", "-eo", "pipefail", "-c", job["steps"][-1]["run"]], cwd=ROOT, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "The pace is wrong" in (tmp_path / "summary").read_text()


@pytest.mark.parametrize("step", [a_step(), a_step(task="fix", **FACTS), a_step(item=None, **FACTS), {}])
def test_a_step_without_a_report_writes_nothing(run, github, tmp_path, step):  # noqa: F811
    run(ANSWER, mode="dry-run")
    (tmp_path / "step.json").write_text(json.dumps(step))
    assert post.main() == 1 and not github.writes()
