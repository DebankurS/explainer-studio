import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "review"))

from findings import MAX_LINE, escape, plain  # noqa: E402
from triage import link_place  # noqa: E402

TASK = "checks"
NEW_PACKAGE = "new_package"
MOST_VERSIONS = 3


@dataclass(frozen=True)
class Check:
    workflow: str
    title: str
    about: str
    minutes: int | None = None


CHECKS = {
    "newest-packages": Check(
        "weekly-checks.yml",
        "Weekly check failed: newest packages",
        "Runs every code check with the newest version of every Python package, instead of the versions in uv.lock",
        30,
    ),
    "make-a-video": Check(
        "weekly-checks.yml",
        "Weekly check failed: make a video",
        "Makes a new Manim and a new Remotion video from the templates and drafts them without audio, with the Python packages in uv.lock",
        30,
    ),
    "reminders": Check("weekly-checks.yml", "Weekly check failed: reminders", "Checks what the maintainer has to look after", 15),
    "weekly-checks": Check("weekly-checks.yml", "The weekly checks didn't run", "The whole workflow"),
    "release": Check("release.yml", "The nightly release failed", "Releases what was merged since the last version", 10),
    "check": Check("ci.yml", "CI failed on main: check", "Runs every code check with the versions in uv.lock", 360),
    "launcher": Check("ci.yml", "CI failed on main: launcher", "Tests the launcher on Windows", 15),
    "ci": Check("ci.yml", "CI didn't run on main", "The whole workflow"),
}
WHOLE = {"weekly-checks.yml": "weekly-checks", "release.yml": "release", "ci.yml": "ci"}
CAUSES = {
    "our_code": "Our code is probably the cause",
    "new_package": "A new package version is probably the cause",
    "outside_service": "Something outside this repo is probably the cause",
    "unclear": "The cause isn't clear",
}
NEXT = {
    "our_code": "change our code.",
    "new_package": "either limit the version of {package} in `pyproject.toml`, or change our code so that it works with the new one. "
    "For Kokoro, and for onnxruntime that it needs, change `gpu/pyproject.toml` in the same way. "
    "The maintainer does this, because the bots don't change dependencies.",
    "outside_service": "wait for the next run of this check. If it fails again, look at the service that the cause names.",
    "unclear": "read the log of the failed run.",
}
FAILED = "**This check failed, and Claude couldn't finish the report.** {why} [See Claude's run]({run})"
FOOTER = (
    "The bots change this text when the check fails or passes again. **For the maintainer:** close this issue once it is settled. "
    "`/bot stop` keeps the bots away from it."
)


def run_link(step, repo):
    return f"[See the failed run](https://github.com/{repo}/actions/runs/{step['item']})"


def finish(lines):
    return "\n".join([*lines, "", "---", "", FOOTER])


def check_rules(answer, offered, paths):
    if not all(map(plain, [answer["cause"], *(item["text"] for item in answer["evidence"])])):
        raise ValueError("a text is empty")
    if any(place["path"] not in paths or place["line"] > MAX_LINE for place in answer["evidence"]):
        raise ValueError("a place doesn't exist")
    if ("package" in answer) != (answer["kind"] == NEW_PACKAGE) or ("package" in answer and answer["package"] not in offered):
        raise ValueError("the package is missing, not wanted or not in the list")


def describe_version(package):
    old, new = package["old"], package["new"]
    if old is None:
        return f"{new} is new"
    return f"{old} is gone" if new is None else f"{old} to {new}"


def describe_package(name, packages):
    changes = [describe_version(package) for package in packages if package["name"] == name]
    more = f", and {len(changes) - MOST_VERSIONS} more" if len(changes) > MOST_VERSIONS else ""
    return f"`{name}`, {', '.join(changes[:MOST_VERSIONS])}{more}"


def render(answer, step, repo, lengths):
    place = {"repo": repo, "head": step["commit"]}
    kind = answer["kind"]
    lines = [
        f"## {CAUSES[kind]}",
        "",
        "Claude wrote this after reading the log and the code. **Nothing was run, so nothing is confirmed.** The maintainer decides.",
        "",
        f"- **What failed:** `{step['check']}`. {run_link(step, repo)}",
        f"- **Likely cause:** {escape(answer['cause'], 1000)}",
    ]
    if kind == NEW_PACKAGE:
        lines.append(f"- **Package:** {describe_package(answer['package'], step['packages'])}")
    if step["packages"] is None:
        lines.append(
            "- **Not known:** which packages changed. That list is missing or unreadable, so a new package may still be the cause."
        )
    if answer["evidence"]:
        lines += ["", "**Where to look**", ""]
        lines += [f"- {link_place(place, item, lengths)}: {escape(item['text'], 300)}" for item in answer["evidence"]]
    package = f"`{answer['package']}`" if kind == NEW_PACKAGE else ""
    lines += ["", f"**Suggested next step:** {NEXT[kind].format(package=package)}"]
    return finish(lines)


def render_failed(step, repo, why, own_run):
    return finish([f"{FAILED.format(why=why, run=own_run)}", "", f"- **What failed:** `{step['check']}`. {run_link(step, repo)}"])
