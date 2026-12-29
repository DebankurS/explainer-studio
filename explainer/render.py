import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from contextlib import contextmanager, redirect_stderr, redirect_stdout, suppress
from dataclasses import dataclass
from pathlib import Path

from explainer import config
from explainer.checks import FINAL_RENDER, is_checked
from explainer.formats import FPS, format_args, other_outputs, probe, saved_format, size_problem
from explainer.narrate import KIT, build_track, counted, narrate, script_lines, stopped
from explainer.publish import publish_video, publish_voiceover
from explainer.ranges import DRAFT_LINES
from explainer.result import Result
from explainer.setup import find, how_to_install
from explainer.timings import Stopwatch
from explainer.video import open_video, remotion_project, remotion_tool, run_scene, run_tool
from explainer.voice import VOICE_MINE, line_paths, saved_voice
from explainer.worker import TRY_AGAIN, Failed, compute, worker_kind

PLAIN_NAME = re.compile(r"[A-Za-z0-9_-]+")
NO_WORKER = {
    "none": "no GPU worker is set up",
    "local": "with COMPUTE=local the GPU worker is this computer",
    "kaggle": "Kaggle is only for training voices",
}


@dataclass(frozen=True)
class Options:
    fmt: str | None = None
    quality: str = "1080"
    remote: bool = False

    def typed(self):
        return [f"--{self.fmt}"] * bool(self.fmt) + ["--4k"] * (self.quality == "4k") + ["--remote"] * self.remote


def no_pictures(voiceovers, options, alone):
    one = len(voiceovers) == 1
    message = (
        f"{' and '.join(voiceovers)} {'is a voice-over' if one else 'are voice-overs'}, without pictures,"
        f" so {' and '.join(options.typed())} can't be used. Nothing was done."
    )
    fix = "leave that out, then run the command again" if alone else "finish voice-overs in a command of their own, without those options"
    return Failed("no_pictures", message, fix)


def check_worker():
    why = NO_WORKER.get(worker_kind())
    if why:
        fix = "set GPU_HOST in config.env, or render on this computer, without --remote"
        raise Failed("no_remote_worker", f"--remote can't be used, because {why}. Nothing was done.", fix)


def is_link(path):
    return path.is_symlink() or path.is_junction()


def delete_working_files(video, result, size):
    work = config.WORK / video
    if not PLAIN_NAME.fullmatch(video):
        return "the video's name isn't a plain name"
    if is_link(config.WORK) or is_link(work) or not work.is_dir() or work.resolve().parent != config.WORK.resolve():
        return "that folder is a link to another place"
    if not size or not result.is_file() or result.stat().st_size != size:
        return f"{result.name} isn't complete"
    try:
        shutil.rmtree(work)
    except OSError as error:
        return f"not everything could be deleted: {error}"
    raw = KIT / "generated" / f"{video}_raw"
    if not is_link(raw):
        shutil.rmtree(raw, ignore_errors=True)
    with suppress(OSError):
        config.WORK.rmdir()
    return None


