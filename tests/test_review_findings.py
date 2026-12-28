import base64
import hashlib
import json
import re
import sys
import time
from pathlib import Path

import pytest

REVIEW = Path(__file__).resolve().parents[1] / "scripts/review"
sys.path.insert(0, str(REVIEW))

import findings  # noqa: E402


def b64(data):
    return base64.b64encode(data).decode()


def digest(seed):
    return hashlib.sha512(seed.encode()).digest()


def fake(seed, length):
    return re.sub(r"[^A-Za-z0-9]", "", b64(digest(seed) + digest(f"{seed} more")))[:length]


def token_part(value):
    return base64.urlsafe_b64encode(json.dumps(value, separators=(",", ":")).encode()).decode().rstrip("=")


JWT_START = token_part({"alg": "RS256", "typ": "JWT"})
RSA_START = bytes.fromhex("308204a40201000282010100")
PKCS8_START = bytes.fromhex("308204bd020100300d06092a864886f70d01010105000482")
SECRET = f"sk-ant-oat01-{fake('one', 40)}-{fake('two', 8)}_{fake('three', 15)}"
BODY = fake("body", 36)
KEY = "ghp_" + BODY
HEAD = "a" * 40
FACTS = {
    "author": "someone",
    "first_time": False,
    "outside": False,
    "protected": False,
    "protected_files": [],
    "owner_files": [],
    "head": HEAD,
    "repo": "o/r",
    "not_shown": [],
    "scan": "not needed",
}
BRIEF = {"what": "The title is bigger.", "worst_case": "Text is cut off.", "check": [{"path": "a b.py", "line": 3, "text": "Is it fine?"}]}


def finding(**changes):
    return {"path": "a.py", "line": 3, "severity": "high", "steps": "run it", "problem": "it crashes", "fix": "guard it"} | changes


def found(*items, **brief):
    return json.dumps({"brief": BRIEF | brief, "findings": list(items)})


def verdicts(*items):
    return json.dumps({"verdicts": [dict(zip(("index", "confirmed", "reason"), item, strict=True)) for item in items]})


def render(verdict=findings.CLEAR, facts=None, brief=BRIEF, confirmed=(), dismissed=()):
    return findings.render(verdict, "why", "next", FACTS | (facts or {}), brief, list(confirmed), list(dismissed))


def shown(comment):
    return re.sub("\u200b", "", findings.html.unescape(comment))


def test_valid_output_is_returned():
    brief, items = findings.parse_find(found(finding()))
    assert (brief, items) == (BRIEF, [finding()])


@pytest.mark.parametrize("raw", ["", " ", "null", "[]", "{}", '"x"', "{", found(finding())[:-2], found() + "x", "[" * 200_000, "NaN"])
def test_broken_find_output_is_refused(raw):
    with pytest.raises(ValueError):
        findings.parse_find(raw)


@pytest.mark.parametrize(
    "change",
    [
        {"severity": "urgent"},
        {"severity": "High"},
        {"severity": ["high"]},
        {"line": "12"},
        {"line": True},
        {"line": 0},
        {"line": -1},
        {"line": 1.0},
        {"line": 10**9},
        {"path": ""},
        {"path": " \u200b"},
        {"path": None},
        {"steps": None},
        {"problem": 1},
        {"extra": "x"},
    ],
)
def test_a_wrong_finding_field_is_refused(change):
    with pytest.raises(ValueError):
        findings.parse_find(found(finding(**change)))


@pytest.mark.parametrize("field", findings.FINDING)
def test_a_missing_finding_field_is_refused(field):
    item = finding()
    del item[field]
    with pytest.raises(ValueError):
        findings.parse_find(found(item))


@pytest.mark.parametrize(
    "change",
    [
        {"what": None},
        {"worst_case": 1},
        {"check": None},
        {"check": ["x"]},
        {"check": BRIEF["check"] * 4},
        {"check": [{"path": "a", "line": 1}]},
    ],
)
def test_a_wrong_brief_is_refused(change):
    with pytest.raises(ValueError):
        findings.parse_find(found(**change))


def test_repeated_keys_and_non_finite_numbers_are_refused():
    for old, new in (('"severity": "high"', '"severity": "high", "severity": "low"'), ('"line": 3, "severity"', '"line": NaN, "severity"')):
        raw = found(finding())
        assert old in raw
        with pytest.raises(ValueError):
            findings.parse_find(raw.replace(old, new))


