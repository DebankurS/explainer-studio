import os
import re
import shutil
import subprocess
import tempfile
from contextlib import nullcontext, suppress
from dataclasses import dataclass
from pathlib import Path

from explainer import config
from explainer.checks import FINAL_RENDER, is_checked
from explainer.formats import FPS, format_args, other_outputs, probe, saved_format, size_problem
from explainer.publish import publish_video, publish_voiceover
from explainer.ranges import DRAFT_LINES
from explainer.result import TRY_AGAIN, Failed, Result, counted, stopped
from explainer.results import is_link, place_for
from explainer.script import build_track, script_lines
from explainer.setup import find, how_to_install
from explainer.timings import Stopwatch
from explainer.video import OnWorker, open_video, remotion_project, remotion_tool, run_scene, run_tool, saved_lines
from explainer.voice import VOICE_MINE, line_paths, saved_voice
from explainer.worker import KIT, compute, worker_kind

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
    setting: bool = False

    @property
    def there(self):
        return self.remote or self.setting

    @property
    def asked(self):
        return "--remote" if self.remote else f"{config.REMOTE}=yes"

    def here(self, *commands):
        if self.setting and os.name == "nt":
            return f"{', then '.join(commands)}, with {config.REMOTE}=no in config.env"
        return ", then ".join(f"{config.REMOTE}=no {command}" if self.setting else command for command in commands)

    def for_pictures(self):
        return [f"--{self.fmt}"] * bool(self.fmt) + ["--4k"] * (self.quality == "4k")

    def place(self):
        return ["--remote"] * self.remote

    def typed(self):
        return self.for_pictures() + self.place()


def no_pictures(voiceovers, refused, alone):
    one = len(voiceovers) == 1
    message = (
        f"{' and '.join(voiceovers)} {'is a voice-over' if one else 'are voice-overs'}, without pictures,"
        f" so {' and '.join(refused)} can't be used. Nothing was done."
    )
    fix = "leave that out, then run the command again" if alone else "finish voice-overs in a command of their own, without those options"
    return Failed("no_pictures", message, fix)


def check_worker(options, doing, *commands):
    here = f"{doing} on this computer once: {options.here(*commands)}" if options.setting else f"{doing} on this computer, without --remote"
    try:
        why = NO_WORKER.get(worker_kind())
    except Failed as error:
        if options.setting:
            error.next_step += f". Or {here}"
        raise
    if why:
        fix = f"set GPU_HOST in config.env, or {here}"
        raise Failed("no_remote_worker", f"{options.asked} can't be used, because {why}. Nothing was done.", fix)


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
    def __init__(self, video, options, keep=False):
        self.video, self.options, self.keep = video, options, keep
        self.work, self.style = open_video(video)
        if self.style == "voiceover" and options.typed():
            raise no_pictures([video], options.typed(), alone=True)
        self.place()
        self.there = options.there and self.style != "voiceover"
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
        if self.there:
            check_worker(self.options, "render", self.plain_command())
        elif self.style == "remotion":
            remotion_tool()

    def plain_command(self):
        return " ".join([f"explainer render {self.video}", *self.options.for_pictures(), *["--keep"] * self.keep])

    def here(self):
        return self.options.here(self.plain_command()) if self.options.setting else "the same command without --remote"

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

    def refuse_unspoken(self):
        lines = saved_lines(self.video, self.work)
        self.refuse_missing([line for line in lines if not is_checked(line_paths([line["text"]], line["voice"], self.work / "voice")[0])])

    def on_worker(self, watch):
        env = {**watch.for_compute_sh(""), "RENDER_OUT": str(self.folder)}
        code, _, last = compute("render", self.video, self.fmt, self.options.quality, env=env)
        if code:
            message = f"The GPU worker couldn't render {self.video}. The reason is above. Nothing was deleted."
            fix = f"{TRY_AGAIN}, or do it on this computer: {self.here()}"
            raise Failed("render_failed", message, fix, [{"problem": last}])

    def check_code(self, code, tool):
        if code:
            message = f"{tool} couldn't render {self.video}. Its error is above. Nothing was deleted."
            raise Failed("render_failed", message, TRY_AGAIN)

    def run_manim(self, worker):
        size = ["-r", self.sizes["size"], "--frame_rate", str(self.sizes["fps"])]
        code, scene, lines = run_scene(self.video, self.work, size, {FINAL_RENDER: "1", DRAFT_LINES: ""}, worker)
        self.refuse_missing([line for line in lines or [] if not line["file"]])
        self.check_code(code, "Manim")
        return scene

    def render_manim(self, watch):
        worker = OnWorker("render", self.here(), watch) if self.there else None
        if worker:
            self.refuse_unspoken()
        media = self.work / "media/videos" / self.video / self.sizes["media"]
        for earlier in media.glob("*.mp4"):
            earlier.unlink()
        with nullcontext() if worker else watch.stage("render"):
            made = media / f"{self.run_manim(worker)}.mp4"
        if made.is_file():
            made.rename(self.mp4)

    def render_remotion(self, watch):
        self.track(self.work / "public", fonts=True)
        if self.there:
            return self.on_worker(watch)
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
            return self.save(self.place() / self.video, "voiceover.wav", "chapters.txt")
        self.render_manim(watch) if self.style == "manim" else self.render_remotion(watch)
        self.check_mp4()
        publish_video(self.work, self.mp4, self.seconds)
        return self.save(self.place(), self.mp4.name, f"{self.mp4.stem}.chapters.txt")

    def place(self):
        return place_for(self.video, self.style, config.OUTPUT)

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
            watch.finish(config.WORK, self.video, status, "", "ssh" if self.there else "", "render")

    def others(self):
        found = other_outputs(self.video, self.fmt, self.options.quality, self.own_format)
        return [f"  {name}: {command} --keep" for name, command in found if not (self.files[0].parent / name).exists()]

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


def render(video, fmt=None, quality="1080", remote=False, keep=False, setting=False):
    try:
        job = Rendering(video, Options(fmt, quality, remote, setting), keep)
        job.run()
    except Failed as error:
        return stopped("render", video, error)
    return job.result("render", keep)
