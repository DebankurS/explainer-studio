import json
import re
import shutil
import subprocess
import sys

from explainer.config import ROOT, WORK
from explainer.result import Result

STYLES = {
    "manim": "animations timed to narration (math, ML, algorithms, anything you can draw)",
    "remotion": "React scenes timed to narration (kinetic text, UI and product demos, charts)",
    "voiceover": "narration track, timeline and subtitles for visuals made elsewhere",
}
PLAN = {"baseline.md", "narration.md", ".DS_Store"}
STARTING = "-starting"


class InstallFailed(Exception):
    pass


def failed(video, reason, message, next_step, problems=()):
    return Result(False, "new", video, reason=reason, message=message, problems=list(problems), next=next_step)


def name_problem(video):
    if not re.fullmatch(r"[a-z][a-z0-9_]*", video):
        message = f"{video!r} can't be a video's name: use lowercase letters, digits and underscores, starting with a letter."
        return failed(video, "bad_name", message, "choose another name, such as gradient_descent")
    work = WORK / video
    if work.exists() and not (work.is_dir() and {path.name for path in work.iterdir()} <= PLAN):
        return failed(video, "already_exists", f".work/{video} already exists, and nothing in it was changed.", "choose another name")
    if (ROOT / "videos" / video).exists():
        return failed(video, "old_layout", f"videos/{video} already exists, in the old layout.", "make migrate")
    return None


def fill(template, target, placeholder, value):
    text = template.read_text(encoding="utf-8").replace(placeholder, value)
    target.write_text(text, encoding="utf-8", newline="\n")


def write_files(folder, video, style, vertical):
    if style == "manim":
        scene = "".join(word.capitalize() for word in video.split("_")) + "Explained"
        source = folder / f"{video}.py"
        fill(ROOT / "templates/manim/scene.py", source, "SceneName", scene)
        fill(source, source, "TITLE", video)
    else:
        fill(ROOT / "templates/voiceover/script.md", folder / "script.md", "TITLE", video)
    if style == "remotion":
        skip = shutil.ignore_patterns("node_modules", ".DS_Store")
        shutil.copytree(ROOT / "templates/remotion", folder, ignore=skip, dirs_exist_ok=True)
        fill(folder / "package.json", folder / "package.json", "NAME", video)
        fonts = folder / "public/fonts"
        fonts.mkdir(parents=True)
        for font in (ROOT / "explainer/fonts").iterdir():
            if font.suffix in (".otf", ".ttf"):
                shutil.copy(font, fonts)
    if vertical:
        (folder / "video.json").write_text(json.dumps({"format": "vertical"}) + "\n", encoding="utf-8", newline="\n")


def install_packages(folder):
    print("installing the Remotion packages (the first time takes a few minutes)", file=sys.stderr, flush=True)
    done = subprocess.run(
        [shutil.which("npm"), "install", "--no-fund", "--no-audit", "--loglevel=error"],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
    )
    if done.returncode:
        raise InstallFailed(done.stdout)


def put_in_place(folder, work, style):
    created = not work.exists()
    work.mkdir(exist_ok=True)
    narration = work / "narration.md"
    planned = style != "manim" and narration.exists()
    moves = [(path, work / path.name) for path in folder.iterdir() if not (planned and path.name == "script.md")]
    if planned:
        moves.append((narration, work / "script.md"))
    done = []
    try:
        for source, target in moves:
            source.rename(target)
            done.append((source, target))
    except BaseException:
        for source, target in reversed(done):
            target.rename(source)
        if created:
            work.rmdir()
        raise
    return planned


def new(video, style, vertical=False):
    if style not in STYLES:
        return failed(video, "bad_style", f"The style must be one of {', '.join(STYLES)}, not {style!r}.", "choose one of the styles")
    problem = name_problem(video)
    if problem:
        return problem
    if vertical and style == "voiceover":
        message = "A voice-over has no pictures, so it can't be vertical."
        return failed(video, "no_pictures", message, f"explainer new {video} --style voiceover")
    if style == "remotion" and not (shutil.which("node") and shutil.which("npm")):
        message = "The remotion style needs Node.js 20.19 or newer, with npm, and it isn't installed. Nothing was created."
        return failed(video, "nodejs_missing", message, "install Node.js from https://nodejs.org, then run the command again")

    work = WORK / video
    folder = WORK / f"{video}{STARTING}"
    if folder.exists():
        shutil.rmtree(folder)
    try:
        folder.mkdir(parents=True)
        write_files(folder, video, style, vertical)
        if style == "remotion":
            install_packages(folder)
        problem = name_problem(video)
        if problem:
            return problem
        planned = put_in_place(folder, work, style)
    except InstallFailed as error:
        again = f"explainer new {video} --style {style}{' --vertical' if vertical else ''}"
        lines = [line.removeprefix("npm error").strip() for line in str(error).splitlines()]
        message = "npm couldn't install the Remotion packages, so the video wasn't created."
        next_step = f"fix what npm reports, then run: {again}"
        return failed(video, "install_failed", message, next_step, [{"npm": line} for line in lines if line][:10])
    finally:
        shutil.rmtree(folder, ignore_errors=True)

    source = work / (f"{video}.py" if style == "manim" else "script.md")
    kind = f"{'vertical ' if vertical else ''}{style} video" if style != "voiceover" else "voice-over"
    command = f"make draft video={video}{' format=vertical' if vertical else ''}" if style == "manim" else f"make voiceover video={video}"
    todo = "" if planned else f"write {'the scene' if style == 'manim' else 'your lines'} in .work/{video}/{source.name}, then run: "
    message = f"Started {video}, a {kind}."
    if vertical:
        message += "\nFor now, add format=vertical to every make draft, make render and make finish: without it, the result is widescreen."
    return Result(True, "new", video, message=message, files=[str(source)], next=todo + command)