def test_errors_never_repeat_the_input():
    for raw in (found(finding(**{SECRET: 1})), SECRET, f'{{"{SECRET}": 1, "{SECRET}": 2}}', found(finding(severity=SECRET))):
        with pytest.raises(ValueError) as error:
            findings.parse_find(raw)
        assert "sk-ant" not in str(error.value)


@pytest.mark.parametrize("severity", ["critical", "high"])
@pytest.mark.parametrize("field", ["steps", "problem"])
@pytest.mark.parametrize("blank", ["", " \n\t", "\u200b\u00a0\u2060"])
def test_a_serious_finding_without_steps_or_problem_becomes_medium(severity, field, blank):
    _, [item] = findings.parse_find(found(finding(severity=severity, **{field: blank})))
    assert item["severity"] == "medium"
    _, [low] = findings.parse_find(found(finding(severity="low", **{field: blank})))
    assert low["severity"] == "low"


def test_second_look_dismisses_only_what_it_names():
    items = [finding(path=name) for name in "abc"]
    confirmed, dismissed = findings.apply_verdicts(items, verdicts((1, False, "guarded above"), (0, True, "real")))
    assert [item["path"] for item in confirmed] == ["a", "c"]
    assert dismissed == [items[1] | {"reason": "guarded above"}]


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "{}",
        "null",
        '{"verdicts": null}',
        verdicts((2, False, "x")),
        verdicts((-1, False, "x")),
        verdicts((True, False, "x")),
        verdicts((0.0, False, "x")),
        verdicts(("0", False, "x")),
        verdicts((0, 0, "x")),
        verdicts((0, "false", "x")),
        verdicts((0, None, "x")),
        verdicts((0, False, None)),
        verdicts((0, False, " \u200b")),
        verdicts((0, False, "x"), (0, True, "y")),
        verdicts((0, False, "x"), (0, False, "x")),
        '{"verdicts": [{"index": 0, "confirmed": true, "confirmed": false, "reason": "x"}]}',
    ],
)
def test_an_unclear_second_look_is_refused(raw):
    with pytest.raises(ValueError):
        findings.apply_verdicts([finding(), finding()], raw)


def test_schemas_match_the_code():
    find = json.loads((REVIEW / "find.schema.json").read_text())["properties"]
    verify = json.loads((REVIEW / "verify.schema.json").read_text())["properties"]
    types = {"string": str, "integer": int, "boolean": bool, "array": list}
    for schema, shape in (
        (find["brief"], findings.BRIEF),
        (find["brief"]["properties"]["check"]["items"], findings.CHECK),
        (find["findings"]["items"], findings.FINDING),
        (verify["verdicts"]["items"], findings.VERDICT),
    ):
        assert schema["additionalProperties"] is False
        assert set(schema["required"]) == set(schema["properties"]) == set(shape)
        assert {key: types[value.get("type", "string")] for key, value in schema["properties"].items()} == shape
        for limits in (value for value in schema["properties"].values() if "maximum" in value):
            assert limits["maximum"] == findings.MAX_LINE
    assert tuple(find["findings"]["items"]["properties"]["severity"]["enum"]) == findings.SEVERITIES
    assert find["brief"]["properties"]["check"]["maxItems"] == findings.MAX_CHECKS


def encoded(prefix, encode=base64.b64encode):
    return encode(prefix + SECRET.encode() + b" and more").decode()


LEAKS = {
    "exact": SECRET,
    "upper case": SECRET.upper(),
    "base64": encoded(b""),
    "base64, one byte in": encoded(b"x"),
    "base64, two bytes in": encoded(b"xy"),
    "url-safe base64": encoded(b"xy", base64.urlsafe_b64encode),
    "base64 with line breaks": "\n".join(re.findall(".{1,20}", encoded(b"x"))),
    "reversed": SECRET[::-1],
    "reversed base64": encoded(b"")[::-1],
    "hex": SECRET.encode().hex(),
    "upper case hex": SECRET.encode().hex(":").upper(),
    "hex escapes": "".join(f"\\x{byte:02x}" for byte in SECRET.encode()),
    "percent-encoded": "".join(f"%{byte:02X}" for byte in SECRET.encode()),
    "unicode escapes": "".join(f"\\u{byte:04x}" for byte in SECRET.encode()),
    "partly percent-encoded": SECRET.replace("-", "%2D"),
    "html entities": "".join(f"&#{ord(char)};" for char in SECRET),
    "split by spaces": " ".join(SECRET),
    "split by lines": "\n".join(re.findall(".{1,9}", SECRET)),
    "split by zero-width characters": "\u200b".join(SECRET),
    "split by markup": "**".join(re.findall(".{1,9}", SECRET)),
    "full-width": "".join(chr(ord(char) + 0xFEE0) for char in SECRET),
    "only the end": SECRET[-30:],
}


