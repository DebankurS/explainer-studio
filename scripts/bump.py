import datetime
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = ["plugin.json", ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json", "gemini-extension.json"]
PARTS = ("major", "minor", "patch")


def current():
    return json.loads((ROOT / "plugin.json").read_text())["version"]


def next_version(version, part):
    major, minor, patch = (int(x) for x in version.split("."))
    if part == "major":
        return f"{major + 1}.0.0"
    if part == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def main(arg):
    old = current()
    new = next_version(old, arg) if arg in PARTS else arg
    if not re.fullmatch(r"\d+\.\d+\.\d+", new):
        sys.exit(
            f"{arg!r} isn't a version or a part of one. Run: uv run python scripts/dev.py bump patch|minor|major|X.Y.Z "
            "(or: make bump part=patch|minor|major, or version=X.Y.Z)"
        )
    if tuple(map(int, new.split("."))) <= tuple(map(int, old.split("."))):
        sys.exit(f"{new} is not newer than {old}")
    changelog = ROOT / "CHANGELOG.md"
    text = changelog.read_text()
    head, sep, rest = text.partition("## Unreleased\n")
    if not sep:
        sys.exit("CHANGELOG.md has no '## Unreleased' section")
    if not rest.lstrip().startswith("###") and not rest.lstrip().startswith("-"):
        sys.exit("the Unreleased section is empty: describe the changes before releasing")
    changelog.write_text(f"{head}## Unreleased\n\n## {new} ({datetime.date.today()})\n{rest}")
    for name in FILES:
        path = ROOT / name
        path.write_text(path.read_text().replace(f'"version": "{old}"', f'"version": "{new}"'))
    print(f"{old} -> {new}: {', '.join(FILES)} and CHANGELOG.md. Merging this to main tags v{new} and creates the release.")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
