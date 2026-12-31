import argparse
import difflib
import sys
from importlib import import_module
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
app = import_module("explainer.app")
UPDATE = "uv run python scripts/dev.py docs"
TABLES = {"videos": {**app.EVERYDAY, **app.OTHERS}, "voice": app.VOICE}
IN_EVERY_COMMAND = ("help", "json")


def argument(action):
    value = action.metavar or action.dest.upper()
    if action.nargs in ("+", "*"):
        value += " …"
    if not action.option_strings:
        return value
    return action.option_strings[0] if action.nargs == 0 else f"{action.option_strings[0]} {value}"


def usage(command, parser):
    shown = [action for action in parser._actions if action.help != argparse.SUPPRESS and action.dest not in IN_EVERY_COMMAND]
    parts = [f"explainer {command}"]
    done = []
    for action in sorted(shown, key=lambda action: bool(action.option_strings)):
        if action in done:
            continue
        group = next((group._group_actions for group in parser._mutually_exclusive_groups if action in group._group_actions), [action])
        either = [one for one in group if one in shown]
        done += either
        text = "|".join(map(argument, either))
        parts.append(text if action.required else f"[{text}]")
    return " ".join(parts)


def table(commands, parsers):
    cells = [(f"`{usage(name, parsers[name])}`", command.summary) for name, command in commands.items()]
    rows = [f"| {' | '.join(cell.replace('|', chr(92) + '|') for cell in row)} |" for row in cells]
    return "\n".join(["| Command | What it does |", "|---|---|", *rows])


def markers(name):
    return f"<!-- commands: {name} (written by scripts/dev.py docs) -->", f"<!-- end of commands: {name} -->"


def with_tables(text):
    parsers = app.build_parser()[1]
    for name, commands in TABLES.items():
        start, end = markers(name)
        if text.count(start) != 1 or text.count(end) != 1 or text.index(start) > text.index(end):
            raise ValueError(f"it needs the line {start} once, and after it the line {end} once")
        before, after = text[: text.index(start)], text[text.index(end) :]
        text = f"{before}{start}\n\n{table(commands, parsers)}\n\n{after}"
    return text


def main(argv=None, readme=ROOT / "README.md"):
    parser = argparse.ArgumentParser(description="Write the command tables in README.md from the commands themselves.")
    parser.add_argument("--check", action="store_true", help="change nothing, and fail if a table is out of date")
    args = parser.parse_args(argv)
    old = readme.read_text(encoding="utf-8")
    try:
        new = with_tables(old)
    except ValueError as error:
        print(f"{readme.name}: {error}")
        return 1
    if new == old:
        print("the command tables are up to date")
        return 0
    if args.check:
        changed = difflib.unified_diff(old.splitlines(), new.splitlines(), readme.name, "the commands", n=0, lineterm="")
        print(*changed, f"{readme.name}: the command tables don't match the commands. To update them, run: {UPDATE}", sep="\n")
        return 1
    readme.write_text(new, encoding="utf-8")
    print(f"updated the command tables in {readme.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
