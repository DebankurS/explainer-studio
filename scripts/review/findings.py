import argparse
import base64
import html
import json
import os
import re
import unicodedata
from pathlib import Path
from urllib.parse import quote, unquote

SEVERITIES = ("critical", "high", "medium", "low")
SERIOUS = SEVERITIES[:2]
FINDING = {"path": str, "line": int, "severity": str, "steps": str, "problem": str, "fix": str}
CHECK = {"path": str, "line": int, "text": str}
BRIEF = {"what": str, "worst_case": str, "check": list}
VERDICT = {"index": int, "confirmed": bool, "reason": str}
MAX_CHECKS = 3
MAX_LINE = 9_999_999

STOP = "🔴 DO NOT MERGE"
UNCHECKED = "⚪ NOT CHECKED"
DECIDE = "🟡 YOUR DECISION"
CLEAR = "🟢 NO PROBLEMS FOUND"

MARKER = "<!-- pr-review -->"
MAX_COMMENT = 65_000
MAX_WORDS = 20
MAX_LISTED = 10

HIDDEN = {"Cf", "Cs", "Co", "Cn", "So"}
AUTOLINK = re.compile(
    r"[@:]|#(?=\w)|/(?=\d)|www(?=\.)|(?:gh|ghsa|cve)(?=-)|[0-9a-f]{6}(?=[0-9a-f])",
    re.IGNORECASE,
)
SPECIAL = re.compile(r"[^\w ,.;()'…/-]|(?<![^\W_])[/_-]|[/_-](?![^\W_])")

SECRET_WINDOW = 20
KEY = re.compile(
    r"(?:sk-ant-|github_pat_)[\w-]{20,40}|(?:gh[opsur]_|hf_)[A-Za-z0-9]{20,36}|AKIA[0-9A-Z]{16}"
    r"|-----BEGIN[A-Z\s]*PRIVATE\s*KEY"
)


def unique(pairs):
    found = dict(pairs)
    if len(found) != len(pairs):
        raise ValueError("a key appears twice")
    return found


def refuse(_):
    raise ValueError("not a finite number")


def load_json(raw):
    try:
        return json.loads(raw, object_pairs_hook=unique, parse_constant=refuse)
    except (ValueError, RecursionError):
        raise ValueError("not valid JSON") from None


def check_fields(value, shape, name):
    if type(value) is not dict or set(value) != set(shape):
        raise ValueError(f"{name} doesn't have exactly the expected fields")
    for key, kind in shape.items():
        if type(value[key]) is not kind:
            raise ValueError(f"{name} has the wrong type in {key!r}")
    if "path" in shape and not plain(value["path"]):
        raise ValueError(f"{name} has no path")
    if "line" in shape and not 1 <= value["line"] <= MAX_LINE:
        raise ValueError(f"{name} has an impossible line number")


def parse_find(raw):
    output = load_json(raw)
    check_fields(output, {"brief": dict, "findings": list}, "the output")
    brief = output["brief"]
    check_fields(brief, BRIEF, "the brief")
    if len(brief["check"]) > MAX_CHECKS:
        raise ValueError("the brief has too many things to check")
    for item in brief["check"]:
        check_fields(item, CHECK, "a thing to check")
    for item in output["findings"]:
        check_fields(item, FINDING, "a finding")
        if item["severity"] not in SEVERITIES:
            raise ValueError("a finding has an unknown severity")
        if item["severity"] in SERIOUS and not (plain(item["steps"]) and plain(item["problem"])):
            item["severity"] = "medium"
    return brief, output["findings"]


