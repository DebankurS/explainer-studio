from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import traceback
from collections.abc import Callable
from contextlib import redirect_stdout
from dataclasses import dataclass

from explainer.result import Result

INTERNAL = ("format-args",)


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


def shape_options(parser, what):
    shape = parser.add_mutually_exclusive_group()
    for fmt in ("vertical", "landscape"):
        shape.add_argument(f"--{fmt}", dest="format", action="store_const", const=fmt, help=f"{what} {fmt}")


def draft_options(parser):
    parser.add_argument("name", nargs="?", metavar="<name>", help="the video's name")
    parser.add_argument("--lines", type=line_numbers, metavar="12-15", help="draft only these narration lines, or one: --lines 12")
    shape_options(parser, "make this draft")
    parser.add_argument("--live", action="store_true", help="open the live preview instead (Remotion)")


def run_draft(args):
    from explainer.draft import draft

    if args.live and args.lines:
        raise WrongUsage(args.command, "--live opens the whole video, so it doesn't take --lines.", "explainer draft --help")
    return draft(args.name or ask("Which video?", "<name>", args), lines=args.lines, fmt=args.format, live=args.live)


def use_settings():
    from explainer.config import unset_settings

    os.environ.update(unset_settings())


def narrate_options(parser):
    parser.add_argument("name", nargs="?", metavar="<name>", help="the video's name")
    parser.add_argument("--publish", action="store_true", help="use your publish voice for this video, from now on")
    parser.add_argument("--fresh", action="store_true", help="make every line again")
    parser.add_argument("--names-only", action="store_true", help="only check that every name has a pronunciation")
    parser.add_argument("--finishing", action="store_true", help=argparse.SUPPRESS)


def run_narrate(args):
    if args.names_only and (args.publish or args.fresh):
        raise WrongUsage("narrate", "--names-only narrates nothing, so it doesn't go with other options.", "explainer narrate --help")
    video = args.name or ask("Which video?", "<name>", args)
    use_settings()
    from explainer.narrate import names_only, narrate

    return names_only(video) if args.names_only else narrate(video, args.publish, args.fresh, args.finishing)


