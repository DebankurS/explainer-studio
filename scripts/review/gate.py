import argparse
import json
import re
from pathlib import Path

from findings import (
    CLEAR,
    DECIDE,
    SEVERITIES,
    STOP,
    UNCHECKED,
    apply_verdicts,
    leaks,
    load_json,
    parse_find,
    plain,
    read_output,
    render,
)
from inputs import COMMIT, needs_owner

ALLOWED_FINDINGS = (
    (".github/workflows/pr-review.yml", "dangerous-triggers", "pull_request_target is almost always used insecurely"),
    (".github/workflows/upkeep.yml", "dangerous-triggers", "issue_comment is almost always used insecurely"),
)
SCAN_SEVERITIES = {"Informational": "low", "Low": "low", "Medium": "medium", "High": "high"}
FLAGS = ("protected", "needs_owner", "too_large", "protected_too_large", "first_time", "sign_in_failed", "outside")
NOT_SHOWN = re.compile(r'Content not shown: binary image or font ("(?:[^"\\]|\\.)*"), old: ')
BLOCKING = "GitHub is blocking this merge."


def scan_findings(raw):
    items = load_json(raw)
    if type(items) is not list:
        raise ValueError("not zizmor's output")
    found = []
    try:
        for item in items:
            place = next(place for place in item["locations"] if place["symbolic"]["kind"] == "Primary")
            path = place["symbolic"]["key"]["Local"]["verbatim_path"].removeprefix("./")
            row = place["concrete"]["location"]["start_point"]["row"]
            note = place["symbolic"]["annotation"]
            severity = SCAN_SEVERITIES[item["determinations"]["severity"]]
            if type(row) is not int or row < 0 or not all(type(text) is str for text in (path, note, item["ident"], item["desc"])):
                raise ValueError
            if (path, item["ident"], note) in ALLOWED_FINDINGS:
                continue
            problem = f"{item['desc']}: {note} (zizmor rule {item['ident']})"
            found.append({"path": path, "line": row + 1, "severity": severity, "steps": "", "problem": problem, "fix": ""})
    except (AttributeError, KeyError, StopIteration, TypeError, ValueError):
        raise ValueError("not zizmor's output") from None
    return found


def check_facts(facts):
    if type(facts) is not dict or any(type(facts.get(name)) is not bool for name in FLAGS):
        raise ValueError("a fact is missing or has the wrong type")
    head, files = facts.get("head"), facts.get("protected_files")
    if type(head) is not str or not COMMIT.fullmatch(head):
        raise ValueError("the reviewed commit is missing")
    if type(files) is not list or any(type(path) is not str for path in files):
        raise ValueError("the protected files are missing")
    if facts["protected"] != bool(files) or facts["needs_owner"] != any(map(needs_owner, files)):
        raise ValueError("the facts disagree about the protected files")


WAITING = "waiting for the maintainer's approval"
UNUSABLE = "gave a result that can't be used"
JOB_NAMES = {
    "prepare": "the preparation",
    "review": "the code review",
    "scan": "the workflow scanner",
    "security": "the security check",
}


def judge(jobs, facts, findings):
    serious = sum(item["severity"] not in SEVERITIES[2:] for item in findings)
    if serious:
        return STOP, f"{serious} critical or high problem{'s' * (serious != 1)} found", f"Wait for a fix. {BLOCKING}"
    rerun = f"Run the check again. {BLOCKING}"
    try:
        check_facts(facts)
    except ValueError as error:
        return UNCHECKED, str(error), rerun
    if facts["too_large"] or facts["protected_too_large"]:
        return UNCHECKED, "the diff is too large to review", f"Split this into smaller pull requests. {BLOCKING}"
    if facts["sign_in_failed"]:
        action = f"The Claude token may have expired. Renew it (steps in `docs/TECH_NOTES.md`), then run the check again. {BLOCKING}"
        return UNCHECKED, "Claude couldn't sign in", action
    results = jobs if type(jobs) is dict else {}
    for name in ("prepare", "review", *(("scan", "security") if facts["protected"] else ())):
        if results.get(name) != "success":
            problem = UNUSABLE if results.get(name) == "unreadable" else "didn't finish successfully"
            return UNCHECKED, f"{JOB_NAMES[name]} {problem}", rerun
    if (facts["needs_owner"] or facts["outside"]) and results.get("approval") != "success":
        return DECIDE, WAITING, "Check the items above. Approve only if you're happy with each one."
    return CLEAR, "every needed check passed", "You can merge once the other checks pass."


def decide(jobs, facts, findings):
    verdict, reason, _ = judge(jobs, facts, findings)
    return "success" if verdict == CLEAR else "failure", reason


def read_not_shown(path):
    names = []
    for line in path.read_text(encoding="utf-8").split("\n"):
        if not line.startswith("Content not shown: "):
            return names
        found = NOT_SHOWN.match(line)
        if not found:
            raise ValueError("the diff has an unreadable line")
        names.append(json.loads(found[1]))
    return names