class Rendering:
    def __init__(self, video, options):
        self.video, self.options = video, options
        self.work, self.style = open_video(video)
        if self.style == "voiceover" and options.typed():
            raise no_pictures([video], options, alone=True)
        self.own_format = saved_format(self.work)
        self.fmt = options.fmt or self.own_format
        self.sizes = format_args(video, self.fmt, options.quality)
        self.files, self.size, self.seconds = [], 0, 0
        self.check_tools()

    def check_tools(self):
        if self.style == "voiceover":
            return
        if not find("ffprobe"):
            message = "ffprobe isn't installed, and it checks the finished video. Nothing was done."
            raise Failed("ffmpeg_missing", message, f"{how_to_install('ffmpeg')}, then run the command again")
        if self.options.remote:
            check_worker()
        elif self.style == "remotion":
            remotion_tool()

    def refuse_missing(self, missing):
        if missing:
            message = (
                f"{counted(len(missing), 'line')} of {self.video} {'has' if len(missing) == 1 else 'have'} no checked audio."
                " Nothing was rendered or deleted. Narrate first, then render again."
            )
            problems = [{"line": line["index"], "text": line["text"]} for line in missing]
            raise Failed("lines_missing", message, f"explainer narrate {self.video}", problems)

    def track(self, folder, fonts=False):
        voice = saved_voice(self.work) or VOICE_MINE
        lines = script_lines(self.video, self.work, voice)
        paths = line_paths([line["text"] for line in lines], voice, self.work / "voice")
        self.refuse_missing([line for line, path in zip(lines, paths) if not is_checked(path)])
        return build_track(self.work, folder, voice, fonts)

    def on_worker(self, scene, watch):
        env = {**watch.for_compute_sh(""), "RENDER_OUT": str(self.folder)}
        code, _, last = compute("render", self.video, scene, self.fmt, self.options.quality, env=env)
        if code:
            message = f"The GPU worker couldn't render {self.video}. The reason is above. Nothing was deleted."
            raise Failed("render_failed", message, TRY_AGAIN, [{"problem": last}])

    def check_code(self, code, tool):
        if code:
            message = f"{tool} couldn't render {self.video}. Its error is above. Nothing was deleted."
            raise Failed("render_failed", message, TRY_AGAIN)

    def run_manim(self, *options):
        size = ["-r", self.sizes["size"], "--frame_rate", str(self.sizes["fps"])]
        code, scene, lines = run_scene(self.video, self.work, [*options, *size], {FINAL_RENDER: "1", DRAFT_LINES: ""})
        self.refuse_missing([line for line in lines or [] if not line["file"]])
        self.check_code(code, "Manim")
        return scene

    def render_manim(self, watch):
        if self.options.remote:
            return self.on_worker(self.run_manim("--dry_run", "--progress_bar", "none"), watch)
        media = self.work / "media/videos" / self.video / self.sizes["media"]
        for earlier in media.glob("*.mp4"):
            earlier.unlink()
        with watch.stage("render"):
            made = media / f"{self.run_manim()}.mp4"
        if made.is_file():
            made.rename(self.mp4)

    def render_remotion(self, watch):
        self.track(self.work / "public", fonts=True)
        if self.options.remote:
            return self.on_worker("", watch)
        entry, *project = remotion_project(self.work)
        looks = [f"--props={self.sizes['props']}", f"--scale={self.sizes['scale']}", "--log=error"]
        with watch.stage("render"):
            command = [*remotion_tool(), "render", entry, "Video", str(self.mp4), *project, *looks]
            self.check_code(run_tool(command, cwd=config.ROOT), "Remotion")

    def check_mp4(self):
        if not self.mp4.is_file() or not self.mp4.stat().st_size:
            raise Failed("no_result", f"The render of {self.video} gave no video. Nothing was deleted.", TRY_AGAIN)
        *size, self.seconds = probe(self.mp4)
        problem = size_problem(size, self.fmt, self.options.quality, remotion=self.style == "remotion")
        if problem:
            self.mp4.replace(self.work / "wrong-size.mp4")
            message = f"The video has the wrong size: {problem}. It is now .work/{self.video}/wrong-size.mp4."
            raise Failed("wrong_size", message, "correct what that names, then run the command again")

    def make(self, watch):
        if self.style == "voiceover":
            with watch.stage("render"):
                self.seconds = self.track(self.folder)
            publish_voiceover(self.work / "script.md", self.folder, self.seconds)
            return self.save(config.OUTPUT / self.video, "voiceover.wav", "chapters.txt")
        self.render_manim(watch) if self.style == "manim" else self.render_remotion(watch)
        self.check_mp4()
        publish_video(self.work, self.mp4, self.seconds)
        return self.save(config.OUTPUT, self.mp4.name, f"{self.mp4.stem}.chapters.txt")

    def save(self, target, result, chapters):
        self.size = (self.folder / result).stat().st_size
        others = sorted(path.name for path in self.folder.iterdir() if path.name != result)
        target.mkdir(parents=True, exist_ok=True)
        if chapters not in others:
            (target / chapters).unlink(missing_ok=True)
        for name in [*others, result]:
            shutil.move(self.folder / name, target / name)
        if (target / result).stat().st_size != self.size:
            raise OSError(f"{target / result} wasn't written completely")
        self.files = [target / name for name in [result, *others]]

    def run(self):
        watch, status = Stopwatch(), 1
        try:
            with tempfile.TemporaryDirectory(prefix="rendered-", dir=self.work, ignore_cleanup_errors=True) as folder:
                self.folder = Path(folder)
                self.mp4 = self.folder / f"{self.sizes['name']}.mp4"
                self.make(watch)
            status = 0
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            message = f"The result of {self.video} couldn't be finished: {error}. Nothing was deleted."
            raise Failed("not_finished", message, TRY_AGAIN) from error
        finally:
            watch.finish(config.WORK, self.video, status, "", "ssh" if self.options.remote else "", "render")

    def others(self):
        found = other_outputs(self.video, self.fmt, self.options.quality, self.own_format)
        return [f"  {name}: {command} --keep" for name, command in found if not (config.OUTPUT / name).exists()]

    def command(self):
        return " ".join([f"explainer render {self.video}", *self.options.typed()])

    def result(self, command, keep, doubtful=False):
        what = "voice-over" if self.style == "voiceover" else f"{self.fmt} video, {self.sizes['size'].replace(',', 'x')} at {FPS} fps"
        said, folder = [f"{self.video} is finished: {what}, {self.seconds:.1f}s."], f".work/{self.video}/"
        next_step = None if self.style == "voiceover" else f"explainer sheet {self.video}"
        problem = None if keep or doubtful else delete_working_files(self.video, self.files[0], self.size)
        kept = bool(keep or doubtful or problem)
        if problem:
            said.append(f"The working files in {folder} were kept, because {problem}.")
        elif doubtful:
            said.append(f"The working files in {folder} were kept, because some lines may not sound right.")
            next_step = f"listen to those lines. When you are happy with them, run: {self.command()} (it also deletes {folder})"
        elif keep:
            said.append(f"The working files in {folder} were kept.")
        else:
            said.append(f"The working files in {folder} were deleted. To keep them next time, add --keep.")
        others = self.others() if kept and self.style != "voiceover" else []
        if others:
            said += ["This video can also have:", *others]
        details = {"seconds": round(self.seconds, 2), "kept": kept}
        return Result(True, command, self.video, message="\n".join(said), files=list(map(str, self.files)), next=next_step, details=details)


