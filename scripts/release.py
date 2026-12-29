import argparse
import datetime
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION_FILES = ("plugin.json", ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json", "gemini-extension.json")
CHANGELOG = "CHANGELOG.md"
GUIDE = "changes/README.md"
LEVELS = ("major", "minor", "patch", "none")
NOTE = re.compile(rf"changes/[a-z0-9][a-z0-9-]*\.({'|'.join(LEVELS)})\.md")
VERSION = re.compile(r'"version": "(\d+\.\d+\.\d+)"')
HEADING = re.compile(r"^## (\S+) \((\d{4}-\d\d-\d\d)\)$", re.M)
NOT_SHIPPED = ("tests/", ".github/", ".claude/", "scripts/review/", "docs/", "changes/")
NOT_SHIPPED_FILES = (
    "README.md",
    "CONTRIBUTING.md",
    *(f"scripts/{name}.py" for name in ("dev", "release", "check_manifests", "check_agent_docs")),
)


class Stop(Exception):
    pass


def output(*command, cwd=ROOT, data=None):
    try:
        done = subprocess.run(command, cwd=cwd, input=data, capture_output=True)
    except FileNotFoundError:
        raise Stop(f"{command[0]} isn't installed") from None
    if done.returncode:
        raise Stop(f"{' '.join(command[:3])} failed: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout


def git(*args, cwd=ROOT):
    return output("git", *args, cwd=cwd).decode().strip()


def split(data):
    return [name.decode(errors="backslashreplace") for name in data.split(b"\0") if name]


def as_text(data):
    try:
        return data.decode().replace("\r\n", "\n")
    except UnicodeDecodeError:
        return None


def read_commit(commit):
    entries = [
        entry.split("\t", 1) for entry in split(output("git", "ls-tree", "-r", "-z", commit, "--", "changes", CHANGELOG, *VERSION_FILES))
    ]
    files = {name: None for _, name in entries}
    plain = [(name, details.split()[2]) for details, name in entries if details.startswith("100")]
    data = output("git", "cat-file", "--batch", data="".join(f"{sha}\n" for _, sha in plain).encode())
    for name, _ in plain:
        header, _, data = data.partition(b"\n")
        size = int(header.split()[2])
        files[name], data = as_text(data[:size]), data[size + 1 :]
    return files


def read_folder():
    listed = split(output("git", "ls-files", "-c", "-o", "--exclude-standard", "-z", "--", "changes"))
    files = {}
    for name in (*listed, CHANGELOG, *VERSION_FILES):
        path = ROOT / name
        if path.is_symlink():
            files[name] = None
        elif path.is_file():
            files[name] = as_text(path.read_bytes())
    return files


def notes(files):
    return {name: text for name, text in files.items() if name.startswith("changes/") and name != GUIDE}


def level(name):
    return NOTE.fullmatch(name)[1]


def note_problem(name, text):
    if not NOTE.fullmatch(name):
        return "name it <short-name>.<level>.md, with small letters, digits and hyphens, and the level major, minor, patch or none"
    if text is None:
        return "this isn't a plain text file"
    if not text.strip():
        return "it has no text"
    if level(name) == "none":
        return None
    if re.search(r"^##? ", text, re.M):
        return "a line starts with # or ##, which would end the changelog section: use ### for headings"
    if not re.match(r"### \S.*\n\s*\S", text.strip()):
        return "start with a ### heading, then say what changes for users"
    return None


def check_notes(files):
    problems = [f"{name}: {problem}" for name, text in notes(files).items() if (problem := note_problem(name, text))]
    if problems:
        raise Stop("\n".join([*problems, f"See {GUIDE}."]))


def read_version(files):
    found = {name: VERSION.findall(files.get(name) or "") for name in VERSION_FILES}
    versions = {version for matches in found.values() for version in matches}
    if len(versions) != 1 or any(len(matches) != 1 for matches in found.values()):
        raise Stop(f"the version files must each hold the same version once, but have: {found}")
    return versions.pop()


def next_version(version, highest):
    major, minor, patch = map(int, version.split("."))
    if highest == "major" and major:
        return f"{major + 1}.0.0"
    if highest in ("major", "minor"):
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def plan(files, names, date, wanted=None):
    old = read_version(files)
    names = sorted(names, key=lambda name: (LEVELS.index(level(name)), name))
    visible = [name for name in names if level(name) != "none"]
    if not visible:
        return None
    new = next_version(old, level(visible[0]))
    if wanted and wanted != new:
        if wanted != "1.0.0" or not old.startswith("0."):
            raise Stop(f"{wanted!r} can't be chosen: the notes decide the version. Only the step from 0.x to 1.0.0 is made by name.")
        new = wanted
    section = "\n\n".join([f"## {new} ({date})", *(files[name].strip() for name in visible)])
    head, found, rest = (files.get(CHANGELOG) or "").partition("\n## ")
    if not found:
        raise Stop(f"{CHANGELOG} has no version to add the new one above")
    changed = {name: files[name].replace(f'"version": "{old}"', f'"version": "{new}"') for name in VERSION_FILES}
    changed[CHANGELOG] = f"{head}\n{section}\n\n## {rest}"
    return old, new, section, changed | dict.fromkeys(names)


def is_shipped(path):
    if path.startswith("docs/agents/"):
        return True
    return not path.startswith(NOT_SHIPPED) and path not in NOT_SHIPPED_FILES


def check_release(before, after, changed):
    by_hand = Stop(
        "The version was changed by hand, or this release doesn't match its notes.\n"
        f"Undo the changes to {CHANGELOG} and the version files, and describe your change in a note instead (see {GUIDE}).\n"
        "Only `uv run python -S -P scripts/dev.py release` changes the version. To correct a release, correct its notes first."
    )
    used = notes(before).keys() - notes(after).keys()
    heading = HEADING.search(after.get(CHANGELOG) or "")
    if not used or not heading:
        raise by_hand
    wanted = heading[1] if heading[1] == "1.0.0" else None
    planned = plan(before, used, heading[2], wanted)
    if not planned:
        raise by_hand
    expected = planned[3]
    if any(after.get(name) != text for name, text in expected.items()) or changed != expected.keys():
        raise by_hand


def check(base):
    after = read_folder()
    check_notes(after)
    if not base:
        print(f"change notes ok: {len(notes(after))} waiting for the next release")
        return
    start = git("merge-base", base, "HEAD")
    before = read_commit(start)
    changed = set(split(output("git", "diff", "--name-only", "--no-renames", "-z", start)))
    changed |= set(split(output("git", "ls-files", "-o", "--exclude-standard", "-z")))
    edited = any(VERSION.findall(before.get(name) or "") != VERSION.findall(after.get(name) or "") for name in VERSION_FILES)
    if edited or (CHANGELOG in changed and notes(before).keys() - notes(after).keys()):
        check_release(before, after, changed)
        print("change notes ok: this release matches its notes")
        return
    shipped = sorted(filter(is_shipped, changed))
    if shipped and not changed & (notes(before).keys() | notes(after).keys()):
        shown = "\n".join(f"- {path}" for path in shipped[:10]) + (f"\n- and {len(shipped) - 10} more" if len(shipped) > 10 else "")
        raise Stop(
            f"This changes files that people get, but has no note in changes/:\n{shown}\n"
            "Add changes/<short-name>.<level>.md. The level is patch for a fix, minor for something new, major if something breaks, "
            f"or none if nobody will notice. See {GUIDE}."
        )
    print("change notes ok")


def is_merged(sha, commit):
    return subprocess.run(["git", "merge-base", "--is-ancestor", sha, commit], cwd=ROOT, capture_output=True).returncode == 0


def check_remote(commit, old, new):
    lines = git("ls-remote", "origin", "refs/heads/release/*", f"refs/tags/v{old}", f"refs/tags/v{new}").splitlines()
    refs = {ref: sha for sha, ref in (line.split("\t") for line in lines)}
    for ref, sha in refs.items():
        if ref.startswith("refs/heads/") and not is_merged(sha, commit):
            name = ref.removeprefix("refs/heads/")
            raise Stop(f"{name} is already on GitHub: merge its pull request, or close it and delete the branch, then run this again")
    if f"refs/tags/v{new}" in refs:
        raise Stop(f"v{new} already exists on GitHub")
    if f"refs/tags/v{old}" not in refs:
        raise Stop(f"v{old} is on main but has no tag yet: wait for its CI run on main, or run it again if it failed")


def open_release(commit, new, section, changed):
    branch = f"release/{new}"
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder) / "main"
        git("worktree", "add", "--quiet", "--detach", str(work), commit)
        try:
            for name, text in changed.items():
                if text is None:
                    (work / name).unlink()
                else:
                    (work / name).write_text(text, encoding="utf-8", newline="\n")
            git("add", "--all", cwd=work)
            git("commit", "--quiet", "-m", f"Release {new}", cwd=work)
            head = git("rev-parse", "HEAD", cwd=work)
            git("push", "--quiet", "origin", f"HEAD:refs/heads/{branch}", cwd=work)
        finally:
            git("worktree", "remove", "--force", str(work))
    body = f"Made by `scripts/dev.py release` from the notes in `changes/`. Merging it releases v{new}.\n\n{section}\n"
    try:
        url = output("gh", "pr", "create", "--base", "main", "--head", branch, "--title", f"Release {new}", "--body", body).decode().strip()
    except Stop as error:
        raise Stop(f"{error}\n{branch} is on GitHub without a pull request: delete that branch, then run this again") from None
    try:
        output("gh", "pr", "merge", url, "--auto", "--merge", "--match-head-commit", head)
    except Stop as error:
        raise Stop(f"{error}\nThe release is ready, but won't merge by itself. Merge it when its checks have passed: {url}") from None
    print(f"\n{url}\nIt merges by itself when its checks pass, and CI then releases v{new}.")
    print('If something else merges first, press "Update branch" on that page.')


def release(wanted, dry_run):
    git("fetch", "--quiet", "--no-tags", "origin", "main")
    commit = git("rev-parse", "FETCH_HEAD")
    files = read_commit(commit)
    check_notes(files)
    planned = plan(files, notes(files), datetime.date.today(), wanted)
    if not planned:
        print("nothing to release: no note in changes/ on main describes a change that users notice")
        return
    old, new, section, changed = planned
    check_remote(commit, old, new)
    print(f"{old} -> {new}\n\n{section}", flush=True)
    if dry_run:
        print("\nThis was a dry run: nothing was changed.")
        return
    open_release(commit, new, section, changed)


def main():
    parser = argparse.ArgumentParser(prog="release.py")
    tasks = parser.add_subparsers(dest="task", required=True)
    tasks.add_parser("check").add_argument("--base")
    making = tasks.add_parser("release")
    making.add_argument("version", nargs="?")
    making.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        check(args.base) if args.task == "check" else release(args.version, args.dry_run)
    except Stop as stop:
        sys.exit(str(stop))


if __name__ == "__main__":
    main()
