import argparse
import json
import re
import sys
import tomllib
from itertools import zip_longest
from pathlib import Path

NAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,98}[a-z0-9])?")
VERSION = re.compile(r"[0-9][0-9a-z.!+]{0,99}")


def read_versions(path):
    versions = {}
    for package in tomllib.loads(path.read_text(encoding="utf-8"))["package"]:
        name, version = package["name"], package["version"]
        if not NAME.fullmatch(name) or not VERSION.fullmatch(version):
            raise ValueError("a package has an unusual name or version")
        versions.setdefault(name, set()).add(version)
    if not versions:
        raise ValueError("a lock file lists no packages")
    return versions


def compare(old, new):
    changed = []
    for name in sorted(old.keys() | new.keys()):
        before, after = old.get(name, set()), new.get(name, set())
        pairs = zip_longest(sorted(before - after), sorted(after - before))
        changed += [{"name": name, "old": was, "new": now} for was, now in pairs]
    return changed


def describe(package):
    name, old, new = package["name"], package["old"], package["new"]
    if old is None:
        return f"- `{name}`: {new} is new"
    return f"- `{name}`: {old} is gone" if new is None else f"- `{name}`: {old} to {new}"


def main():
    parser = argparse.ArgumentParser(description="List the packages whose version differs between two lock files.")
    parser.add_argument("--old", required=True, type=Path)
    parser.add_argument("--new", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path, help="the JSON file to write")
    args = parser.parse_args()
    changed = compare(read_versions(args.old), read_versions(args.new))
    args.out.write_text(json.dumps(changed, indent=2) + "\n", encoding="utf-8")
    print("\n".join(["## Newest packages", "", *(map(describe, changed) if changed else ["Every package is already the newest."]), ""]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
