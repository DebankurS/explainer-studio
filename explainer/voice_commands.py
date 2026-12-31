from __future__ import annotations

import argparse
import re

from explainer.command import Command, WrongUsage, ask, person_present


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


VOICE = {
    "voice new": Command("start a recording session", voice_new_options, run_voice_new, example=" 02_general"),
    "voice record": Command("record and check a take", voice_record_options, run_voice_record, example=" 02_general"),
    "voice process": Command("turn recordings into checked clips", voice_process_options, run_voice_process, example=""),
    "voice train": Command("train your voice on the GPU worker, in the background", voice_train_options, run_voice_train, example=" v2"),
    "voice status": Command("show how training is going, and the saved checkpoints", voice_status_options, run_voice_status, example=""),
    "voice eval": Command("score checkpoints, or compare voices of any engine", voice_eval_options, run_voice_eval, example=" v2"),
}
