from __future__ import annotations

import argparse
import json
import sys
import traceback
from contextlib import redirect_stdout

from explainer.command import WrongUsage
from explainer.result import Failed, Result, stopped
from explainer.video_commands import EVERYDAY, OTHERS
from explainer.voice_commands import VOICE

INTERNAL = ("format-args",)
COMMANDS = {**EVERYDAY, **OTHERS, **VOICE}


class Parser(argparse.ArgumentParser):
    def error(self, message):
        command = self.prog.partition(" ")[2] or None
        raise WrongUsage(command, f"That command isn't right: {message}.", f"{self.prog} --help")


def command_lines(names):
    return [f"  {f'explainer {name}{COMMANDS[name].example}':<40}{COMMANDS[name].summary}" for name in names]


def voice_help():
    return "\n".join(["usage: explainer voice <step> [options]", "", "Makes your own voice.", "", *command_lines(VOICE), ""])


def help_text():
    return "\n".join(
        [
            "usage: explainer <command> [options]",
            "",
            "Turns a script into a narrated video.",
            "",
            "From script to finished video:",
            *command_lines(EVERYDAY),
            "",
            "Other commands:",
            *command_lines(OTHERS),
            "",
            "Making your own voice:",
            *command_lines(VOICE),
            "",
            "Options of every command:",
            f"  {'--help':<40}explain the command",
            f"  {'--json':<40}print the result as one JSON object",
            "",
        ]
    )


def build_parser():
    parser = Parser(prog="explainer", allow_abbrev=False)
    parser.format_help = help_text
    parser.add_argument("--json", action="store_true")
    commands = parser.add_subparsers(dest="command", metavar="<command>", parser_class=Parser)
    voice = commands.add_parser("voice", allow_abbrev=False)
    voice.format_help = voice_help
    voice.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    steps = voice.add_subparsers(dest="step", metavar="<step>", parser_class=Parser)
    parsers = {}
    for name, command in COMMANDS.items():
        parsers[name] = (steps if name in VOICE else commands).add_parser(
            name.removeprefix("voice "),
            allow_abbrev=False,
            description=command.summary[0].upper() + command.summary[1:] + ".",
            epilog=f"example: explainer {name}{command.example}",
        )
        command.add_options(parsers[name])
        parsers[name].add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="print the result as one JSON object")
    return parser, parsers


def parse(argv):
    parser, parsers = build_parser()
    named = next((word for word in argv if not word.startswith("-")), None)
    if named is not None and named not in {name.split()[0] for name in COMMANDS}:
        raise WrongUsage(None, f"There is no command called {named!r}.", "explainer --help")
    args, unknown = parser.parse_known_args(argv)
    if args.command == "voice":
        if args.step is None:
            raise WrongUsage("voice", "It isn't clear which voice step to run.", "explainer voice --help")
        args.command = f"voice {args.step}"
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
    except Failed as error:
        return stopped(args.command, None, error), 1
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
