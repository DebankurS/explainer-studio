from __future__ import annotations

import argparse
import json
import math
import sys
import traceback
from collections.abc import Callable
from contextlib import redirect_stdout
from dataclasses import dataclass

from explainer.result import Result

INTERNAL = (
    "collect",
    "assemble",
    "redo",
    "retake-failed",
    "words",
    "level",
    "terms",
    "timings",
    "finalize",
    "format-args",
)


class WrongUsage(Exception):
    def __init__(self, command, message, next_step, reason="wrong_usage"):
        super().__init__(message)
        self.result = Result(False, command, reason=reason, message=message, next=next_step)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        command = self.prog.partition(" ")[2] or None
        raise WrongUsage(command, f"That command isn't right: {message}.", f"{self.prog} --help")


@dataclass(frozen=True)
class Command:
    summary: str
    add_options: Callable
    run: Callable
    use_instead: str | None = None
    example: str = " gradient_descent"


def person_present():
    return sys.stdin.isatty() and sys.stderr.isatty()


def ask(question, option, args, example=None, choices=""):
    answer = ""
    if person_present() and not args.json:
        print(question, end=" ", file=sys.stderr, flush=True)
        try:
            answer = input().strip()
        except EOFError:
            print(file=sys.stderr)
    if not answer:
        example = example or f"explainer {args.command} {option}"
        raise WrongUsage(args.command, f"{option} is missing.{choices}", example, "missing_option")
    return answer


def seconds(text):
    value = float(text)
    if not (math.isfinite(value) and value > 0):
        raise argparse.ArgumentTypeError(f"{text} isn't a number of seconds above 0")
    return value


def sheet_options(parser):
    parser.add_argument("name", nargs="?", metavar="<name>", help="the video's name")
    parser.add_argument("--every", type=seconds, help=argparse.SUPPRESS)
    parser.add_argument("--file", help=argparse.SUPPRESS)


def run_sheet(args):
    from explainer.sheet import sheet

    return sheet(args.name or ask("Which video?", "<name>", args), every=args.every, file=args.file)


