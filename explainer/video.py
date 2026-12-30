import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from explainer import config
from explainer.formats import saved_format
from explainer.ranges import LINES_REPORT
from explainer.result import Failed
from explainer.results import is_video_name
from explainer.timings import Stopwatch
from explainer.voice import VOICE_MINE, VOICE_PUBLISH, saved_voice, unlisted_terms
from explainer.worker import compute

MACTEX = Path("/Library/TeX/texbin")
NARRATED_LINES = "lines.json"
UNREACHABLE = 255
REMOTION_CLI = "node_modules/@remotion/cli/remotion-cli.js"
SCENE = re.compile(r"^class (\w+)\([^)]*\bNarratedScene\b[^)]*\)", re.MULTILINE)


def open_video(video):
    work = config.WORK / video
    if is_video_name(video) and not work.is_dir() and (config.ROOT / "videos" / video).is_dir():
        raise Failed(
            "old_layout", f"videos/{video} is in the old layout.", f"run: bash scripts/migrate.sh {video}, then run the command again"
        )
    if not is_video_name(video) or not work.is_dir():
        raise Failed(
            "no_such_video",
            f"There are no working files for a video called {video!r}. A finished video keeps only its output.",
            f"check the spelling, or start it: explainer new {video or '<name>'}",
        )
    if (work / "package.json").is_file():
        style = "remotion"
    elif (work / "script.md").is_file():
        style = "voiceover"
    elif (work / f"{video}.py").is_file():
        style = "manim"
    else:
        raise Failed("not_started", f"{video} has no script or scene yet, only its plan.", f"explainer new {video}")
    try:
        saved_format(work)
        saved_voice(work)
    except ValueError as error:
        raise Failed(
            "bad_settings", f".work/{video}/video.json can't be used: {error}.", "correct that file, then run the command again"
        ) from None
    return work, style


def unlisted_names(lines):
    found = {}
    for line in lines:
        for name in unlisted_terms([line["text"]]):
            found.setdefault(name, line["index"])
    return [{"name": name, "line": number} for name, number in found.items()]


def run_tool(command, cwd, settings=None, keyboard=False):
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **(settings or {})}
    return subprocess.run(command, cwd=cwd, env=env, stdin=None if keyboard else subprocess.DEVNULL, stdout=2).returncode


def remotion_tool():
    node, cli = shutil.which("node"), config.ROOT / REMOTION_CLI
    if not node:
        raise Failed(
            "node_missing", "Node.js isn't installed, and Remotion needs it.", "install Node.js 20.19 or newer, then run the command again"
        )
    if not cli.is_file():
        raise Failed("packages_missing", "Remotion's packages aren't installed.", "run npm install in the folder of this project")
    return [node, str(cli)]


def remotion_project(work):
    return [str(work / "src/index.ts"), f"--config={work / 'remotion.config.ts'}", f"--public-dir={work / 'public'}"]


def chosen_voices(work):
    return {"video": saved_voice(work), "default": VOICE_MINE, "publish": VOICE_PUBLISH}


def save_lines(work, lines, read_at):
    path = work / NARRATED_LINES
    partial = path.with_name(f".{path.name}.partial")
    kept = [{key: line[key] for key in ("index", "text", "voice")} for line in lines]
    partial.write_text(json.dumps({"voices": chosen_voices(work), "lines": kept}, indent=1), encoding="utf-8")
    os.utime(partial, (read_at, read_at))
    os.replace(partial, path)


def saved_lines(video, work):
    path = work / NARRATED_LINES
    if not path.is_file() or path.stat().st_mtime <= (work / f"{video}.py").stat().st_mtime:
        return []
    saved = json.loads(path.read_text(encoding="utf-8"))
    return saved["lines"] if saved["voices"] == chosen_voices(work) else []


@dataclass(frozen=True)
class OnWorker:
    what: str
    here: str
    watch: Stopwatch


def run_on_worker(video, work, worker, step, *words, settings=None):
    with tempfile.TemporaryDirectory(prefix="rendered-", dir=work, ignore_cleanup_errors=True) as name:
        folder = Path(name)
        env = {**(settings or {}), **worker.watch.for_compute_sh("")}
        code, _, last = compute(step, worker.what, video, name, *words, env=env)
        ended, report, made = folder / "exit_code", folder / "lines.json", folder / "made"
        if not ended.is_file() or ended.read_text().strip() != str(code):
            off = "is off or can't be reached, so it " if code == UNREACHABLE else ""
            message = f"The GPU worker {off}couldn't finish the {worker.what} of {video}. The reason is above. Nothing was deleted."
            fix = f"correct what the reason names, then run the command again, or do it on this computer: {worker.here}"
            raise Failed("worker_failed", message, fix, [{"problem": last}])
        lines = json.loads(report.read_text(encoding="utf-8")) if report.is_file() else None
        for path in [path for path in made.rglob("*") if path.is_file()]:
            target = work / path.relative_to(made)
            target.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
            path.replace(target)
    return code, lines


def run_scene(video, work, options, settings=None, worker=None):
    scene = SCENE.search((work / f"{video}.py").read_text(encoding="utf-8"))
    if not scene:
        raise Failed(
            "no_scene", f".work/{video}/{video}.py has no NarratedScene.", "add a class that starts with: class MyVideo(NarratedScene):"
        )
    if worker:
        code, lines = run_on_worker(video, work, worker, "scene", scene[1], *options, settings=settings)
        return code, scene[1], lines
    command = [sys.executable, "-P", "-m", "manim", *options, "--media_dir", "media", f"{video}.py", scene[1]]
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / "lines.json"
        env = {**(settings or {}), LINES_REPORT: str(report)}
        if MACTEX.is_dir():
            env["PATH"] = os.pathsep.join([str(MACTEX), os.environ.get("PATH", "")])
        code = run_tool(command, cwd=work, settings=env)
        lines = json.loads(report.read_text(encoding="utf-8")) if report.is_file() else None
    return code, scene[1], lines
