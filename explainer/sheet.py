import glob
import json
import math
import subprocess
import tempfile
from pathlib import Path

from explainer.config import OUTPUT, ROOT, WORK
from explainer.result import Result
from explainer.results import folders_in, is_video_name

PER_SHEET = 9
MAX_PICTURES = 54
STEPS = (1, 2, 5, 10, 15, 20, 30, 60)


def seconds_between(duration):
    return next((step for step in STEPS if duration / step <= MAX_PICTURES), math.ceil(duration / MAX_PICTURES))


def newest_video(video):
    folders = [OUTPUT, *folders_in(OUTPUT)]
    renders = [path for folder in folders for path in (folder / f"{video}.mp4", *folder.glob(f"{glob.escape(video)}.*.mp4"))]
    drafts = [path for path in (WORK / video).rglob("*.mp4") if "partial_movie_files" not in path.parts]
    return max((path for path in [*renders, *drafts] if path.is_file()), key=lambda path: path.stat().st_mtime, default=None)


def run_tool(*command):
    return subprocess.run(command, check=True, capture_output=True, encoding="utf-8", errors="replace").stdout


def describe(mp4):
    found = json.loads(
        run_tool(
            "ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height:format=duration", "-of", "json", str(mp4)
        )
    )
    picture = next((s for s in found["streams"] if s["codec_type"] == "video"), None)
    if picture is None or "duration" not in found["format"]:
        raise ValueError("it has no pictures")
    audio = next((s["codec_name"] for s in found["streams"] if s["codec_type"] == "audio"), "none")
    return float(found["format"]["duration"]), f"{picture['width']}x{picture['height']}", audio


def shown(path):
    path = Path(path)
    return path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else str(path)


def ranges(sheets, every, duration):
    span = PER_SHEET * every
    return "; ".join(
        f"{path.name} shows {i * span:g}s to {round(min((i + 1) * span, max(duration, i * span)), 1):g}s" for i, path in enumerate(sheets)
    )


def sheet(video, every=None, file=None):
    def failed(reason, message, next_step):
        return Result(False, "sheet", video, reason=reason, message=message, next=next_step)

    work = WORK / video
    plain = is_video_name(video)
    mp4 = newest_video(video) if plain else None
    if not plain or not (work.is_dir() or mp4):
        fix = (
            f"check the spelling, or start it: explainer new {video}"
            if plain
            else "use the video's name, not a path: explainer sheet <name>"
        )
        return failed("no_such_video", f"There is no video called {video!r}: neither .work/ nor output/ has it.", fix)
    if file:
        mp4 = Path(file).absolute()
        if not mp4.is_file():
            return failed("no_video_file", f"There is no file {file}.", "check the path of the mp4")
    if mp4 is None and (work / "script.md").exists() and not (work / "package.json").exists():
        return failed("no_pictures", f"{video} is a voice-over, so it has no pictures to show.", f"explainer finish {video}")
    if mp4 is None:
        return failed("no_video_file", f"{video} hasn't been drafted or rendered yet.", f"explainer draft {video}")

    folder = work / "sheets" if work.is_dir() else Path(tempfile.gettempdir()) / "explainer-sheets" / video
    try:
        duration, size, audio = describe(mp4)
        every = every or seconds_between(duration)
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob("sheet_*.png"):
            old.unlink()
        run_tool(
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-i",
            str(mp4),
            "-vf",
            f"fps=1/{every:g},scale=640:-1,tile=3x3",
            str(folder).replace("%", "%%") + "/sheet_%02d.png",
        )
    except FileNotFoundError as error:
        return failed(
            "ffmpeg_missing", f"{error.filename} isn't installed, and it makes the pictures.", "install ffmpeg, then run the command again"
        )
    except (subprocess.CalledProcessError, ValueError) as error:
        detail = (getattr(error, "stderr", None) or str(error)).strip().splitlines()[-1]
        return failed("unreadable_video", f"{shown(mp4)} can't be read as a video: {detail}", f"explainer draft {video}")
    sheets = sorted(folder.glob("sheet_*.png"), key=lambda path: int(path.stem.removeprefix("sheet_")))
    if not sheets:
        return failed("unreadable_video", f"{shown(mp4)} gave no pictures.", f"explainer draft {video}")
    count = f"{len(sheets)} sheet{'s' * (len(sheets) != 1)}"
    message = (
        f"Made {count} of {shown(mp4)} ({duration:.1f}s, {size}, audio: {audio}).\n"
        f"One picture every {every:g}s, {PER_SHEET} to a sheet, left to right, then top to bottom: {ranges(sheets, every, duration)}."
    )
    return Result(
        True, "sheet", video, message=message, files=[str(path) for path in sheets], next="look at the sheets and check the layout"
    )
