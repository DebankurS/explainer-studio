from contextlib import contextmanager, nullcontext

from explainer import config
from explainer.config import ROOT
from explainer.formats import format_args, saved_format
from explainer.ranges import DRAFT_LINES, frame_range, past_the_end
from explainer.render import Options, check_worker
from explainer.result import Failed, Result, stopped
from explainer.script import draft_track
from explainer.timings import Stopwatch
from explainer.video import (
    OnWorker,
    open_video,
    remotion_project,
    remotion_tool,
    run_on_worker,
    run_scene,
    run_tool,
    unlisted_names,
)
from explainer.voice import PRONUNCIATIONS_FILE, VOICE_MINE, VOICE_PUBLISH, saved_voice

VOICES = (VOICE_MINE, VOICE_PUBLISH)


def chosen(timeline, lines):
    if lines and lines[1] > len(timeline):
        raise Failed("no_such_line", f"{past_the_end(*lines, len(timeline))}.".capitalize(), "choose lines that the video has")
    return timeline[lines[0] - 1 : lines[1]] if lines else timeline


def notes(timeline):
    said, silent = [], [line["index"] for line in timeline if not line["file"]]
    if silent and len(timeline) == 1:
        said.append("1 line has no audio yet, so its length is estimated and it is silent.")
    elif silent:
        which = f" ({', '.join(map(str, silent))})" if len(silent) < len(timeline) else ""
        verb = "has" if len(silent) == 1 else "have"
        said.append(
            f"{len(silent)} of {len(timeline)} lines {verb} no audio yet, so their lengths are estimated and they are silent{which}."
        )
    names = unlisted_names(timeline)
    if names:
        count = "1 name has" if len(names) == 1 else f"{len(names)} names have"
        said.append(f"{count} no pronunciation yet. Before narrating, add each one to explainer/{PRONUNCIATIONS_FILE.name}:")
    return said, names


def draft_remotion(video, work, lines, fmt, live, worker):
    remotion = [] if worker else remotion_tool()
    script, public = work / "script.md", work / "public"
    timeline = draft_track(script, VOICES, work / "voice", public, saved_voice(work)) if script.is_file() else []
    if not timeline:
        raise Failed(
            "no_lines",
            f"{video} has no narration to draft yet.",
            f"write .work/{video}/script.md, one paragraph for each line, then draft again",
        )
    drafted = chosen(timeline, lines)
    entry, *project = remotion_project(work)
    shape = fmt or saved_format(work)
    props = f"--props={format_args(video, shape)['props']}"
    if live:
        said, names = notes(timeline)
        print("\n".join([*said, *(f"  {name['name']} (line {name['line']})" for name in names)]))
        print("Opening the live preview. Press Ctrl+C to close it.", flush=True)
        given = [props] if fmt or shape != "landscape" else []
        try:
            code = run_tool([*remotion, "studio", entry, *project, *given], cwd=ROOT, keyboard=True)
        except KeyboardInterrupt:
            code = 0
        return code, None, timeline, shape
    mp4 = work / "draft.mp4"
    frames = ["--frames={}-{}".format(*frame_range(timeline, *lines))] if lines else []
    small = ["--scale=0.25", "--jpeg-quality=60", "--log=error"]
    if worker:
        return run_on_worker(video, work, worker, "remotion-draft", props, *frames, *small)[0], mp4, drafted, shape
    code = run_tool([*remotion, "render", entry, "Video", str(mp4), *project, props, *frames, *small], cwd=ROOT)
    return code, mp4, drafted, shape


def draft_manim(video, work, lines, fmt, worker):
    shape = fmt or saved_format(work)
    sizes = format_args(video, shape)
    drafted_lines = "{}-{}".format(*lines) if lines else ""
    options = ["-ql", "-r", sizes["draft_size"], "--disable_caching"]
    code, scene, timeline = run_scene(video, work, options, {DRAFT_LINES: drafted_lines}, worker)
    if timeline is None:
        return code or 1, None, [], shape
    drafted = chosen(timeline, lines)
    return code, work / "media/videos" / video / sizes["draft_media"] / f"{scene}.mp4", drafted, shape


@contextmanager
def on_worker(video, lines, options):
    typed = [*(["--lines {}-{}".format(*lines)] if lines else []), *options.for_pictures()]
    command = " ".join([f"explainer draft {video}", *typed])
    check_worker(options, "draft", command)
    watch, status = Stopwatch(), 1
    try:
        yield OnWorker("draft", options.here(command), watch)
        status = 0
    finally:
        watch.finish(config.WORK, video, status, "", "ssh", "draft")


def make_draft(video, lines, live, options):
    work, style = open_video(video)
    fmt = options.fmt
    remotion = style == "remotion"
    if style == "voiceover":
        message = f"{video} is a voice-over, so there is nothing to draft. To narrate it and get its files, use explainer finish {video}."
        raise Failed("nothing_to_draft", message, f"explainer finish {video}")
    if live and not remotion:
        raise Failed("no_live_preview", "Only Remotion videos have a live preview, and this is a Manim video.", f"explainer draft {video}")
    with on_worker(video, lines, options) if options.there and not live else nullcontext() as worker:
        if remotion:
            code, mp4, timeline, shape = draft_remotion(video, work, lines, fmt, live, worker)
        else:
            code, mp4, timeline, shape = draft_manim(video, work, lines, fmt, worker)
        if code or (mp4 and not mp4.is_file()):
            tool = "Remotion" if remotion else "Manim"
            fix = "correct what the error above names, then run the command again"
            raise Failed("draft_failed", f"{tool} couldn't {'open' if live else 'draft'} {video}. Its error is above.", fix)
    if live:
        return Result(True, "draft", video, message=f"Closed the live preview of {video}.", next=f"explainer draft {video}")
    said, names = notes(timeline)
    if lines and not remotion and any(line["file"] for line in timeline):
        said.insert(0, "A Manim draft of only some lines has no sound, even for lines that have audio.")
    own = saved_format(work)
    if shape != own:
        said.insert(0, f"The video itself is {own}. For a {shape} result, also add --{shape} to explainer render or explainer finish.")
    what = "the whole video" if not lines else f"line {lines[0]}" if lines[0] == lines[1] else "lines {}-{}".format(*lines)
    message = "\n".join([f"Drafted {what}, {shape}.", *said])
    return Result(True, "draft", video, message=message, problems=names, files=[str(mp4)], next=f"explainer sheet {video}")


def draft(video, lines=None, fmt=None, live=False, remote=False, setting=False):
    try:
        return make_draft(video, lines, live, Options(fmt, remote=remote, setting=setting))
    except Failed as error:
        return stopped("draft", video, error)
