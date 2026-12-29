import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

MAX_DIFF_BYTES = 400_000
OWNER_PATHS = (".github", "scripts/review", "scripts/dev.py", "scripts/release.py")
PROTECTED_PATHS = (*OWNER_PATHS, ".claude", "agents.md", "claude.md", "contributing.md")
WORKFLOW_FILE = re.compile(r"\.github/workflows/[^/]+\.ya?ml|(.*/)?action\.ya?ml", re.DOTALL)
IMAGE_OR_FONT = {
    ".png": rb"\x89PNG\r\n\x1a\n",
    ".jpg": rb"\xff\xd8\xff",
    ".jpeg": rb"\xff\xd8\xff",
    ".gif": rb"GIF8[79]a",
    ".webp": rb"RIFF.{4}WEBP",
    ".ttf": rb"\x00\x01\x00\x00",
    ".otf": rb"OTTO",
    ".woff": rb"wOFF",
    ".woff2": rb"wOF2",
}
HIDDEN_BREAK = re.compile(r"\r(?!\n)|[\x00\x0b\x0c\x1c-\x1e\x85\u2028\u2029]")
COMMIT = re.compile(r"[0-9a-f]{40}")
DIFF = ["diff-tree", "-r", "--no-renames", "--ignore-submodules=none", "--submodule=short"]
PATCH = [*DIFF, "-p", "-W", "--text", "--no-ext-diff", "--no-textconv", "--no-color"]
GIT_ENV = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")} | {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_ATTR_NOSYSTEM": "1",
    "GIT_NO_REPLACE_OBJECTS": "1",
    "GIT_LITERAL_PATHSPECS": "1",
    "GIT_CONFIG_COUNT": "4",
    "GIT_CONFIG_KEY_0": "core.precomposeunicode",
    "GIT_CONFIG_VALUE_0": "false",
    "GIT_CONFIG_KEY_1": "core.hooksPath",
    "GIT_CONFIG_VALUE_1": os.devnull,
    "GIT_CONFIG_KEY_2": "core.fsmonitor",
    "GIT_CONFIG_VALUE_2": "false",
    "GIT_CONFIG_KEY_3": "core.splitIndex",
    "GIT_CONFIG_VALUE_3": "false",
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


def escape(found):
    code = ord(found[0])
    return f"\\x{code:02x}" if code < 256 else f"\\u{code:04x}"


def as_text(data):
    return HIDDEN_BREAK.sub(escape, data.decode(errors="backslashreplace"))


def is_plain_text(data):
    try:
        return "\0" not in data.decode()
    except UnicodeDecodeError:
        return False


def git(repo, *args, allowed=(0,), data=None, env=None):
    result = subprocess.run(["git", *args], cwd=repo, env=GIT_ENV | (env or {}), input=data, capture_output=True)
    if result.returncode not in allowed:
        raise SystemExit(f"git {args[0]} failed: {result.stderr!r}")
    return result.stdout


def merge_base(repo, base, head):
    for sha in (base, head):
        if not COMMIT.fullmatch(sha):
            raise SystemExit(f"not a full commit SHA: {sha!r}")
    if git(repo, "rev-parse", "--is-shallow-repository").strip() != b"false":
        raise SystemExit("this is a shallow clone: fetch the full history, then run this again")
    found = git(repo, "merge-base", "--all", base, head, allowed=(0, 1)).decode().split()
    if not found:
        raise SystemExit("the pull request shares no history with main")
    if len(found) > 1:
        raise SystemExit("more than one merge base: merge the latest main into the branch, then run this again")
    return found[0]


def check_tree(repo, commit):
    objects = os.fsdecode(git(repo, "rev-parse", "--path-format=absolute", "--git-path", "objects").removesuffix(b"\n"))
    with tempfile.TemporaryDirectory() as folder:
        env = {
            "GIT_INDEX_FILE": f"{folder}/index",
            "GIT_OBJECT_DIRECTORY": f"{folder}/objects",
            "GIT_ALTERNATE_OBJECT_DIRECTORIES": objects,
        }
        os.mkdir(env["GIT_OBJECT_DIRECTORY"])
        git(repo, "update-index", "-z", "--index-info", data=git(repo, "ls-tree", "-r", "-z", commit), env=env)
        rebuilt = git(repo, "write-tree", env=env)
    if rebuilt != git(repo, "rev-parse", "--verify", f"{commit}^{{tree}}"):
        raise SystemExit(f"malformed files in commit {commit}: git would not write this commit itself, so its diff can't be trusted")