def redo_options(parser):
    parser.add_argument("name", nargs="?", metavar="<name>", help="the video's name")
    parser.add_argument("phrase", nargs="?", metavar='"<phrase>"', help="words that the lines contain")
    parser.add_argument("--publish", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--finishing", action="store_true", help=argparse.SUPPRESS)


def run_redo(args):
    video = args.name or ask("Which video?", "<name>", args)
    phrase = args.phrase or ask("Which words do the lines contain?", '"<phrase>"', args, f'explainer redo {video} "<phrase>"')
    use_settings()
    from explainer.narrate import redo

    return redo(video, phrase, args.publish, args.finishing)


def result_options(parser):
    shape_options(parser, "make the result")
    parser.add_argument("--4k", dest="quality", action="store_const", const="4k", default="1080", help="make it larger, in 4K")
    parser.add_argument("--remote", action="store_true", help="render on the GPU worker")
    parser.add_argument("--keep", action="store_true", help="keep the working files, for more changes")


def render_options(parser):
    parser.add_argument("name", nargs="?", metavar="<name>", help="the video's name")
    result_options(parser)


def run_render(args):
    video = args.name or ask("Which video?", "<name>", args)
    use_settings()
    from explainer.render import render

    return render(video, args.format, args.quality, args.remote, args.keep)


def finish_options(parser):
    parser.add_argument("names", nargs="*", metavar="<name>", help="the videos' names")
    parser.add_argument("--publish", action="store_true", help="use your publish voice for these videos, from now on")
    result_options(parser)
    parser.add_argument("--fresh", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--mixed", action="store_true", help=argparse.SUPPRESS)


def run_finish(args):
    videos = args.names or ask("Which video?", "<name>", args).split()
    use_settings()
    from explainer.finish import finish

    return finish(videos, args.publish, args.format, args.quality, args.remote, args.keep, args.fresh, args.mixed)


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
    parser.add_argument("--gpu", action="store_true", help="set up or update the GPU worker instead of this computer")


def run_setup(args):
    from explainer.setup import setup

    if args.gpu:
        from explainer.worker import setup_gpu

        if args.check or args.training or args.models_only:
            raise WrongUsage("setup", "--gpu doesn't go with other options.", "explainer setup --gpu")
        return setup_gpu()
    return setup(check=args.check, training=args.training, models_only=args.models_only)


def fitting(pattern, what):
    def check(text):
        if not re.fullmatch(pattern, text, re.ASCII):
            raise argparse.ArgumentTypeError(f"{text!r} isn't {what}")
        return text

    return check


NAME = r"[A-Za-z0-9_][\w.-]*"
session_name = fitting(NAME, "a name: use letters, digits, - and _")
version_name = fitting(NAME, "a version, such as v2")
CLIPS = rf"{NAME}(\+{NAME})*"
clip_names = fitting(CLIPS, "a list of clips, such as 02_s02+02_s05")


def whole_number(text):
    if not re.fullmatch(r"[1-9]\d*", text, re.ASCII):
        raise argparse.ArgumentTypeError(f"{text!r} isn't a whole number above 0")
    return int(text)


def number_of_prompts(text):
    return 0 if text == "0" else whole_number(text)


def voice_new_options(parser):
    parser.add_argument("name", nargs="?", metavar="<name>", type=session_name, help="the session's name: a number of its own, then a word")
    parser.add_argument("--packs", nargs="+", metavar="core", help="the sentences to read (default: core numbers)")
    parser.add_argument("--talk", type=number_of_prompts, metavar="5", help="how many free-talk prompts to pick")
    parser.add_argument("--prompts", nargs="+", metavar="story", help="these free-talk prompts instead of random ones")


def run_voice_new(args):
    from explainer.voice_model import new_session

    name = args.name or ask("Which session?", "<name>", args)
    return new_session(name, args.packs and " ".join(args.packs), args.talk, args.prompts and " ".join(args.prompts))


def voice_record_options(parser):
    parser.add_argument("session", nargs="?", metavar="<session>", type=session_name, help="the session's name")
    parser.add_argument("take", nargs="?", metavar="<take>", type=session_name, help="the take (default: the first one not recorded yet)")
    parser.add_argument("--check", action="store_true", help="check a recorded take instead of recording")
    parser.add_argument("--choose-mic", action="store_true", help="choose another microphone")


def run_voice_record(args):
    from explainer.voice_model import check_take, record

    session = args.session or ask("Which session?", "<session>", args)
    if not args.check:
        return record(session, args.take, args.choose_mic, person_present())

    def choose(takes):
        found = ", ".join(takes) or "none"
        example = f"explainer voice record {session} part1 --check"
        return ask(f"Which take? ({found})", "<take>", args, example, f" Recorded so far: {found}.")

    return check_take(session, args.take, choose)


def voice_process_options(parser):
    parser.add_argument("--fresh", action="store_true", help="make every clip again, also those of unchanged sessions")


def run_voice_process(args):
    from explainer.voice_model import process

    return process(args.fresh)


def version_option(parser, what="the voice's version, such as v2"):
    parser.add_argument("version", nargs="?", metavar="<version>", type=version_name, help=what)


def voice_train_options(parser):
    version_option(parser)
    parser.add_argument("--epochs", type=whole_number, default=300, metavar="300", help="how long to train")


def run_voice_train(args):
    from explainer.voice_model import train

    return train(args.version or ask("Which version?", "<version>", args), args.epochs)


def voice_status_options(parser):
    version_option(parser, "the voice's version (default: the newest)")


def run_voice_status(args):
    from explainer.voice_model import status

    return status(args.version)


VOICE_STRING = "|".join(
    [
        r"kokoro:[a-z]{2}_[a-z]+(:\d+(\.\d+)?)?",
        rf"chatterbox:{CLIPS}",
        rf"mine:{CLIPS}",
        rf"mine:(base|ft(v\d+-)?\d+):{CLIPS}:(default|tuned)",
    ]
)
voice_string = fitting(VOICE_STRING, "a voice, such as kokoro:af_heart or chatterbox:s02+s05")


def voice_eval_options(parser):
    version_option(parser)
    parser.add_argument(
        "--checkpoints", nargs="+", type=whole_number, metavar="1800", help="the ones to score; without this, they are listed"
    )
    parser.add_argument("--refs", type=clip_names, metavar="02_s02+02_s05", help="the clips to imitate (default: s02+s05)")
    parser.add_argument(
        "--voices",
        nargs="+",
        type=voice_string,
        metavar="kokoro:af_heart",
        help="compare these voices on one scale, instead of checkpoints",
    )


def run_voice_eval(args):
    from explainer.voice_model import evaluate

    if args.voices:
        from explainer.voice_comparison import compare

        if args.version or args.checkpoints or args.refs:
            raise WrongUsage(
                "voice eval",
                "--voices doesn't go with a version or other options.",
                f"explainer voice eval --voices {' '.join(args.voices)}",
            )
        return compare(args.voices)
    return evaluate(args.version or ask("Which version?", "<version>", args), args.checkpoints, args.refs)


EVERYDAY = {
    "new": Command("start a video", new_options, run_new),
    "draft": Command("make a quick preview", draft_options, run_draft),
    "finish": Command("narrate and render one or more videos", finish_options, run_finish),
}
OTHERS = {
    "narrate": Command("speak and check every line", narrate_options, run_narrate),
    "redo": Command("give the lines with a phrase a new take", redo_options, run_redo, example=' gradient_descent "rate"'),
    "render": Command("make the final result", render_options, run_render),
    "sheet": Command("make pictures of the newest render or draft, to check the layout", sheet_options, run_sheet),
    "setup": Command("get this computer ready to make videos", setup_options, run_setup, example=""),
}
VOICE = {
    "voice new": Command("start a recording session", voice_new_options, run_voice_new, example=" 02_general"),
    "voice record": Command("record the next take", voice_record_options, run_voice_record, example=" 02_general"),
    "voice process": Command("turn recordings into checked clips", voice_process_options, run_voice_process, example=""),
    "voice train": Command("start training", voice_train_options, run_voice_train, example=" v2"),
    "voice status": Command("show how training is going", voice_status_options, run_voice_status, example=""),
    "voice eval": Command("score checkpoints, or compare voices", voice_eval_options, run_voice_eval, example=" v2"),
}
COMMANDS = {**EVERYDAY, **OTHERS, **VOICE}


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
