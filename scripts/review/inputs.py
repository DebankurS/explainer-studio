import argparse
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

MAX_DIFF_BYTES = 400_000
OWNER_PATHS = (".github", "scripts/review")
PROTECTED_PATHS = (*OWNER_PATHS, ".claude", "agents.md", "claude.md", "contributing.md")
WORKFLOW_FILE = re.compile(r"\.github/workflows/[^/]+\.ya?ml|(.*/)?action\.ya?ml", re.DOTALL)
COMMIT = re.compile(r"[0-9a-f]{40}")
DIFF = ["diff-tree", "-r", "--no-renames", "--ignore-submodules=none", "--submodule=short"]
PATCH = [*DIFF, "-p", "-W", "--text", "--no-ext-diff", "--no-textconv", "--no-color"]
GIT_ENV = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")} | {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_ATTR_NOSYSTEM": "1",
    "GIT_NO_REPLACE_OBJECTS": "1",
    "GIT_LITERAL_PATHSPECS": "1",
}


def inside(path, folders):
    folded = path.casefold()
    return any(folded == folder or folded.startswith(folder + "/") for folder in folders)


def is_protected(path):
    return inside(path, PROTECTED_PATHS)


def needs_owner(path):
    return inside(path, OWNER_PATHS)


def is_workflow_file(path):
    return WORKFLOW_FILE.fullmatch(path.casefold()) is not None


def as_text(data):
    return data.decode(errors="backslashreplace").replace("\0", "\\x00")


def git(repo, *args):
    result = subprocess.run(["git", *args], cwd=repo, env=GIT_ENV, capture_output=True)
    if result.returncode:
        raise SystemExit(f"git {args[0]} failed: {result.stderr!r}")
    return result.stdout


def merge_base(repo, base, head):
    for sha in (base, head):
        if not COMMIT.fullmatch(sha):
            raise SystemExit(f"not a full commit SHA: {sha!r}")
    found = git(repo, "merge-base", "--all", base, head).decode().split()
    if len(found) != 1:
        raise SystemExit("more than one merge base: merge the latest main into the branch, then run this again")
    return found[0]


def changed_paths(repo, start, head):
    return git(repo, *DIFF, "--name-only", "-z", start, head).split(b"\0")[:-1]


def write_patch(repo, start, head, out, paths=()):
    command = ["git", *PATCH, start, head, "--", *paths]
    with subprocess.Popen(command, cwd=repo, env=GIT_ENV, stdout=subprocess.PIPE) as process:
        data = process.stdout.read(MAX_DIFF_BYTES + 1)
        if len(data) > MAX_DIFF_BYTES:
            process.kill()
            return False
    if process.returncode:
        raise SystemExit(f"git diff-tree failed with exit code {process.returncode}")
    text = as_text(data).encode()
    if len(text) > MAX_DIFF_BYTES:
        return False
    out.write_bytes(text)
    return True


def write_workflow_files(repo, head, folder):
    folder.mkdir()
    for entry in git(repo, "ls-tree", "-r", "-z", head).split(b"\0")[:-1]:
        details, _, name = entry.partition(b"\t")
        kind, sha = details.decode().split()[1:]
        path = as_text(name)
        if kind != "blob" or not is_workflow_file(path):
            continue
        if any(part in ("", ".", "..") for part in path.split("/")):
            raise SystemExit(f"unsafe path: {path!r}")
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as file:
            file.write(git(repo, "cat-file", "blob", sha))


def read_pull(path):
    try:
        pull = json.loads(path.read_bytes())
        fields = {"number": pull["number"], "title": pull["title"], "body": pull["body"] or "", "author": pull["user"]["login"]}
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise SystemExit(f"not a GitHub pull request: {error!r}") from None
    if type(fields["number"]) is not int or not all(isinstance(fields[key], str) for key in ("title", "body", "author")):
        raise SystemExit("not a GitHub pull request: a field has the wrong type")
    return fields


def clear(out):
    out.mkdir(parents=True, exist_ok=True)
    for name in ("facts.json", "facts.json.part", "pr.json", "diff.patch", "protected.patch"):
        (out / name).unlink(missing_ok=True)
    workflows = out / "workflows"
    if workflows.is_symlink() or workflows.is_file():
        workflows.unlink()
    elif workflows.exists():
        shutil.rmtree(workflows)


def write_inputs(base, head, pr_file, out):
    clear(out)
    pull = read_pull(pr_file)
    repo = os.fsdecode(git(Path.cwd(), "rev-parse", "--show-toplevel").removesuffix(b"\n"))
    start = merge_base(repo, base, head)
    paths = [(raw, as_text(raw)) for raw in changed_paths(repo, start, head)]
    protected = [(raw, path) for raw, path in paths if is_protected(path)]
    (out / "pr.json").write_text(json.dumps(pull, indent=2) + "\n")
    write_workflow_files(repo, head, out / "workflows")
    fits = write_patch(repo, start, head, out / "diff.patch")
    if protected:
        protected_fits = write_patch(repo, start, head, out / "protected.patch", [raw for raw, _ in protected])
    else:
        (out / "protected.patch").touch()
        protected_fits = True
    facts = {
        "head": head,
        "protected_files": [path for _, path in protected],
        "protected": bool(protected),
        "needs_owner": any(needs_owner(path) for _, path in protected),
        "too_large": not fits,
        "protected_too_large": not protected_fits,
    }
    part = out / "facts.json.part"
    part.write_text(json.dumps(facts, indent=2) + "\n")
    part.replace(out / "facts.json")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--pr-file", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    write_inputs(args.base, args.head, args.pr_file, args.out)


if __name__ == "__main__":
    main()
