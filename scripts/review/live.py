import argparse
import os
import shutil
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "evals"))

import reviewer  # noqa: E402
import run  # noqa: E402
from findings import leaks, plain  # noqa: E402
from inputs import COMMIT, git  # noqa: E402

ROOT = run.ROOT
RULES = ("AGENTS.md", "CONTRIBUTING.md")


class Steps:
    def __init__(self):
        self.missing = []

    def get(self, workspace, prompt_name, step, choice, tools, _):
        return {"step": step} | run.ask_claude(reviewer.claude_args(choice, tools, step), reviewer.read_prompt(prompt_name), workspace)


@contextmanager
def open_workspace(start, data, folder_name=reviewer.DATA, rules=RULES):
    if not COMMIT.fullmatch(start):
        raise SystemExit("--start isn't a full commit SHA")
    git(ROOT, "merge-base", "--is-ancestor", start, "HEAD")
    with tempfile.TemporaryDirectory() as folder:
        workspace = Path(folder).resolve() / "repo"
        workspace.mkdir()
        env = {"GIT_INDEX_FILE": f"{folder}/index"}
        git(ROOT, "read-tree", start, env=env)
        git(ROOT, "rm", "-r", "-f", "-q", "--cached", "--ignore-unmatch", "--", run.ANSWERS, env=env)
        git(ROOT, "checkout-index", "-a", f"--prefix={workspace}/", env=env)
        if rules:
            git(ROOT, "read-tree", "HEAD", env=env)
            names = git(ROOT, "ls-files", "-z", "--", *rules, env=env).decode().split("\0")[:-1]
            git(ROOT, "checkout-index", "-f", f"--prefix={workspace}/", "--", *names, env=env)
        shutil.copytree(data, workspace / folder_name)
        yield workspace


def describe(job, step):
    refused = sum(call["error"] is not None for call in step["tool_calls"])
    problem = f", failed: {step['error']}" if step["error"] else ""
    return f"{job} {step['step']}: {step['seconds']} seconds, {len(step['tool_calls'])} tool calls, {refused} with an error{problem}"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", required=True, choices=("review", "security"))
    parser.add_argument("--start", required=True)
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--outputs", required=True, type=Path)
    args = parser.parse_args()
    with open_workspace(args.start, args.data) as workspace, tempfile.TemporaryDirectory() as folder:
        try:
            result, done = run.run_job(Steps(), workspace, Path(folder), args.job, reviewer.read_settings(), 1)
        except run.Stop as reason:
            if reason.sign_in:
                print("sign_in_failed=true", flush=True)
            hidden = leaks(str(reason), [token] if (token := os.environ.get(run.TOKEN)) else [])
            raise SystemExit(f"stopped: {'the reason looks like a credential' if hidden else plain(str(reason))}") from None
        for step in done:
            print(describe(args.job, step), file=sys.stderr)
        if result != "success":
            raise SystemExit("stopped: the review gave no usable result")
        shutil.copytree(folder, args.outputs)


if __name__ == "__main__":
    main()