def apply_verdicts(findings, raw):
    output = load_json(raw)
    check_fields(output, {"verdicts": list}, "the second look")
    dismissed = {}
    seen = set()
    for item in output["verdicts"]:
        check_fields(item, VERDICT, "a second-look verdict")
        index = item["index"]
        if not 0 <= index < len(findings) or index in seen:
            raise ValueError("a second-look verdict has an unknown or repeated index")
        if not plain(item["reason"]):
            raise ValueError("a second-look verdict has no reason")
        seen.add(index)
        if not item["confirmed"]:
            dismissed[index] = findings[index] | {"reason": item["reason"]}
    return [item for index, item in enumerate(findings) if index not in dismissed], list(dismissed.values())


def squeeze(text):
    return re.sub(r"\\x|0x|[^a-z0-9]", "", unicodedata.normalize("NFKC", text).casefold())


def secret_pieces(secret):
    if not isinstance(secret, str) or len(squeeze(secret)) < SECRET_WINDOW:
        raise ValueError("a secret to look for is missing or too short")
    data = secret.encode()
    shifted = (base64.b64encode(bytes(shift) + data).decode() for shift in range(3))
    for form in map(squeeze, (secret, data.hex(), *shifted)):
        for start in range(len(form) - SECRET_WINDOW + 1):
            yield form[start : start + SECRET_WINDOW]


def has_key(text):
    text = "".join(char for char in text if unicodedata.category(char) != "Cf")
    joined = re.sub(r"\s", "", text)
    return bool(KEY.search(text)) or any("-----" in key or sum(map(str.isdigit, key)) >= 3 for key in KEY.findall(joined))


def leaks(text, secrets=()):
    pieces = {piece for secret in secrets for piece in secret_pieces(secret)}
    decoded = html.unescape(text)
    forms = {text, decoded, unquote(text), unquote(decoded)}
    if any(map(has_key, forms)):
        return True
    squeezed = {squeeze(form) for form in forms}
    return any(piece in form or piece in form[::-1] for form in squeezed for piece in pieces)


def strings(value):
    if isinstance(value, dict):
        value = value.values()
    elif not isinstance(value, list):
        return [value] if isinstance(value, str) else []
    return [text for item in value for text in strings(item)]


def read_output(path, secrets=()):
    raw = path.read_text(encoding="utf-8")
    try:
        values = "".join(strings(load_json(raw)))
    except RecursionError:
        raise ValueError("the output is nested too deeply") from None
    if leaks(raw, secrets) or leaks(values, secrets):
        raise ValueError("the output holds something that looks like a credential")
    return raw


def plain(text):
    kept = ("" if unicodedata.category(char) in HIDDEN else " " if unicodedata.category(char) == "Cc" else char for char in text)
    return " ".join("".join(kept).split())


def escape(text, limit=600):
    text = plain(text).replace("$", "\uff04")
    if len(text) > limit:
        text = text[:limit] + "…"
    return SPECIAL.sub(lambda found: f"&#{ord(found[0])};", AUTOLINK.sub("\\g<0>\u200b", text))


def sentence(text):
    words = plain(text).split()
    return escape(" ".join(words[:MAX_WORDS]) + ("…" if len(words) > MAX_WORDS else ""), 200)


def link(facts, path, line):
    label = f"{escape(path, 100)}, line {line}"
    target = quote(path, errors="replace")
    if len(target) > 600 or any(part in ("", ".", "..") for part in path.split("/")):
        return label
    return f"[{label}](https://github.com/{facts['repo']}/blob/{facts['head']}/{target}?plain=1#L{line})"


def file_list(paths):
    more = f" and {len(paths) - MAX_LISTED} more" if len(paths) > MAX_LISTED else ""
    return ", ".join(escape(path, 100) for path in paths[:MAX_LISTED]) + more