def render(video, fmt=None, quality="1080", remote=False, keep=False):
    try:
        job = Rendering(video, Options(fmt, quality, remote))
        job.run()
    except Failed as error:
        return stopped("render", video, error)
    return job.result("render", keep)


@contextmanager
def logged(path):
    sys.stderr.flush()
    screen, log = os.dup(2), path.open("wb", buffering=0)
    source, target = os.pipe()

    def copy():
        while data := os.read(source, 65536):
            for write in (lambda data: os.write(screen, data), log.write):
                with suppress(OSError):
                    write(data)

    reader = threading.Thread(target=copy, daemon=True)
    reader.start()
    os.dup2(target, 2)
    os.close(target)
    try:
        with open(2, "w", buffering=1, encoding="utf-8", errors="replace", closefd=False) as text:
            with redirect_stderr(text), redirect_stdout(text):
                yield
    finally:
        os.dup2(screen, 2)
        reader.join(timeout=5)
        if not reader.is_alive():
            log.close()
            os.close(screen)
            os.close(source)


def announce(text):
    print(f"\n=== {text} ===", file=sys.stderr, flush=True)


def finish_one(video, options, tag, publish, fresh, keep):
    try:
        job = Rendering(video, options)
    except Failed as error:
        return stopped("finish", video, error)
    log, failure = job.work / "finish.log", None
    with logged(log):
        try:
            announce(f"{tag}: narration")
            narrated = narrate(video, publish, fresh, finishing=True, keep_warnings=True)
            if narrated.ok:
                announce(f"{tag}: rendering")
                job.run()
        except Failed as error:
            failure = error
        except Exception as error:
            return crashed(video, error)
    if not narrated.ok:
        result = narrated
        result.command = "finish"
    else:
        doubtful = bool(narrated.problems) and not keep
        result = stopped("finish", video, failure) if failure else job.result("finish", keep, doubtful)
        parts = [narrated.message, result.message]
        result.message = "\n".join(parts if result.ok else reversed(parts))
        result.problems = [*result.problems, *narrated.problems]
    if log.exists():
        with log.open("a", encoding="utf-8") as f:
            f.write(f"{result.as_text()}\n")
    return result