def read_size(path):
    files = added = removed = 0
    in_hunk = False
    for line in path.read_text(encoding="utf-8").split("\n"):
        if line.startswith("diff --git "):
            files, in_hunk = files + 1, False
        elif line.startswith("@@ "):
            in_hunk = True
        elif in_hunk:
            added += line.startswith("+")
            removed += line.startswith("-")
    return files, added, removed


def read_facts(folder, repo, extra):
    facts = load_json((folder / "facts.json").read_bytes())
    if type(facts) is dict:
        facts |= extra
    check_facts(facts)
    pull = load_json((folder / "pr.json").read_bytes())
    author = pull.get("author") if type(pull) is dict else None
    if type(author) is not str or not plain(author):
        raise ValueError("the author is missing")
    if type(pull.get("number")) is not int:
        raise ValueError("the pull request's number is missing")
    owned = [path for path in facts["protected_files"] if needs_owner(path)]
    others = [path for path in facts["protected_files"] if not needs_owner(path)]
    not_shown = [] if facts["too_large"] else read_not_shown(folder / "diff.patch")
    size = None if facts["too_large"] else read_size(folder / "diff.patch")
    known = {"author": author, "number": pull["number"], "size": size, "not_shown": not_shown, "repo": repo}
    return facts | known | {"protected_files": owned + others, "owner_files": owned}


def read_review(folder, name):
    brief, findings = parse_find(read_output(folder / f"{name}.find.json"))
    if not findings:
        return brief, [], []
    return brief, *apply_verdicts(findings, read_output(folder / f"{name}.verify.json"))


def join_briefs(reviews):
    def seriousness(review):
        return min((SEVERITIES.index(item["severity"]) for item in review[1]), default=len(SEVERITIES))

    briefs = [brief for brief, *_ in sorted(reviews, key=seriousness)]
    if not briefs:
        return None
    return {
        "what": next((brief["what"] for brief in briefs if plain(brief["what"])), "Not described."),
        "worst_case": next((brief["worst_case"] for brief in briefs if plain(brief["worst_case"])), ""),
        "check": [item for brief in briefs for item in brief["check"]][:3],
    }


def build(jobs, inputs, outputs, repo, extra=()):
    try:
        facts = read_facts(inputs, repo, dict(extra))
    except (OSError, ValueError):
        verdict, _, action = judge(jobs, None, [])
        reason = "the facts about this pull request are missing or unreadable"
        return render(verdict, reason, action, None, None, [], []), "failure", reason
    jobs = dict(jobs) if type(jobs) is dict else {}
    reviews, scanned = [], []
    for name in ("security", "review"):
        if jobs.get(name) == "success":
            try:
                reviews.append(read_review(outputs, name))
            except (OSError, ValueError):
                jobs[name] = "unreadable"
    if jobs.get("scan") == "success":
        try:
            scanned = scan_findings(read_output(outputs / "scan.json"))
        except (OSError, ValueError):
            jobs["scan"] = "unreadable"
    if jobs.get("scan") == "success":
        facts["scan"] = f"{len(scanned)} problem{'s' * (len(scanned) != 1)} found" if scanned else "nothing found"
    elif jobs.get("scan") == "unreadable":
        facts["scan"] = UNUSABLE
    else:
        facts["scan"] = "didn't finish" if facts["protected"] else "not needed"
    findings = [*scanned, *(item for review in reviews for item in review[1])]
    dismissed = [item for review in reviews for item in review[2]]
    verdict, reason, action = judge(jobs, facts, findings)
    comment = render(verdict, reason, action, facts, join_briefs(reviews), findings, dismissed)
    if leaks(comment.replace(facts["head"], "")):
        reason = "something here looks like a credential, so it isn't shown"
        return render(UNCHECKED, reason, f"Run the check again. {BLOCKING}", None, None, [], []), "failure", reason
    return comment, "success" if verdict == CLEAR else "failure", reason


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--jobs", required=True)
    parser.add_argument("--inputs", required=True, type=Path)
    parser.add_argument("--outputs", required=True, type=Path)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--comment", required=True, type=Path)
    parser.add_argument("--first-time")
    parser.add_argument("--sign-in-failed")
    parser.add_argument("--outside")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+", args.repo):
        raise SystemExit("--repo must look like OWNER/NAME")
    try:
        jobs = load_json(args.jobs)
    except ValueError:
        jobs = {}
    extra = {"first_time": args.first_time == "true", "sign_in_failed": args.sign_in_failed == "true"}
    extra["outside"] = args.outside != "false"
    comment, state, reason = build(jobs, args.inputs, args.outputs, args.repo, extra)
    args.comment.write_text(comment, encoding="utf-8")
    print(f"state={state}\nreason={reason}\nwaiting={'true' if reason == WAITING else 'false'}")


if __name__ == "__main__":
    main()