def table(verdict, action, facts, brief, findings):
    serious = [item for item in findings if item["severity"] in SERIOUS]
    rows = []
    if facts:
        rows.append(("What changes", sentence(brief["what"]) if brief else "Not available."))
    if facts and (serious or facts["protected"]):
        worst = min((SEVERITIES.index(item["severity"]) for item in findings), default=None)
        risk = "Not known" if verdict == UNCHECKED else "None found" if worst is None else SEVERITIES[worst].capitalize()
        checks = [f"{sentence(item['text'])} ({link(facts, item['path'], item['line'])})" for item in brief["check"]] if brief else []
        if verdict == DECIDE:
            checks.insert(0, f"Files that need your approval: {file_list(facts['protected_files'])}")
        rows += [
            ("Risk", risk),
            ("Worst case", (brief and sentence(brief["worst_case"])) or "None given."),
            ("Check this", "<br>".join(checks) or "Nothing listed."),
        ]
    rows.append(("Do this next", action))
    lines = ["| | |", "|---|---|", *(f"| **{name}** | {text} |" for name, text in rows)]
    if facts and brief:
        others = ", “Worst case” and the questions under “Check this”" if len(rows) > 2 else ""
        lines += ["", f"Claude wrote “What changes”{others}. Code picked the verdict and wrote the rest of this table."]
    if facts and facts["not_shown"]:
        count = len(facts["not_shown"])
        lines += [
            "",
            f"**Not reviewed:** {count} image or font file{'s' * (count != 1)}: {file_list(facts['not_shown'])}. Look before you merge.",
        ]
    return lines


def finding_line(facts, item):
    parts = [f"- **{item['severity'].capitalize()}**: {link(facts, item['path'], item['line'])}"]
    for label, key in (("Triggered by", "steps"), ("Result", "problem"), ("Suggested fix", "fix"), ("Dismissed because", "reason")):
        if plain(item.get(key, "")):
            parts.append(f"**{label}:** {escape(item[key])}")
    return "<br>".join(parts)


def render(verdict, reason, action, facts, brief, findings, dismissed):
    count = len(findings)
    lines = [
        MARKER,
        f"## {verdict}",
        "",
        *table(verdict, action, facts, brief, findings),
        "",
        "<details>",
        f"<summary>Details: {count} finding{'s' * (count != 1)}</summary>",
        "",
    ]
    lines.append(f"- **Why this verdict:** {reason}")
    if facts:
        lines += [
            f"- **Author:** {escape(facts['author'], 100)}{' (first contribution)' if facts['first_time'] else ''}",
            f"- **Protected files:** {file_list(facts['protected_files']) or 'none'}",
            f"- **Workflow scanner:** {facts['scan']}",
            f"- **Commit reviewed:** `{facts['head']}`",
        ]
    if facts and not findings and verdict in (CLEAR, DECIDE):
        lines += ["", "No problems found."]
    order = sorted(findings, key=lambda item: SEVERITIES.index(item["severity"]))
    rejected = [item for item in dismissed if item["severity"] in SERIOUS]
    room = MAX_COMMENT - len("\n".join(lines).encode())
    left = len(order) + len(rejected)
    for title, items in (("Findings, from Claude or the workflow scanner", order), ("Considered and dismissed", rejected)):
        if not items or not room:
            continue
        lines += ["", f"**{title}**", ""]
        for item in items:
            line = finding_line(facts, item)
            room -= len(line.encode()) + 1
            if room < 500:
                room = 0
                break
            lines.append(line)
            left -= 1
    if left:
        lines += ["", f"{left} more aren't shown, because GitHub limits the length of a comment."]
    return "\n".join([*lines, "", "</details>", ""])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--find", required=True, type=Path)
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--secret-env", required=True)
    args = parser.parse_args()
    secrets = [os.environ.get(args.secret_env)]
    try:
        _, findings = parse_find(read_output(args.find, secrets))
        if args.verify:
            apply_verdicts(findings, read_output(args.verify, secrets))
    except OSError as error:
        raise SystemExit(f"stopped: {error.strerror}") from None
    except ValueError as error:
        raise SystemExit(f"stopped: {error if type(error) is ValueError else 'not valid text'}") from None
    print(f"findings={len(findings)}")


if __name__ == "__main__":
    main()