def crashed(video, error):
    traceback.print_exception(error)
    message = f"Something went wrong that this command didn't expect: {error}"
    return Result(False, "finish", video, reason="unexpected_error", message=message, next="read the error above, then try again")


def is_voiceover(video):
    try:
        return open_video(video)[1] == "voiceover"
    except Failed:
        return False


def finish_commands(videos, voiceovers, options, flags):
    spoken = [video for video in videos if video in voiceovers and options.typed()]
    pictures = [video for video in videos if video not in spoken]
    groups = [(pictures, options.typed()), (spoken, [])]
    return ", then ".join(" ".join(["explainer finish", *names, *typed, *flags]) for names, typed in groups if names)


def summary(results, voiceovers, options, flags):
    failed = [result for result in results if not result.ok]
    said = [f"{len(results) - len(failed)} of {len(results)} videos are finished."]
    if failed:
        said.append(f"Failed: {', '.join(result.video for result in failed)}. Each reason is above, and in the list below.")
    problems = []
    for result in results:
        if not result.ok:
            problems.append({"video": result.video, "failed": result.message.splitlines()[0], "next": result.next})
        problems += [{"video": result.video, **problem} for problem in result.problems]
    again = finish_commands([result.video for result in failed], voiceovers, options, flags)
    return Result(
        not failed,
        "finish",
        reason="some_failed" if failed else None,
        message="\n".join(said),
        problems=problems,
        files=[path for result in results for path in result.files],
        next=f"correct what is listed, then run: {again}" if failed else None,
        details={"videos": [result.as_dict() for result in results]},
    )


def finish(videos, publish=False, fmt=None, quality="1080", remote=False, keep=False, fresh=False, mixed=False):
    videos, options, start = list(dict.fromkeys(videos)), Options(fmt, quality, remote), time.monotonic()
    voiceovers = [video for video in videos if is_voiceover(video)]
    try:
        if voiceovers and options.typed() and not mixed:
            raise no_pictures(voiceovers, options, alone=len(videos) == 1)
        if remote and len(voiceovers) < len(videos):
            check_worker()
    except Failed as error:
        return stopped("finish", videos[0] if len(videos) == 1 else None, error)
    results = []
    for number, video in enumerate(videos, 1):
        tag = f"[{number}/{len(videos)}] {video}"
        try:
            result = finish_one(video, Options() if video in voiceovers else options, tag, publish, fresh, keep)
        except Exception as error:
            result = crashed(video, error)
        results.append(result)
        minutes, seconds = divmod(round(time.monotonic() - start), 60)
        announce(f"{tag}: {'done' if result.ok else 'FAILED'} ({minutes}m{seconds:02d}s so far)")
        if len(videos) > 1:
            print(result.as_text(), file=sys.stderr, flush=True)
    flags = [f"--{name}" for name, given in (("publish", publish), ("fresh", fresh), ("keep", keep)) if given]
    return results[0] if len(results) == 1 else summary(results, voiceovers, options, flags)
