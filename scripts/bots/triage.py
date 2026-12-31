import os
import sys
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "review"))

from findings import MAX_LINE, escape, link, plain  # noqa: E402
from inputs import git  # noqa: E402

TASK = "triage"
SECURITY = {"verdict": "security"}
SUBCOMMANDS = {
    "draft": ("--vertical", "--landscape", "--remote"),
    "sheet": (),
    "narrate": ("--names-only", "--remote"),
    "setup": ("--check",),
}
WITHOUT_NAME = ("setup",)
ALWAYS = {"setup": ["--check"]}
NOT_TOGETHER = {"--vertical", "--landscape"}
LABELS = {"bug": "bug", "feature": "enhancement", "docs": "documentation", "question": "question"}
KINDS = {"bug": "a bug", "feature": "a feature", "question": "a question", "docs": "about the documents", "other": "something else"}
VERDICTS = {
    "likely_bug": "This is probably a bug",
    "already_fixed": "This is probably fixed already",
    "works_as_documented": "This probably works as documented",
    "needs_info": "Something is missing to tell",
    "needs_worker": "This has to be tried on a real setup",
    "unclear": "The cause isn't clear",
}
NEXT = {
    "small_fix": "a small fix",
    "design_choice": "a choice that the maintainer makes",
    "maintainer": "the maintainer takes a look",
}
PRIVATE = "https://github.com/{repo}/security/advisories/new"


def read_paths(repo, commit):
    listed = git(repo, "ls-tree", "-r", "-z", "--name-only", "--full-tree", commit).split(b"\0")[:-1]
    return {os.fsdecode(path) for path in listed}


def count_lines(repo, commit, path):
    data = git(repo, "cat-file", "blob", f"{commit}:{path}", allowed=(0, 128))
    return data.count(b"\n") + (data[-1:] not in (b"", b"\n"))


def count_all_lines(answer, repo, commit):
    return {item["path"]: count_lines(repo, commit, item["path"]) for item in answer.get("evidence", ())}


def link_place(place, item, lengths):
    if item["line"] <= lengths[item["path"]]:
        return link(place, item["path"], item["line"])
    return f"[{escape(item['path'], 100)}](https://github.com/{place['repo']}/blob/{place['head']}/{quote(item['path'])})"


def is_security(answer):
    return type(answer) is dict and answer.get("verdict") == "security"


def check_command(command):
    name, options = command["subcommand"], command["options"]
    if name not in SUBCOMMANDS or set(options) - set(SUBCOMMANDS[name]) or len(set(options)) != len(options):
        raise ValueError("a command isn't on the list")
    if set(options) >= NOT_TOGETHER or options != ALWAYS.get(name, options):
        raise ValueError("the options of a command don't fit together")


def check_rules(answer, offered, paths):
    texts = [answer["summary"], answer["cause"], *answer["missing"]]
    texts += [item["text"] for item in (*answer["evidence"], *answer["next"]["options"])]
    if not all(map(plain, texts)):
        raise ValueError("a text is empty")
    if any(place["path"] not in paths or place["line"] > MAX_LINE for place in answer["evidence"]):
        raise ValueError("a place doesn't exist")
    if set(answer["duplicates"]) - set(offered) or len(set(answer["duplicates"])) != len(answer["duplicates"]):
        raise ValueError("a duplicate wasn't offered")
    if answer["kind"] == "feature" and answer["next"]["kind"] == "small_fix":
        raise ValueError("a feature is never a small fix")
    options = answer["next"]["options"]
    if options and sum(option["recommended"] for option in options) != 1:
        raise ValueError("not exactly one option is recommended")
    if answer["commands"] and answer["verdict"] != "needs_worker":
        raise ValueError("commands are only for a problem that needs a real setup")
    for command in answer["commands"]:
        check_command(command)


def build_command(command):
    check_command(command)
    name = [] if command["subcommand"] in WITHOUT_NAME else ["<name>"]
    return " ".join(["uv run explainer", command["subcommand"], *name, *command["options"]])


def render_security(repo):
    return "\n".join(
        [
            "## Please continue in private",
            "",
            "**This may be about security, so please don't add any details here.** Everyone can read this page. "
            f"[Report it privately]({PRIVATE.format(repo=repo)}) instead: only you and the maintainer see that report.",
            "",
            "Claude read this issue and wrote no report. The maintainer decides what happens next.",
            "",
            "**For the maintainer:** once this is settled, `/bot stop` keeps the bots away from here.",
        ]
    )


def render(answer, step, repo, lengths):
    if is_security(answer):
        return render_security(repo)
    place = {"repo": repo, "head": step["commit"]}
    lines = [
        f"## {VERDICTS[answer['verdict']]}",
        "",
        "Claude wrote this after reading the issue and the code. **Nothing was run, so nothing is confirmed.** The maintainer decides.",
        "",
        f"- **Kind:** {KINDS[answer['kind']]}",
        f"- **In short:** {escape(answer['summary'])}",
        f"- **Likely cause:** {escape(answer['cause'], 1000)}",
    ]
    if answer["duplicates"]:
        lines.append(f"- **Possibly the same as:** {', '.join(f'#{number}' for number in answer['duplicates'])}")
    if answer["evidence"]:
        lines += ["", "**Where to look**", ""]
        lines += [f"- {link_place(place, item, lengths)}: {escape(item['text'], 300)}" for item in answer["evidence"]]
    if answer["missing"]:
        lines += ["", "**What is still missing**", "", *(f"- {escape(text, 300)}" for text in answer["missing"])]
    lines += ["", f"**Suggested next step:** {NEXT[answer['next']['kind']]}"]
    if answer["next"]["options"]:
        lines.append("")
        for number, option in enumerate(answer["next"]["options"], 1):
            lines.append(f"{number}. {escape(option['text'], 300)}{' **(recommended)**' if option['recommended'] else ''}")
    if answer["commands"]:
        named = any(command["subcommand"] not in WITHOUT_NAME for command in answer["commands"])
        lines += ["", "**To check it,** the maintainer can run this on their own computer."]
        lines[-1] += " Replace `<name>` with the name of a video of your own." if named else ""
        lines += ["", "```bash", *map(build_command, answer["commands"]), "```"]
    count = step["comments_left_out"]
    if count:
        lines += ["", f"**Not read:** {count} comment{'s' * (count != 1)} by other people."]
    lines += ["", "---", ""]
    if step["collapsed"]:
        lines += ["**This issue has a collapsed section.** Claude has read it. Open it before you use a command.", ""]
    lines.append("**For the maintainer:** `/bot triage` looks at this issue again, for example after an answer.")
    return "\n".join(lines)