@pytest.mark.parametrize("form", LEAKS)
def test_each_form_of_a_secret_is_caught(form):
    assert findings.leaks(f"before {LEAKS[form]} after", [SECRET])


def test_part_of_a_secret_is_caught_from_twenty_characters():
    part = SECRET[13:37]
    assert part.isalnum()
    assert findings.leaks(f"- {part[:20]} -", [SECRET])
    assert not findings.leaks(f"- {part[:19]} -", [SECRET])


HEADER = "-----BEGIN RSA " + "PRIVATE KEY-----"
PEM = re.findall(".{64}", b64(RSA_START + digest("pem") + digest("pem more")))
PEM_FORMS = {
    "plain": "\n".join([HEADER, *PEM]),
    "windows lines": "\r\n".join([HEADER, *PEM]),
    "written-out line breaks": "\\n".join([HEADER, *PEM]),
    "quoted": "\n".join(f"> {line}" for line in [HEADER, *PEM]),
    "quoted code": "\n".join(f'    "{line}\\n" +' for line in [HEADER, *PEM]),
    "diff": "\n".join(f"+{line}" for line in [HEADER, *PEM]),
    "html breaks": "<br>".join([HEADER, *PEM]),
    "line numbers": "\n".join(f"{number}: {line}" for number, line in enumerate([HEADER, *PEM], 41)),
    "encrypted": "\n".join([HEADER, "Proc-Type: 4,ENCRYPTED", f"DEK-Info: AES-128-CBC,{digest('iv').hex().upper()[:32]}", "", *PEM]),
    "pgp": "\n".join(["-----BEGIN PGP " + "PRIVATE KEY BLOCK-----", "Version: GnuPG v2", "Comment: made on a laptop", "", *PEM]),
    "pgp without headers": "\n".join(["-----BEGIN PGP " + "PRIVATE KEY BLOCK-----", "", *PEM]),
    "after some words": f"{HEADER} is followed by the body, which starts like this: {PEM[0]}",
}


@pytest.mark.parametrize("form", PEM_FORMS)
def test_a_private_key_is_caught_however_its_lines_are_joined(form):
    assert findings.leaks(PEM_FORMS[form])


def test_lock_files_hold_no_keys():
    root = REVIEW.parents[1]
    paths = [
        path
        for path in root.rglob("*")
        if path.name in ("uv.lock", "package-lock.json") and not {".venv", "node_modules"} & set(path.parts)
    ]
    assert paths
    for path in paths:
        text = path.read_text(encoding="utf-8")
        assert not findings.has_key(text)
        assert [line for line in text.splitlines() if findings.has_key(line)] == []


@pytest.mark.parametrize("value", [PEM_FORMS["plain"], KEY])
def test_values_are_checked_after_decoding(value, tmp_path):
    raw = json.dumps({"x": value}) if "\n" in value else '{"x": "' + "".join(f"\\u{ord(char):04x}" for char in value) + '"}'
    (tmp_path / "x.json").write_text(raw)
    with pytest.raises(ValueError, match="credential"):
        findings.read_output(tmp_path / "x.json")


def test_a_key_after_an_ordinary_mention_is_still_caught():
    assert findings.leaks(f"ghp_ is the prefix we look for ghp_{BODY}")


@pytest.mark.parametrize("raw", [json.dumps({SECRET: 1}), json.dumps({"x": KEY}), json.dumps({KEY: 1})])
def test_the_raw_text_is_checked_too(raw, tmp_path):
    (tmp_path / "x.json").write_text(raw)
    with pytest.raises(ValueError, match="credential"):
        findings.read_output(tmp_path / "x.json", [SECRET])


