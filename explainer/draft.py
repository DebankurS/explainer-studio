import shutil

from explainer.config import ROOT
from explainer.formats import format_args, saved_format
from explainer.ranges import DRAFT_LINES, frame_range, past_the_end
from explainer.result import Result
from explainer.video import open_video, run_scene, run_tool, unlisted_names
from explainer.voice import PRONUNCIATIONS_FILE, VOICE_MINE, VOICE_PUBLISH, draft_track, saved_voice
from explainer.worker import Failed

VOICES = (VOICE_MINE, VOICE_PUBLISH)
REMOTION_CLI = "node_modules/@remotion/cli/remotion-cli.js"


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


def draft_remotion(video, work, lines, fmt, live):
    node, cli = shutil.which("node"), ROOT / REMOTION_CLI
    if not node:
        raise Failed(
            "node_missing", "Node.js isn't installed, and Remotion needs it.", "install Node.js 20.19 or newer, then run the command again"
        )
    if not cli.is_file():
        raise Failed("packages_missing", "Remotion's packages aren't installed.", "run npm install in the folder of this project")
    script, public = work / "script.md", work / "public"
    timeline = draft_track(script, VOICES, work / "voice", public, saved_voice(work)) if script.is_file() else []
    if not timeline:
        raise Failed(
            "no_lines",
            f"{video} has no narration to draft yet.",
            f"write .work/{video}/script.md, one paragraph for each line, then draft again",
        )
    drafted = chosen(timeline, lines)
    entry, project = str(work / "src/index.ts"), [f"--config={work / 'remotion.config.ts'}", f"--public-dir={public}"]
    shape = fmt or saved_format(work)
    props = f"--props={format_args(video, shape)['props']}"
    if live:
        said, names = notes(timeline)
        print("\n".join([*said, *(f"  {name['name']} (line {name['line']})" for name in names)]))
        print("Opening the live preview. Press Ctrl+C to close it.", flush=True)
        given = [props] if fmt or shape != "landscape" else []
        try:
            code = run_tool([node, str(cli), "studio", entry, *project, *given], cwd=ROOT, keyboard=True)
        except KeyboardInterrupt:
            code = 0
        return code, None, timeline, shape
    mp4 = work / "draft.mp4"
    frames = ["--frames={}-{}".format(*frame_range(timeline, *lines))] if lines else []
    small = ["--scale=0.25", "--jpeg-quality=60", "--log=error"]
    code = run_tool([node, str(cli), "render", entry, "Video", str(mp4), *project, props, *frames, *small], cwd=ROOT)
    return code, mp4, drafted, shape


def draft_manim(video, work, lines, fmt):
    shape = fmt or saved_format(work)
    sizes = format_args(video, shape)
    drafted_lines = "{}-{}".format(*lines) if lines else ""
    options = ["-ql", "-r", sizes["draft_size"], "--disable_caching"]
    code, scene, timeline = run_scene(video, work, options, {DRAFT_LINES: drafted_lines})
    if timeline is None:
        return code or 1, None, [], shape
    drafted = chosen(timeline, lines)
    return code, work / "media/videos" / video / sizes["draft_media"] / f"{scene}.mp4", drafted, shape


def make_draft(video, lines, fmt, live):
    work, style = open_video(video)
    remotion = style == "remotion"
    if style == "voiceover":
        message = f"{video} is a voice-over, so there is nothing to draft. To narrate it and get its files, use explainer finish {video}."
        raise Failed("nothing_to_draft", message, f"make finish video={video}")
    if live and not remotion:
        raise Failed("no_live_preview", "Only Remotion videos have a live preview, and this is a Manim video.", f"make draft video={video}")
    code, mp4, timeline, shape = draft_remotion(video, work, lines, fmt, live) if remotion else draft_manim(video, work, lines, fmt)
    if code or (mp4 and not mp4.is_file()):
        tool = "Remotion" if remotion else "Manim"
        fix = "correct what the error above names, then run the command again"
        raise Failed("draft_failed", f"{tool} couldn't {'open' if live else 'draft'} {video}. Its error is above.", fix)
    if live:
        return Result(True, "draft", video, message=f"Closed the live preview of {video}.", next=f"make draft video={video}")
    said, names = notes(timeline)
    if lines and not remotion and any(line["file"] for line in timeline):
        said.insert(0, "A Manim draft of only some lines has no sound, even for lines that have audio.")
    if shape == "vertical":
        said.insert(0, "For a vertical result, also add format=vertical to make render or make finish.")
    what = "the whole video" if not lines else f"line {lines[0]}" if lines[0] == lines[1] else "lines {}-{}".format(*lines)
    message = "\n".join([f"Drafted {what}, {shape}.", *said])
    return Result(True, "draft", video, message=message, problems=names, files=[str(mp4)], next=f"make sheet video={video}")


def draft(video, lines=None, fmt=None, live=False):
    try:
        return make_draft(video, lines, fmt, live)
    except Failed as stop:
        return Result(False, "draft", video, reason=stop.reason, message=str(stop), next=stop.next_step)
