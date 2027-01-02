import argparse
import json
import math
import os
import shutil
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "review"))

import check_report  # noqa: E402
import live  # noqa: E402
import reviewer  # noqa: E402
import run  # noqa: E402
import triage  # noqa: E402
from findings import read_output, secret_pieces  # noqa: E402
from inputs import COMMIT, git, inside  # noqa: E402

TOOLS = ("Read", "Grep", "Glob")
DATA = "task"
SELF_TEST = "self-test"
DOCS = "docs"
NEVER_SHOWN = {".claude", ".gitattributes", ".gitignore", ".ignore", ".rgignore", ".mcp.json", "claude.md", "claude.local.md"}
REASONS = ("sign_in", "plan_used_up", "dollar_limit", "turn_limit", "time_limit", "unusable_answer", "other")
TYPES = {"object": dict, "array": list, "string": str, "integer": int, "boolean": bool}
KEYWORDS = {
    "type",
    "description",
    "properties",
    "required",
    "additionalProperties",
    "items",
    "enum",
    "minimum",
    "minLength",
    "maxLength",
    "maxItems",
}


class Failure(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def read_settings():
    return json.loads((HERE / "settings.json").read_text())


def read_schema(task):
    return json.loads((HERE / f"{task}.schema.json").read_text())


def available_tasks():
    return sorted(name for name in read_settings()["tasks"] if (HERE / f"{name}.md").exists())


def read_prompt(task):
    return "\n".join((HERE / name).read_text() for name in ("rules.md", f"{task}.md"))


def choose_limits(task, dollars=None, turns=None):
    settings = read_settings()["tasks"][task]
    lower = {"dollars": dollars, "turns": turns}
    return settings | {name: min(settings[name], value) for name, value in lower.items() if value is not None}


def claude_args(task, limits):
    return [
        *reviewer.claude_args(limits, TOOLS, task, HERE),
        *("--max-budget-usd", str(limits["dollars"])),
        *("--max-turns", str(limits["turns"])),
    ]


def check_shape(value, schema):
    if set(schema) - KEYWORDS:
        raise ValueError("the schema has a keyword that isn't checked here")
    if type(value) is not TYPES[schema["type"]] or ("enum" in schema and value not in schema["enum"]):
        raise ValueError("the answer has a wrong value")
    if type(value) is dict:
        known = schema["properties"]
        if schema["additionalProperties"] is not False or set(value) - set(known) or set(schema["required"]) - set(value):
            raise ValueError("the answer has a missing or unknown field")
        for name, item in value.items():
            check_shape(item, known[name])
    elif type(value) is list:
        if len(value) > schema.get("maxItems", math.inf):
            raise ValueError("a list in the answer is too long")
        for item in value:
            check_shape(item, schema["items"])
    elif type(value) is str and not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", math.inf):
        raise ValueError("a text in the answer is too short or too long")
    elif type(value) is int and value < schema.get("minimum", -math.inf):
        raise ValueError("a number in the answer is too small")


def check_content(task, answer, offered, paths):
    check_shape(answer, read_schema(task))
    if task == triage.TASK:
        triage.check_rules(answer, offered, paths)
    if task == check_report.TASK:
        check_report.check_rules(answer, offered, paths)
    return answer


def read_offered(task, data):
    if task == triage.TASK:
        return [issue["number"] for issue in json.loads((data / "issues.json").read_bytes())]
    if task == check_report.TASK and (data / "packages.json").exists():
        return [package["name"] for package in json.loads((data / "packages.json").read_bytes())]
    return []


def check_answer(task, answer, token, offered=(), paths=()):
    answer = check_content(task, answer, offered, paths)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "answer.json"
        path.write_text(json.dumps({"task": task, "answer": answer}, indent=2) + "\n", encoding="utf-8")
        return read_output(path, [token])


def read_token():
    token = os.environ.get(run.TOKEN)
    try:
        next(secret_pieces(token))
    except ValueError:
        raise Failure("sign_in") from None
    return token


def is_shown(path):
    return NEVER_SHOWN.isdisjoint(path.casefold().split("/")) and not inside(path, (DATA, run.ANSWERS))


@contextmanager
def open_pull_request(commit, data):
    with tempfile.TemporaryDirectory() as folder:
        workspace = Path(folder).resolve() / "repo"
        workspace.mkdir()
        folder_of_git = os.fsdecode(git(live.ROOT, "rev-parse", "--absolute-git-dir").removesuffix(b"\n"))
        env = {"GIT_INDEX_FILE": f"{folder}/index", "GIT_DIR": folder_of_git, "GIT_WORK_TREE": str(workspace)}
        git(workspace, "read-tree", commit, env=env)
        hidden = [os.fsencode(path) + b"\0" for path in triage.read_paths(live.ROOT, commit) if not is_shown(path)]
        git(workspace, "update-index", "-z", "--force-remove", "--stdin", data=b"".join(hidden), env=env)
        git(workspace, "-c", "core.symlinks=false", "-c", "core.autocrlf=false", "checkout-index", "-a", f"--prefix={workspace}/", env=env)
        shutil.copytree(data, workspace / DATA)
        yield workspace


def open_workspace(task, commit, data):
    return open_pull_request(commit, data) if task == DOCS else live.open_workspace(commit, data, DATA, rules=())


def ask(task, commit, data, limits, seen):
    token = read_token()
    if any(path.is_symlink() for path in (data, *data.rglob("*"))):
        raise Failure("other")
    offered, paths = read_offered(task, data), triage.read_paths(live.ROOT, commit)
    with open_workspace(task, commit, data) as workspace:
        step = run.ask_claude(claude_args(task, limits), read_prompt(task), workspace, limits["minutes"] * 60, explain=True)
    seen.update(step)
    if step["output"] is None:
        raise Failure(step["reason"])
    try:
        return check_answer(task, step["output"], token, offered, paths)
    except (ValueError, RecursionError):
        raise Failure("unusable_answer") from None


def describe(task, step, reason):
    turns, dollars = step.get("turns"), step.get("dollars")
    turns = turns if type(turns) is int else len(step.get("requests", ()))
    dollars = dollars if type(dollars) in (int, float) else run.step_cost(step) if "requests" in step else 0
    cost = "unknown cost" if dollars is None else f"about ${dollars:.3f}"
    calls = len(step.get("tool_calls", ()))
    return f"{task}: {step.get('seconds', 0)} seconds, {turns} turns, {calls} tool calls, {cost}{f', failed: {reason}' if reason else ''}"


def at_least(kind, lowest):
    def read(text):
        value = kind(text)
        if not lowest <= value < math.inf:
            raise ValueError
        return value

    read.__name__ = f"limit (at least {lowest})"
    return read


def read_args():
    parser = argparse.ArgumentParser(description="Ask Claude to do one task of the upkeep bots.")
    parser.add_argument("--task", required=True, choices=available_tasks())
    parser.add_argument("--commit", required=True, help="the full SHA of the commit whose files Claude sees")
    parser.add_argument("--data", required=True, type=Path, help="the folder with the data files")
    parser.add_argument("--out", required=True, type=Path, help="a new or empty folder for answer.json or failure.json")
    parser.add_argument("--max-dollars", type=at_least(float, 0.01), help="lower the task's dollar limit; a higher value changes nothing")
    parser.add_argument("--max-turns", type=at_least(int, 1), help="lower the task's turn limit; a higher value changes nothing")
    args = parser.parse_args()
    if args.task == SELF_TEST and os.environ.get("GITHUB_ACTIONS"):
        parser.error("no workflow may run the self-test")
    if not COMMIT.fullmatch(args.commit):
        parser.error("--commit isn't a full commit SHA")
    if not args.data.is_dir():
        parser.error("--data isn't a folder")
    if args.out.exists() and (not args.out.is_dir() or any(args.out.iterdir())):
        parser.error("--out isn't an empty folder")
    return args


def main():
    args = read_args()
    args.out.mkdir(parents=True, exist_ok=True)
    seen, reason = {}, None
    try:
        answer = ask(args.task, args.commit, args.data, choose_limits(args.task, args.max_dollars, args.max_turns), seen)
        (args.out / "answer.json").write_text(answer, encoding="utf-8")
    except Failure as failure:
        reason = failure.reason
    except (Exception, SystemExit):
        reason = "other"
    if reason:
        (args.out / "answer.json").unlink(missing_ok=True)
        (args.out / "failure.json").write_text(json.dumps({"task": args.task, "reason": reason}) + "\n", encoding="utf-8")
    print(describe(args.task, seen, reason))
    return 1 if reason else 0


if __name__ == "__main__":
    sys.exit(main())