def changed_files(repo, start, head):
    fields = git(repo, *DIFF, "--raw", "--no-abbrev", "-z", start, head).split(b"\0")[:-1]
    return [(name, as_text(name), details.decode()[1:].split()) for details, name in zip(fields[::2], fields[1::2], strict=True)]


def binary_summary(repo, path, details):
    _, dot, extension = path.casefold().rpartition(".")
    magic = IMAGE_OR_FONT.get(dot + extension)
    if magic is None or is_protected(path):
        return None
    sides = []
    for mode, sha in zip(details[:2], details[2:4], strict=True):
        if mode == "000000":
            sides.append("none")
            continue
        if mode != "100644":
            return None
        data = git(repo, "cat-file", "blob", sha)
        if not re.match(magic, data, re.DOTALL) or is_plain_text(data):
            return None
        sides.append(f"{len(data)} bytes, blob {sha}")
    return f"Content not shown: binary image or font {json.dumps(path)}, old: {sides[0]}, new: {sides[1]}\n"


def read_diff(repo, start, head, names):
    if sum(len("diff --git a/ b/\n") + 2 * len(name) for name in names) > MAX_DIFF_BYTES:
        return None
    if not names:
        return b""
    command = ["git", *PATCH, start, head, "--", *names]
    with subprocess.Popen(command, cwd=repo, env=GIT_ENV, stdout=subprocess.PIPE) as process:
        data = process.stdout.read(MAX_DIFF_BYTES + 1)
        if len(data) > MAX_DIFF_BYTES:
            process.kill()
            return None
    if process.returncode:
        raise SystemExit(f"git diff-tree failed with exit code {process.returncode}")
    return data


def write_patch(repo, start, head, out, names, summaries=()):
    data = read_diff(repo, start, head, names)
    if data is None:
        return False
    text = ("".join(summaries) + as_text(data)).encode()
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
        target = folder / path
        content = git(repo, "cat-file", "blob", sha)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as file:
                file.write(content)
        except OSError as error:
            raise SystemExit(f"can't write {path[:200]!r}: {error.strerror}") from None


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
    for name in ("facts.json.part", "pr.json", "diff.patch", "protected.patch"):
        (out / name).unlink(missing_ok=True)
    workflows = out / "workflows"
    if workflows.is_symlink() or workflows.is_file():
        workflows.unlink()
    elif workflows.exists():
        shutil.rmtree(workflows)


def write_inputs(base, head, pr_file, out):
    out.mkdir(parents=True, exist_ok=True)
    (out / "facts.json").unlink(missing_ok=True)
    pull = read_pull(pr_file)
    clear(out)
    repo = os.fsdecode(git(Path.cwd(), "rev-parse", "--show-toplevel").removesuffix(b"\n"))
    start = merge_base(repo, base, head)
    for commit in (start, head):
        check_tree(repo, commit)
    files = changed_files(repo, start, head)
    protected = [(name, path) for name, path, _ in files if is_protected(path)]
    summaries = {name: summary for name, path, details in files if (summary := binary_summary(repo, path, details))}
    shown = [name for name, _, _ in files if name not in summaries]
    (out / "pr.json").write_text(json.dumps(pull, indent=2) + "\n")
    write_workflow_files(repo, head, out / "workflows")
    fits = write_patch(repo, start, head, out / "diff.patch", shown, summaries.values())
    protected_fits = write_patch(repo, start, head, out / "protected.patch", [name for name, _ in protected])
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
    try:
        write_inputs(args.base, args.head, args.pr_file, args.out)
    except OSError as error:
        raise SystemExit(f"stopped: {error.strerror}") from None


if __name__ == "__main__":
    main()