def line_numbers(text):
    from explainer.ranges import line_range

    try:
        return line_range(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from None


def draft_options(parser):
    parser.add_argument("name", nargs="?", metavar="<name>", help="the video's name")
    parser.add_argument("--lines", type=line_numbers, metavar="12-15", help="draft only these narration lines, or one: --lines 12")
    shape = parser.add_mutually_exclusive_group()
    for fmt in ("vertical", "landscape"):
        shape.add_argument(f"--{fmt}", dest="format", action="store_const", const=fmt, help=f"make this draft {fmt}")
    parser.add_argument("--live", action="store_true", help="open the live preview instead (Remotion)")


def run_draft(args):
    from explainer.draft import draft

    if args.live and args.lines:
        raise WrongUsage(args.command, "--live opens the whole video, so it doesn't take --lines.", "explainer draft --help")
    return draft(args.name or ask("Which video?", "<name>", args), lines=args.lines, fmt=args.format, live=args.live)


def style_name(text):
    from explainer.new import STYLES

    if text not in STYLES:
        raise argparse.ArgumentTypeError(f"the style must be {' or '.join(STYLES)}")
    return text


def new_options(parser):
    parser.add_argument("name", nargs="?", metavar="<name>", help="the video's name, such as gradient_descent")
    parser.add_argument("--style", type=style_name, metavar="manim|remotion|voiceover", help="how the video is made")
    parser.add_argument("--vertical", action="store_true", help="make it 9:16 instead of 16:9")


def ask_style(name, args):
    from explainer.new import STYLES

    listed = "".join(f"\n  {number}) {style:<11}{what}" for number, (style, what) in enumerate(STYLES.items(), 1))
    example = f"explainer new {name} --style manim{' --vertical' if args.vertical else ''}"
    answer = ask(f"Which style?{listed}\nChoose 1-{len(STYLES)}:", "--style", args, example, f" The styles are:{listed}")
    style = dict(zip("123", STYLES)).get(answer, answer)
    if style not in STYLES:
        raise WrongUsage("new", f"{answer!r} isn't one of the styles.", example)
    return style


def run_new(args):
    from explainer.new import name_problem, new

    name = args.name or ask("What is the video's name?", "<name>", args)
    return name_problem(name) or new(name, args.style or ask_style(name, args), args.vertical)


def setup_options(parser):
    parser.add_argument("--check", action="store_true", help="change nothing; only show what is ready and what is missing")
    parser.add_argument("--training", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--models-only", action="store_true", help=argparse.SUPPRESS)


def run_setup(args):
    from explainer.setup import setup

    return setup(check=args.check, training=args.training, models_only=args.models_only)


def names_option(parser):
    parser.add_argument("names", nargs="*", metavar="<name>", help="the videos' names")


def not_ready(args):
    names = [name for name in args.names if name]
    shown = f'"{" ".join(names)}"' if len(names) > 1 else (names or ["<name>"])[0]
    return Result(
        False,
        args.command,
        names[0] if len(names) == 1 else None,
        reason="not_ready",
        message=f"explainer {args.command} isn't ready yet. Until it is, make does this.",
        next=COMMANDS[args.command].use_instead.format(shown),
    )


EVERYDAY = {
    "new": Command("start a video", new_options, run_new),
    "draft": Command("make a quick preview", draft_options, run_draft),
    "finish": Command("narrate and render one or more videos", names_option, not_ready, "make finish video={}"),
}
OTHERS = {
    "sheet": Command("make pictures of the newest render or draft, to check the layout", sheet_options, run_sheet),
    "setup": Command("get this computer ready to make videos", setup_options, run_setup, example=""),
}
COMMANDS = {**EVERYDAY, **OTHERS}


def summary(name):
    command = COMMANDS[name]
    return command.summary + (f" (not ready yet: use make {name})" if command.use_instead else "")


def help_text():
    lines = lambda names: [f"  {f'explainer {name}{COMMANDS[name].example}':<36}{summary(name)}" for name in names]
    return "\n".join(
        [
            "usage: explainer <command> [options]",
            "",
            "Turns a script into a narrated video.",
            "",
            "From script to finished video:",
            *lines(EVERYDAY),
            "",
            "Other commands:",
            *lines(OTHERS),
            "",
            "Options of every command:",
            f"  {'--help':<36}explain the command",
            f"  {'--json':<36}print the result as one JSON object",
            "",
        ]
    )


def build_parser():
    parser = Parser(prog="explainer", allow_abbrev=False)
    parser.format_help = help_text
    parser.add_argument("--json", action="store_true")
    commands = parser.add_subparsers(dest="command", metavar="<command>", parser_class=Parser)
    parsers = {}
    for name, command in COMMANDS.items():
        parsers[name] = commands.add_parser(
            name,
            allow_abbrev=False,
            description=summary(name)[0].upper() + summary(name)[1:] + ".",
            epilog=f"example: explainer {name}{command.example}",
        )
        command.add_options(parsers[name])
        parsers[name].add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="print the result as one JSON object")
    return parser, parsers


def parse(argv):
    parser, parsers = build_parser()
    named = next((word for word in argv if not word.startswith("-")), None)
    if named is not None and named not in COMMANDS:
        raise WrongUsage(None, f"There is no command called {named!r}.", "explainer --help")
    args, unknown = parser.parse_known_args(argv)
    if unknown:
        owner = parsers.get(args.command, parser)
        owner.error(f"it doesn't take {' '.join(unknown)}")
    if args.command is None:
        raise WrongUsage(None, "No command was given.", "explainer --help")
    return args


def execute(argv):
    args = None
    try:
        args = parse(argv)
        with redirect_stdout(sys.stderr):
            result = COMMANDS[args.command].run(args)
        return result, 0 if result.ok else 1
    except WrongUsage as error:
        return error.result, 2
    except KeyboardInterrupt:
        return Result(
            False, args and args.command, reason="stopped", message="Stopped before it was done.", next="run the command again"
        ), 1
    except Exception as error:
        traceback.print_exc()
        message = f"Something went wrong that this command didn't expect: {error}"
        return Result(
            False, args and args.command, reason="unexpected_error", message=message, next="read the error above, then try again"
        ), 1


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in INTERNAL:
        from explainer.cli import main as run_step

        return run_step(argv)
    result, code = execute(argv)
    if "--json" in argv:
        print(json.dumps(result.as_dict()))
    else:
        print(result.as_text(), file=sys.stdout if result.ok else sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