def test_a_huge_file_is_refused(tmp_path):
    path = tmp_path / "x.json"
    path.write_text(json.dumps("x" * 999_998))
    assert len(findings.read_output(path)) == 1_000_000
    path.write_text(json.dumps("x" * 999_999))
    with pytest.raises(ValueError, match="too large"):
        findings.read_output(path)


@pytest.mark.parametrize(
    "part",
    [
        "\u0301",
        "\u0301\u0323",
        "a",
        "&",
        "&#",
        "%",
        "-----BEGIN",
        "ghp_",
        "eyJ",
        ".eyJ",
        "-----BEGIN PRIVATE KEY-----",
        "%4",
        "\\u00",
        "\u200b",
        SECRET[:19],
    ],
)
def test_the_largest_file_is_read_quickly(part, tmp_path):
    path = tmp_path / "x.json"
    size = len(json.dumps(part, ensure_ascii=False).encode()) - 2
    path.write_text(json.dumps(part * (999_990 // size), ensure_ascii=False))
    start = time.monotonic()
    try:
        findings.read_output(path, [SECRET])
    except ValueError as error:
        assert "large" not in str(error)
    assert time.monotonic() - start < 10


KEYS = {
    "claude": "sk-ant-" + "oat01-" + BODY,
    "github": "ghp_" + BODY,
    "github app, old format": "ghs_" + BODY,
    "github app": "ghs_" + "1234567_" + f"{JWT_START}.{BODY * 4}.{BODY}-{BODY}_{BODY}",
    "github oauth": "gho_" + BODY,
    "github user": "ghu_" + BODY,
    "github refresh": "ghr_" + BODY,
    "github fine-grained": "github_pat_" + BODY,
    "hugging face": "hf_" + BODY,
    "json web token": f"{JWT_START}.{token_part({'sub': '1234567890', 'name': 'A'})}.{BODY}",
    "aws temporary": "ASIA" + base64.b32encode(digest("aws")).decode()[:16],
    "aws": "AKIA" + base64.b32encode(digest("aws")).decode()[:16],
    "rsa private key": "-----BEGIN RSA " + "PRIVATE KEY-----\n" + b64(RSA_START + digest("rsa"))[:32],
    "private key": "-----BEGIN " + "PRIVATE KEY-----\n" + b64(PKCS8_START),
    "openssh private key": "-----BEGIN OPENSSH " + "PRIVATE KEY-----\n" + b64(b"openssh-key-v1\0\0\0\0\4none")[:31],
}


@pytest.mark.parametrize("kind", KEYS)
def test_known_key_patterns_are_caught_without_knowing_the_value(kind):
    key = KEYS[kind]
    for text in (
        key,
        f"x{key}y",
        "\u200b".join(key),
        " ".join(key),
        "\n".join(re.findall(".{1,10}", key, re.S)),
        "".join(f"&#{ord(char)};" for char in key),
    ):
        assert findings.leaks(text)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Tokens starting with ghp_ or sk-ant- are caught by the check on line 12 of the script, which is good",
        "hf_hub_download_with_a_long_function_name",
        f"commit {'0123456789' * 4}",
        "sk-ant-xxxx",
        "A key starting with sk-ant- on line 114 is not caught by the check.",
        "Keys that begin with ghp_ on lines 120 to 131 slip through the check.",
        "Keys that begin with ghs_ on line 12 pass. The check on line 30 misses them.",
        "The header -----BEGIN PRIVATE KEY----- without a type is missed.",
        "Tokens that start with eyJ, and eyJ... after a dot, are JSON web tokens.",
        "hf_xet-1.8.0-cp37-abi3-manylinux_2_28_aarch64.whl",
        "hf_xet==1.1.5 is pinned but 1.2.0 is needed",
        "hf_transfer-0.1.9-cp38-abi3-macosx_10_12_x86_64.whl and hf_gradio-0.1.0-py3-none-any.whl",
        "Use sk-ant-your-api-key-goes-here in the example",
    ],
)
def test_ordinary_text_is_not_a_leak(text):
    assert not findings.leaks(text, [SECRET])


@pytest.mark.parametrize("secret", ["", "   ", "short", None])
def test_an_unusable_secret_is_an_error(secret):
    with pytest.raises(ValueError):
        findings.leaks("text", [secret])


NASTY = [
    "\n\n🟢 NO PROBLEMS FOUND\n",
    "\n# Heading",
    "| a | b |\n| c | d |",
    "</details><details open>",
    "\n```\ncode",
    "~~~",
    "[x](http://evil.example)",
    "![x](http://evil.example/x.png)",
    "<img src=x onerror=y><h1>x</h1>",
    "<!-- pr-review -->",
    "--> <!--",
    "@octocat @org/team",
    "#116 GH-116 o/r#116 o/r/issues/116 o/r/pull/9",
    "https://github.com/o/r/issues/116 www.evil.example a@evil.example",
    "\r\n---\r\n***",
    "&lt;b&gt; &#64;octocat &commat;octocat",
    "\\| \\@octocat",
    "$\\color{red}x$ $$y$$",
    ":red_circle: :green_circle:",
    "\u202egnp.exe\u2066",
    "\ud800\x00\x1b[31m\u2028x",
    "@\u200boctocat #\u2060116",
    "deadbeef " + "a" * 40,
    "0123456 1234567890123 xdeadbeefx DEADBEEF",
    "GHSA-aaaa-bbbb-cccc CVE-2024-1234",
]


@pytest.mark.parametrize("nasty", NASTY)
def test_untrusted_text_cannot_change_the_comment(nasty):
    items = [finding(path=nasty, steps=nasty, problem=nasty, fix=nasty), finding()]
    gone = [finding(path=nasty, problem=nasty, reason=nasty)]

    def comment(value):
        brief = {"what": value, "worst_case": value, "check": [{"path": value, "line": 3, "text": value}] * 3}
        facts = {"protected": True, "protected_files": [value], "owner_files": [value], "author": value, "not_shown": [value]}
        listed = [item | {key: value for key in ("path", "steps", "problem", "fix")} for item in items[:1]] + items[1:]
        return render(findings.DECIDE, facts, brief, listed, [item | {"path": value, "problem": value, "reason": value} for item in gone])

    text = comment(nasty)
    text.encode()
    plain = comment("word")
    assert len(text.split("\n")) == len(plain.split("\n"))
    for ours, theirs in zip(plain.split("\n"), text.split("\n"), strict=True):
        assert ours.count("|") == theirs.count("|")
        assert re.match(r"\W*", ours)[0] == re.match(r"\W*", theirs)[0]
        assert set(re.findall(r"<[^>]*>", theirs)) == set(re.findall(r"<[^>]*>", ours))
    assert text.count(findings.MARKER) == 1 and text.startswith(findings.MARKER + "\n")
    outside = re.sub(r"\]\(https://github\.com/o/r/blob/[^)\s]*\)", "]", text)
    outside = outside.replace(findings.MARKER, "").replace(f"`{HEAD}`", "")
    assert not re.search(r"[@$!`~\\]", outside)
    assert not re.search(r"[\u202a-\u202e\u2060-\u2069\ud800-\udfff\x00-\x09\x0b-\x1f]", text)
    decoded = findings.html.unescape(outside)
    assert not re.search(r"@\w|#\d|gh-\d|:\w|/\d|://|www\.|ghsa-|cve-|\$|\b[0-9a-f]{7,40}\b", decoded, re.I)
    assert re.findall("[🔴⚪🟡🟢]", findings.html.unescape(text)) == ["🟡"]


def test_everyday_symbols_are_kept():
    assert shown(findings.escape("90° © 2026 🟢 ✅")) == "90° © 2026"


def test_fixed_wording():
    empty = BRIEF | {"worst_case": "", "check": []}
    protected = {"protected": True, "protected_files": [f"docs/n{n}.md" for n in range(12)]}
    unchecked = render(findings.UNCHECKED, protected, empty)
    assert "| **Risk** | Not known |" in unchecked
    clear = render(facts=protected, brief=empty)
    assert "| **Worst case** | None given. |" in clear
    assert "| **Check this** | Nothing listed. |" in clear
    assert "docs/n9.md and 2 more\n" in unchecked and "docs/n10.md" not in unchecked
    assert "| **Risk** | None found |" in render(facts=protected)
    assert "| **Risk** | Low |" in render(facts=protected, confirmed=[finding(severity="low")])
    assert "**Author:** someone (first contribution)\n" in render(facts={"first_time": True})
    assert "**Author:** someone\n" in render()


def test_ordinary_names_stay_readable():
    assert findings.escape("voice_kit/process.py re-runs") == "voice_kit/process.py re-runs"
    assert findings.escape("_a_ __b__ -c- /d") == "&#95;a&#95; &#95;&#95;b&#95;&#95; &#45;c&#45; &#47;d"


def test_the_comment_opens_with_the_marker_and_the_verdict():
    assert render().split("\n")[:2] == [findings.MARKER, "## 🟢 NO PROBLEMS FOUND"]


def rows(comment):
    return re.findall(r"^\| \*\*(.+?)\*\* \|", comment, re.M)


def test_rows_are_in_a_fixed_order():
    everything = ["What changes", "Risk", "Worst case", "Check this", "Do this next"]
    assert rows(render()) == ["What changes", "Do this next"]
    assert rows(render(confirmed=[finding(severity="medium")])) == ["What changes", "Do this next"]
    assert rows(render(findings.STOP, confirmed=[finding()])) == everything
    assert rows(render(facts={"protected": True, "protected_files": ["AGENTS.md"]})) == everything


def test_long_brief_text_is_trimmed():
    long = " ".join(["word"] * 60)
    comment = render(brief=BRIEF | {"what": long})
    assert "word " * 24 + "word…" in comment
    assert "word " * 25 + "word" not in comment
    assert len(render(brief=BRIEF | {"what": "x" * 100_000})) < 3000


def test_a_missing_brief_still_renders():
    comment = render(findings.UNCHECKED, brief=None)
    assert "## ⚪ NOT CHECKED" in comment and "Claude wrote" not in comment
    assert "Not available" in render(findings.STOP, brief=None, confirmed=[finding()])


def test_not_checked_says_why_and_leaves_out_empty_rows():
    protected = {"protected": True, "protected_files": ["AGENTS.md"]}
    empty = BRIEF | {"worst_case": "", "check": []}

    def comment(brief, facts=protected):
        shown = {
            "repo": "o/r",
            "head": HEAD,
            "author": "someone",
            "first_time": False,
            "outside": False,
            "scan": "not needed",
            "not_shown": [],
        }
        shown |= {"protected": False, "protected_files": [], "owner_files": []} | facts
        return findings.render(findings.UNCHECKED, "the code review didn't finish", "next", shown, brief, [], [])

    assert "| **Why** | The code review didn't finish. |" in comment(None)
    assert rows(comment(None)) == ["Why", "Risk", "Do this next"]
    assert rows(comment(None, {})) == ["Why", "Do this next"]
    assert rows(comment(empty)) == ["Why", "What changes", "Risk", "Do this next"]
    assert "Claude wrote “What changes”. Code" in comment(empty)
    assert rows(comment(BRIEF)) == ["Why", "What changes", "Risk", "Worst case", "Check this", "Do this next"]
    assert "Claude wrote “What changes”, “Worst case” and the questions under “Check this”. Code" in comment(BRIEF)
    assert "Claude wrote “What changes” and “Worst case”. Code" in comment(BRIEF | {"check": []})
    assert "**Why**" not in render(findings.STOP, confirmed=[finding()])


def test_missing_facts_still_render():
    comment = findings.render(findings.UNCHECKED, "why", "next", None, None, [], [])
    assert rows(comment) == ["Why", "Do this next"] and "| **Why** | Why. |" in comment


def test_claudes_words_are_labelled():
    assert "Claude wrote “What changes”." in render()
    assert "Claude wrote “What changes”, “Worst case” and the questions" in render(findings.STOP, confirmed=[finding()])


def test_links_go_to_the_reviewed_commit():
    comment = render(findings.STOP, confirmed=[finding(path="docs/a (b)#?%2e.md")])
    assert f"(https://github.com/o/r/blob/{HEAD}/a%20b.py?plain=1#L3)" in comment
    assert f"(https://github.com/o/r/blob/{HEAD}/docs/a%20%28b%29%23%3F%252e.md?plain=1#L3)" in comment


@pytest.mark.parametrize("path", ["../../../evil/repo", "/etc/passwd", "a/./b", "a//b", "x" * 3000, ".."])
def test_paths_that_leave_the_commit_are_not_links(path):
    comment = render(findings.STOP, brief=BRIEF | {"check": []}, confirmed=[finding(path=path)])
    assert [url for url in re.findall(r"\]\(([^)]*)\)", comment) if "#L" in url] == []


def test_findings_are_sorted_and_dismissed_serious_ones_are_listed():
    items = [finding(severity=name, problem=f"{name} one") for name in ("low", "critical", "medium", "high")]
    gone = [finding(problem="old", reason="guarded above"), finding(severity="low", problem="tiny", reason="no")]
    comment = shown(render(findings.STOP, confirmed=items, dismissed=gone))
    places = [comment.index(f"{name} one") for name in findings.SEVERITIES]
    assert places == sorted(places)
    assert comment.index("Considered and dismissed") < comment.index("guarded above")
    assert "tiny" not in comment
    assert "Details: 4 findings" in comment
    assert "Details: 0 findings" in render() and "No problems found." in render()


def test_a_long_list_is_cut_and_keeps_the_verdict():
    nasty = "\U0001f9ea|é" * 5000
    brief = {"what": nasty, "worst_case": nasty, "check": [{"path": "é" * 300, "line": 3, "text": nasty}] * 3}
    facts = {
        "protected": True,
        "protected_files": ["é|" * 2000] * 5000,
        "owner_files": ["é|" * 2000] * 5000,
        "author": nasty,
        "not_shown": ["é|" * 2000] * 5000,
    }
    items = [finding(severity="low", path="é" * 300, steps=nasty, problem=nasty, fix=nasty)] * 300 + [finding(problem="the serious one")]
    comment = render(findings.STOP, facts, brief, items, [finding(reason=nasty)] * 300)
    assert len(comment.encode()) <= 65_536
    assert "## 🔴 DO NOT MERGE" in comment and "the serious one" in comment
    assert re.search(r"\d+ more aren't shown", comment)
    assert comment.count("<details>") == comment.count("</details>") == 1 and comment.endswith("</details>\n")


def run(tmp_path, monkeypatch, find, *args, verify=None, secret=SECRET):
    (tmp_path / "find.json").write_text(find)
    argv = ["findings.py", "--find", str(tmp_path / "find.json"), "--secret-env", "TOKEN", *args]
    if verify is not None:
        (tmp_path / "verify.json").write_text(verify)
        argv += ["--verify", str(tmp_path / "verify.json")]
    monkeypatch.setenv("TOKEN", secret)
    monkeypatch.setattr(sys, "argv", argv)
    findings.main()


def test_command_line_counts_findings(tmp_path, monkeypatch, capsys):
    run(tmp_path, monkeypatch, found(finding(), finding()), verify=verdicts((0, True, "real")))
    assert capsys.readouterr().out == "findings=2\n"


ESCAPED = "".join(f"\\u{ord(char):04x}" for char in SECRET)


@pytest.mark.parametrize(
    ("find", "verify"),
    [
        (found(finding(problem=SECRET)), None),
        (found(what=SECRET[::-1]), None),
        (found(what="PLACE").replace("PLACE", ESCAPED), None),
        (found(finding(steps=SECRET[:15], problem=SECRET[15:30], fix=SECRET[30:])), None),
        (found(finding()), verdicts((0, False, SECRET))),
        (SECRET, None),
        ("", None),
        (found(finding()), ""),
        ("[" * 5000 + "]" * 5000, None),
        ("[" * 900 + "]" * 900, None),
    ],
)
def test_command_line_refuses_bad_or_leaking_output(find, verify, tmp_path, monkeypatch, capsys):
    with pytest.raises(SystemExit) as stop:
        run(tmp_path, monkeypatch, find, verify=verify)
    assert isinstance(stop.value.code, str) and SECRET[13:30] not in stop.value.code
    assert capsys.readouterr().out == ""


def test_command_line_needs_the_secret(tmp_path, monkeypatch):
    with pytest.raises(SystemExit) as stop:
        run(tmp_path, monkeypatch, found(), secret="")
    assert stop.value.code


def test_a_percent_encoded_key_is_caught():
    key = "ghp_" + "a1B2" * 9
    assert findings.leaks("".join(f"%{byte:02X}" for byte in key.encode()))


def test_someone_elses_name_cannot_change_the_comment():
    facts = FACTS | {"outside": True, "author": "@octocat | [x](http://evil.example)", "number": 7, "size": (1, 2, 0), "owner_files": []}
    comment = findings.render(findings.DECIDE, "x", "y", facts, None, [], [])
    assert "@octocat" not in comment and "](http://evil" not in comment
    assert "| **Size** | 1 file, 2 lines added, 0 removed. [See every change](https://github.com/" in comment
