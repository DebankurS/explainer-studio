import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from explainer.config import ROOT, WORK
from explainer.formats import format_args, saved_format
from explainer.ranges import DRAFT_LINES, DRAFT_REPORT, frame_range, past_the_end
from explainer.result import Result
from explainer.sheet import is_video_name
from explainer.voice import PRONUNCIATIONS_FILE, VOICE_MINE, VOICE_PUBLISH, draft_track, unlisted_terms

VOICES = (VOICE_MINE, VOICE_PUBLISH)
REMOTION_CLI = "node_modules/@remotion/cli/remotion-cli.js"
MACTEX = Path("/Library/TeX/texbin")
SCENE = re.compile(r"^class (\w+)\([^)]*\bNarratedScene\b[^)]*\)", re.MULTILINE)


class Stopped(Exception):
    def __init__(self, reason, message, next_step):
        super().__init__(message)
        self.reason, self.next_step = reason, next_step


def run_tool(command, cwd, settings=None, keyboard=False):
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **(settings or {})}
    return subprocess.run(command, cwd=cwd, env=env, stdin=None if keyboard else subprocess.DEVNULL, stdout=2).returncode


def chosen(timeline, lines):
    if lines and lines[1] > len(timeline):
        raise Stopped("no_such_line", f"{past_the_end(*lines, len(timeline))}.".capitalize(), "choose lines that the video has")
    return timeline[lines[0] - 1 : lines[1]] if lines else timeline


def unlisted_names(timeline):
    found = {}
    for line in timeline:
        for name in unlisted_terms([line["text"]]):
            found.setdefault(name, line["index"])
    return [{"name": name, "line": number} for name, number in found.items()]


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
        raise Stopped(
            "node_missing", "Node.js isn't installed, and Remotion needs it.", "install Node.js 20.19 or newer, then run the command again"
        )
    if not cli.is_file():
        raise Stopped("packages_missing", "Remotion's packages aren't installed.", "run npm install in the folder of this project")
    script, public = work / "script.md", work / "public"
    timeline = draft_track(script, VOICES, work / "voice", public) if script.is_file() else []
    if not timeline:
        raise Stopped(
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
    scene = SCENE.search((work / f"{video}.py").read_text(encoding="utf-8"))
    if not scene:
        raise Stopped(
            "no_scene", f".work/{video}/{video}.py has no NarratedScene.", "add a class that starts with: class MyVideo(NarratedScene):"
        )
    shape = fmt or saved_format(work)
    sizes = format_args(video, shape)
    command = [sys.executable, "-P", "-m", "manim", "-ql", "-r", sizes["draft_size"], "--disable_caching", "--media_dir", "media"]
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "lines.json"
        settings = {DRAFT_LINES: "{}-{}".format(*lines) if lines else "", DRAFT_REPORT: str(report)}
        if MACTEX.is_dir():
            settings["PATH"] = os.pathsep.join([str(MACTEX), os.environ.get("PATH", "")])
        code = run_tool([*command, f"{video}.py", scene[1]], cwd=work, settings=settings)
        timeline = json.loads(report.read_text(encoding="utf-8")) if report.is_file() else None
    if timeline is None:
        return code or 1, None, [], shape
    drafted = chosen(timeline, lines)
    return code, work / "media/videos" / video / sizes["draft_media"] / f"{scene[1]}.mp4", drafted, shape


def make_draft(video, lines, fmt, live):
    work = WORK / video
    if not is_video_name(video) or not work.is_dir():
        raise Stopped(
            "no_such_video",
            f"There are no working files for a video called {video!r}. A finished video keeps only its output.",
            f"check the spelling, or start it: make new name={video or '<name>'}",
        )
    remotion = (work / "package.json").is_file()
    if not remotion and (work / "script.md").is_file():
        message = f"{video} is a voice-over, so there is nothing to draft. To narrate it and get its files, use explainer finish {video}."
        raise Stopped("nothing_to_draft", message, f"make finish video={video}")
    if not remotion and not (work / f"{video}.py").is_file():
        raise Stopped("not_started", f"{video} has no script or scene yet, only its plan.", f"make new name={video}")
    if live and not remotion:
        raise Stopped(
            "no_live_preview", "Only Remotion videos have a live preview, and this is a Manim video.", f"make draft video={video}"
        )
    try:
        saved_format(work)
    except ValueError as error:
        raise Stopped(
            "bad_settings", f".work/{video}/video.json can't be used: {error}.", "correct that file, then run the command again"
        ) from None
    code, mp4, timeline, shape = draft_remotion(video, work, lines, fmt, live) if remotion else draft_manim(video, work, lines, fmt)
    if code or (mp4 and not mp4.is_file()):
        tool = "Remotion" if remotion else "Manim"
        fix = "correct what the error above names, then run the command again"
        raise Stopped("draft_failed", f"{tool} couldn't {'open' if live else 'draft'} {video}. Its error is above.", fix)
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
    except Stopped as stop:
        return Result(False, "draft", video, reason=stop.reason, message=str(stop), next=stop.next_step)
