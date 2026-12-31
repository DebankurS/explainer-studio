from __future__ import annotations

import argparse
import math
import os

from explainer.command import Command, WrongUsage, ask
from explainer.result import Failed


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


def by_setting():
    from explainer.config import REMOTE, always_remote

    try:
        return {"setting": True} if always_remote() else {}
    except ValueError as error:
        fix = f"correct {REMOTE} in config.env, or in front of the command, then run the command again"
        raise Failed("bad_setting", f"{error}. Nothing was done.", fix) from None


def draft_options(parser):
    parser.add_argument("name", nargs="?", metavar="<name>", help="the video's name")
    parser.add_argument("--lines", type=line_numbers, metavar="12-15", help="draft only these narration lines, or one: --lines 12")
    shape_options(parser, "make this draft")
    parser.add_argument("--live", action="store_true", help="open the live preview instead (Remotion)")
    parser.add_argument("--remote", action="store_true", help="draw it on the GPU worker")


def run_draft(args):
    from explainer.draft import draft

    if args.live and args.lines:
        raise WrongUsage(args.command, "--live opens the whole video, so it doesn't take --lines.", "explainer draft --help")
    if args.live and args.remote:
        raise WrongUsage(args.command, "--live opens on this computer, so it doesn't take --remote.", "explainer draft --help")
    video = args.name or ask("Which video?", "<name>", args)
    return draft(video, lines=args.lines, fmt=args.format, live=args.live, remote=args.remote, **by_setting())


def use_settings():
    from explainer.config import unset_settings

    os.environ.update(unset_settings())


def narrate_there(parser):
    parser.add_argument("--remote", action="store_true", help="do the work on the GPU worker, also with Kokoro")


def narrate_options(parser):
    parser.add_argument("name", nargs="?", metavar="<name>", help="the video's name")
    parser.add_argument("--publish", action="store_true", help="use your publish voice for this video, from now on")
    parser.add_argument("--fresh", action="store_true", help="make every line again, not only new and changed ones")
    narrate_there(parser)
    parser.add_argument("--names-only", action="store_true", help="narrate nothing; only list the names that have no pronunciation yet")
    parser.add_argument("--finishing", action="store_true", help=argparse.SUPPRESS)


def run_narrate(args):
    if args.names_only and (args.publish or args.fresh):
        raise WrongUsage("narrate", "--names-only narrates nothing, so the only option it takes is --remote.", "explainer narrate --help")
    video = args.name or ask("Which video?", "<name>", args)
    use_settings()
    from explainer.narrate import names_only, narrate
    from explainer.render import Options

    options = Options(remote=args.remote, **by_setting())
    if args.names_only:
        return names_only(video, options=options)
    return narrate(video, args.publish, args.fresh, args.finishing, options=options)


def redo_options(parser):
    parser.add_argument("name", nargs="?", metavar="<name>", help="the video's name")
    parser.add_argument("phrase", nargs="?", metavar='"<phrase>"', help="words that the lines contain")
    narrate_there(parser)
    parser.add_argument("--publish", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--finishing", action="store_true", help=argparse.SUPPRESS)


def run_redo(args):
    video = args.name or ask("Which video?", "<name>", args)
    phrase = args.phrase or ask("Which words do the lines contain?", '"<phrase>"', args, f'explainer redo {video} "<phrase>"')
    use_settings()
    from explainer.narrate import redo
    from explainer.render import Options

    return redo(video, phrase, args.publish, args.finishing, options=Options(remote=args.remote, **by_setting()))


def move_options(parser):
    parser.add_argument("names", nargs="*", metavar="<name>", help="the videos' names")
    parser.add_argument(
        "--to",
        metavar="<folder>",
        help="a playlist, or a part of one such as basics/1_intro; made if needed. --to output takes videos out again",
    )


def run_move(args):
    videos = args.names or ask("Which video?", "<name>", args, "explainer move <name> --to <folder>").split()
    to = args.to or ask("To which folder in output/?", "--to", args, f"explainer move {' '.join(videos)} --to <folder>")
    from explainer.results import move

    return move(videos, to)


def result_options(parser, remote):
    shape_options(parser, "make the result")
    parser.add_argument("--4k", dest="quality", action="store_const", const="4k", default="1080", help="make it larger, in 4K")
    parser.add_argument("--remote", action="store_true", help=remote)
    parser.add_argument("--keep", action="store_true", help="keep the working files, for more changes")


def render_options(parser):
    parser.add_argument("name", nargs="?", metavar="<name>", help="the video's name")
    result_options(parser, "render on the GPU worker")


def run_render(args):
    video = args.name or ask("Which video?", "<name>", args)
    use_settings()
    from explainer.render import render

    return render(video, args.format, args.quality, args.remote, args.keep, **by_setting())


def finish_options(parser):
    parser.add_argument("names", nargs="*", metavar="<name>", help="the videos' names")
    parser.add_argument("--publish", action="store_true", help="use your publish voice for these videos, from now on")
    result_options(parser, "narrate and render on the GPU worker")
    parser.add_argument("--fresh", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--mixed", action="store_true", help=argparse.SUPPRESS)


def run_finish(args):
    videos = args.names or ask("Which video?", "<name>", args).split()
    use_settings()
    from explainer.finish import finish

    return finish(videos, args.publish, args.format, args.quality, args.remote, args.keep, args.fresh, args.mixed, **by_setting())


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


def play_options(parser):
    parser.add_argument("name", nargs="?", metavar="<name>", help="the video or playlist to open; without it, the library")


def run_play(args):
    from explainer.play import play

    return play(args.name)


EVERYDAY = {
    "new": Command("start a video", new_options, run_new),
    "draft": Command("make a quick preview", draft_options, run_draft),
    "finish": Command("narrate and render one or more videos", finish_options, run_finish),
}
OTHERS = {
    "narrate": Command("speak and check new and changed lines", narrate_options, run_narrate),
    "redo": Command("give the lines with a phrase a new take", redo_options, run_redo, example=' gradient_descent "rate"'),
    "render": Command("make the final result", render_options, run_render),
    "sheet": Command("make pictures of the newest render or draft, to check the layout", sheet_options, run_sheet),
    "play": Command("watch finished videos in the browser, until you press Ctrl+C", play_options, run_play),
    "move": Command("put finished videos in a folder", move_options, run_move, example=" gradient_descent --to ml"),
    "setup": Command("get this computer ready to make videos", setup_options, run_setup, example=""),
}
