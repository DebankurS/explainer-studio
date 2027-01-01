import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from contextlib import nullcontext

import soundfile as sf

from explainer import config
from explainer.checks import discard_record
from explainer.delivery import delivery_advice, delivery_path, delivery_warnings, forget_old_notes, keep_right_words, mark_as_shown, written
from explainer.formats import format_args, saved_format
from explainer.line_match import differences
from explainer.loudness import TARGET_LUFS, level_dir
from explainer.render import Options, check_worker
from explainer.result import TRY_AGAIN, Failed, Result, counted, stopped
from explainer.script import build_track, script_lines
from explainer.setup import find
from explainer.timings import Stopwatch
from explainer.video import OnWorker, open_video, run_scene, save_lines, unlisted_names
from explainer.voice import (
    LOCAL_ENGINES,
    PRONUNCIATIONS_FILE,
    VIDEO_VOICE,
    VOICE_MINE,
    VOICE_PUBLISH,
    load_takes,
    retake,
    retake_keys,
    save_takes,
    save_voice,
    saved_voice,
    tts,
)
from explainer.words import ensure_words, load_words, parse_text, whisper_available, whisper_path
from explainer.worker import KIT, ProgressBars, chosen_worker, compute, last_line, stream, worker_kind

ON_WINDOWS = os.name == "nt"
ENGINE_CHANGED = 75
RETRIES = 2


def add_words(voice_dir, there=""):
    index_path = voice_dir / "index.json"
    index = json.loads(index_path.read_text()) if index_path.exists() else {}
    todo = [(voice_dir / f"{key}.wav", text) for key, text in index.items() if (voice_dir / f"{key}.wav").exists()]
    todo = [(wav, text) for wav, text in todo if load_words(wav) is None]
    if not todo:
        print("word timings up to date")
        return
    ready = [(wav, text) for wav, text in todo if whisper_path(wav).exists()] if there or not whisper_available() else todo
    for wav, text in ready:
        ensure_words(wav, text, sf.info(str(wav)).duration)
    if ready:
        print(f"word timings added for {counted(len(ready), 'line')}")
    if len(ready) < len(todo):
        why = f"Whisper doesn't run here with {there}" if there else "whisper-cli or its model is missing (run: uv run explainer setup)"
        print(f"{counted(len(todo) - len(ready), 'line')} without word timings; {why}, so word times are estimated")


def level(voice_dir):
    levelled = level_dir(voice_dir)
    if not levelled:
        print("loudness up to date")
        return
    lufs = [value for _, value in levelled]
    print(f"levelled {len(levelled)} lines to {TARGET_LUFS:g} LUFS (now {min(lufs):.1f} to {max(lufs):.1f})")


def local_step(script, *words):
    bars = ProgressBars()
    code, said, last = stream([sys.executable, KIT / script, *words], shown=bars)
    if code:
        raise Failed("not_narrated", f"The audio couldn't be made: {last}", TRY_AGAIN)
    return said


def quiet_step(script, *words):
    done = subprocess.run(
        [sys.executable, str(KIT / script), *map(str, words)],
        cwd=config.ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    warnings = done.stderr.strip().splitlines()
    if done.returncode:
        print("\n".join([*done.stdout.splitlines(), *warnings[:-1]]), flush=True)
        raise Failed("not_narrated", last_line(done.stderr), "do what the message says, then run the command again")
    for warning in warnings:
        print(warning, flush=True)
    return done.stdout


def worker_step(verb, *words, env, again, here):
    code, said, last = compute(verb, *words, env=env)
    if code == ENGINE_CHANGED:
        message = (
            "The voice engine or the voice on the GPU worker was changed while this narration waited for its turn."
            " It stopped before making new audio. Lines that were already done are kept."
        )
        raise Failed("engine_changed", message, again, [{"problem": last}])
    if code:
        raise Failed(
            "not_narrated", "The GPU worker couldn't make the audio. The reason is above.", f"{TRY_AGAIN}{here}", [{"problem": last}]
        )
    return said


def failed_keys(said):
    answers = [line for line in said.splitlines() if line.startswith("[")]
    try:
        return json.loads(answers[-1])
    except (IndexError, ValueError):
        raise Failed("not_narrated", f"The check of the audio gave no result: {last_line(said)}", TRY_AGAIN) from None


class Narration:
    def __init__(
        self, video, publish=False, fresh=False, finishing=False, keep_warnings=False, options=None, phrase=None, names_only=False
    ):
        self.video, self.fresh, self.finishing, self.keep_warnings = video, fresh, finishing, keep_warnings
        self.work, self.style = open_video(video)
        self.options = options or Options()
        self.remote = self.options.there
        self.typed = ["--publish"] * publish + ["--fresh"] * fresh
        self.names_only, self.phrase = names_only, phrase
        if self.remote:
            check_worker(self.options, "narrate", self.plain_command())
        self.scene_there = self.remote and self.style == "manim"
        self.voice = VOICE_PUBLISH if publish else saved_voice(self.work)
        self.voice_dir = self.work / "voice"
        self.pending = self.voice_dir / "pending.json"
        self.raw = KIT / "generated" / f"{video}_raw"
        self.staged = self.raw / "checked"
        self.engine = self.compute = ""
        self.notes_are_current = False
        self.generated, self.new, self.takes, self.numbers = False, set(), [], {}
        self.command = " ".join(["explainer narrate", video, *self.options.place()])

    def plain_command(self):
        step = ["narrate", self.video] if self.phrase is None else ["redo", self.video, shlex.quote(self.phrase)]
        return " ".join(["explainer", *step, *self.typed, *["--names-only"] * self.names_only])

    def here(self):
        return self.options.here(self.plain_command())

    def lines(self):
        if self.style == "manim":
            size = format_args(self.video, saved_format(self.work))["size"]
            options = ["--dry_run", "--progress_bar", "none", "-v", "WARNING", "-r", size]
            worker = OnWorker("dry run", self.here(), self.watch) if self.scene_there else None
            code, _, lines = run_scene(self.video, self.work, options, {VIDEO_VOICE: self.voice or ""}, worker)
            if code or lines is None:
                raise Failed("scene_failed", f"Manim couldn't run the scene of {self.video}. Its error is above.", TRY_AGAIN)
            return lines
        return script_lines(self.video, self.work, self.voice or VOICE_MINE)

    def check_voice(self, lines):
        others = [{"line": line["index"], "voice": line["voice"]} for line in lines if self.voice and line["voice"] != self.voice]
        if others:
            message = f"The publish voice for {self.video} is {self.voice}, but its scene sets another voice itself. Nothing was narrated."
            fix = f"take VOICE out of .work/{self.video}/{self.video}.py, then run the command again"
            if saved_voice(self.work):
                fix += f'. To keep the scene\'s own voice instead, take "voice" out of .work/{self.video}/video.json'
            raise Failed("scene_sets_voice", message, fix, others)

    def check_names(self, lines):
        names = unlisted_names(lines)
        if names:
            message = (
                f"{counted(len(names), 'name')} {'has' if len(names) == 1 else 'have'} no entry in explainer/{PRONUNCIATIONS_FILE.name}."
                ' Add each one: the spoken form if the voice would misread it ("vLLM": "vee el el em"), or the name itself if it reads'
                ' fine ("GPU": "GPU"). Ask the user about names you don\'t know how to say. Nothing was narrated.'
            )
            fix = f"add them to explainer/{PRONUNCIATIONS_FILE.name}, then run the command again"
            raise Failed("names_missing", message, fix, names)

    def queue(self, lines, everything=False):
        self.pending.unlink(missing_ok=True)
        for line in lines:
            tts(line["text"], line["voice"], self.voice_dir, queue_all=everything)
        return self.queued()

    def queued(self):
        return json.loads(self.pending.read_text()) if self.pending.exists() else []

    def made_here(self):
        return self.engine in LOCAL_ENGINES and not self.remote

    def leave_out_finished(self, items):
        self.engine = items[0]["engine"] if items else ""
        if not items:
            return []
        here = self.made_here()
        with self.watch.stage("compare"):
            self.compute = "" if here else self.reachable_worker()
            words = "fresh" if self.fresh else "", self.here() if self.options.setting else ""
            said = quiet_step("changed.py", self.pending, self.voice_dir, self.compute, *words)
        print(said, end="", flush=True)
        todo = self.queued()
        if todo and self.compute == "no-bash":
            fix = "install bash (on Windows, run this inside WSL2), then run the command again"
            raise Failed(
                "bash_missing", "New audio is needed, and the GPU worker needs bash on this computer. On Windows, that means WSL2.", fix
            )
        if todo and not here:
            chosen_worker()
        if todo and here and not whisper_available():
            fix = "run: uv run explainer setup --check, install what it lists, then run the command again"
            raise Failed("whisper_missing", "Every line is checked with Whisper, and it isn't ready on this computer.", fix)
        return todo

    def reachable_worker(self):
        if ON_WINDOWS or not find("bash"):
            return "no-bash"
        try:
            return worker_kind()
        except Failed:
            return "none"

    def make(self, items):
        count, self.generated = len(items), True
        shutil.rmtree(self.raw, ignore_errors=True)
        self.staged.mkdir(parents=True)
        if not self.made_here():
            print(f"{counted(count, 'line')} to generate on the GPU worker with {self.engine}", flush=True)
            lane = "cpu" if self.engine in LOCAL_ENGINES else "gpu"
            words = self.video, self.pending, self.staged, lane, self.watch.attempt
            here = f", or do it on this computer: {self.here()}" if self.engine in LOCAL_ENGINES else ""
            return failed_keys(worker_step("narrate", *words, env=self.watch.for_compute_sh(count), again=self.command, here=here))
        print(f"{counted(count, 'line')} to generate on this computer with Kokoro", flush=True)
        with self.watch.stage("generate", count):
            local_step("engines/kokoro_gen.py", self.pending, self.raw, self.watch.attempt)
        with self.watch.stage("transcribe", count):
            local_step("transcribe.py", self.pending, self.raw, self.staged)
        with self.watch.stage("trim", count):
            local_step("trim_leak.py", self.pending, self.staged)
        with self.watch.stage("verify", count):
            return failed_keys(local_step("verify.py", self.pending, self.staged))

    def wrong_lines(self, items, failed):
        found = []
        for item in items:
            if item["key"] not in failed:
                continue
            text = written(item)
            transcript = whisper_path(self.staged / f"{item['key']}.wav")
            heard = parse_text(json.loads(transcript.read_text())) if transcript.exists() else ""
            for script, said in differences(text, heard, item.get("names")) or [("", "")]:
                found.append({"line": self.numbers[text], "script": script or "nothing", "heard": said or "nothing", "text": text})
        return sorted(found, key=lambda problem: problem["line"])

    def narrate_all(self, lines, items):
        retries = int(os.environ.get("NARRATE_RETRIES") or RETRIES)
        only_doubtful = False
        while items:
            try:
                failed = self.make(items)
            except Failed:
                if not only_doubtful:
                    raise
                print("couldn't make the new takes, so the ones with the right words are kept", flush=True)
                keep_right_words(self.voice_dir)
                return
            doubtful = json.loads(quiet_step("accept.py", self.pending, self.staged, self.voice_dir, json.dumps(failed)))
            self.new |= {written(item) for item in items if item["key"] not in failed}
            if self.watch.attempt >= retries:
                failed, doubtful = keep_right_words(self.voice_dir, items, failed), []
                if failed:
                    raise self.gave_up(failed, self.wrong_lines(items, failed))
            if not failed and not doubtful:
                return
            only_doubtful = not failed
            self.watch.attempt += 1
            again = f"(try {self.watch.attempt} of {retries})"
            if self.engine in LOCAL_ENGINES:
                print(f"trying the lines that failed again at a slightly different speed {again}", flush=True)
            else:
                print(f"trying the lines that failed or may not sound right again with a new take {again}", flush=True)
                for text in retake_keys(self.voice_dir, items, {*failed, *doubtful}):
                    print(f"new take: {text[:90]}")
            items = self.queue(lines)

    def gave_up(self, failed, wrong):
        tries = f" after {self.watch.attempt + 1} tries" if self.watch.attempt else ""
        many = len(failed) > 1
        message = (
            f"{counted(len(failed), 'line')} still {'do' if many else 'does'}n't match the script{tries}."
            f" The audio of {'those lines' if many else 'that line'} was not saved. The other lines are done and will be reused.\n"
            "If only a name differs and you are sure the voice says it right, you can add it to"
            f" explainer/{PRONUNCIATIONS_FILE.name} instead of rewording; names listed there are checked less strictly in every video."
        )
        return Failed("lines_failed", message, f"reword {'those lines' if many else 'that line'}, then run: {self.command}", wrong)

    def track(self):
        folder = self.work / ("public" if self.style == "remotion" else "track")
        try:
            build_track(self.work, folder, self.voice or VOICE_MINE, fonts=self.style == "remotion")
        except FileNotFoundError as error:
            raise Failed("script_changed", f"script.md changed while it was narrated. {error}", self.command) from None
        return [str(folder / name) for name in ("voiceover.wav", "timeline.json", "subtitles.srt", "captions.json")]

    def run(self):
        self.watch, read_at = Stopwatch(), time.time()
        with nullcontext() if self.scene_there else self.watch.stage("collect"):
            lines = self.lines()
        self.numbers = {line["text"]: line["index"] for line in reversed(lines)}
        self.check_voice(lines)
        self.check_names(lines)
        before = load_takes(self.voice_dir)
        if self.phrase is not None:
            self.takes = retake(self.voice_dir, self.phrase, list(dict.fromkeys(line["text"] for line in lines)))
            if not self.takes:
                raise Failed("no_such_line", f"No line of {self.video} contains {self.phrase!r}.", "use words that are in the script")
        try:
            every_item = self.queue(lines, everything=True)
            items = self.leave_out_finished(every_item)
        except BaseException:
            if self.takes:
                save_takes(self.voice_dir, before)
            raise
        forget_old_notes(self.voice_dir, {item["key"] for item in every_item}, accepted=not items and not self.keep_warnings)
        self.notes_are_current = True
        if self.voice and self.voice != saved_voice(self.work):
            save_voice(self.work, self.voice)
        if self.style == "manim":
            save_lines(self.work, lines, read_at)
        if self.fresh:
            for item in items:
                discard_record(self.voice_dir / f"{item['key']}.wav")
        self.narrate_all(lines, items)
        with self.watch.stage("level"):
            level(self.voice_dir)
        with self.watch.stage("words"):
            add_words(self.voice_dir, there=self.options.asked if self.remote else "")
        if self.style == "manim":
            return lines, []
        with self.watch.stage("assemble"):
            return lines, self.track()

    def finish(self, status):
        if self.notes_are_current and delivery_path(self.voice_dir).exists():
            keep_right_words(self.voice_dir)
            if not status:
                mark_as_shown(self.voice_dir)
        shutil.rmtree(self.raw, ignore_errors=True)
        for path in (self.pending, self.voice_dir / "made_by.json"):
            path.unlink(missing_ok=True)
        used = (self.engine, self.compute) if self.generated else ("", "ssh" if self.scene_there else "")
        self.watch.finish(config.WORK, self.video, status, *used)

    def next_step(self):
        if self.finishing:
            return None
        if self.style == "voiceover":
            return f"listen to the track, then run: explainer render {self.video} (it writes the result to output/)"
        return f"explainer render {self.video}"

    def message(self, lines):
        total, new = counted(len(lines), "line"), sum(line["text"] in self.new for line in lines)
        said = [f"{self.video} is narrated: {total}, {new} new." if new else f"All narration of {self.video} was already done ({total})."]
        if self.takes:
            said += ["New takes:", *(f"  take {take + 1}: {text[:90]}" for text, take in self.takes)]
            if self.engine in LOCAL_ENGINES:
                said.append("Kokoro says the same text the same way every time, so a new take sounds the same. Reword the line instead.")
        if self.voice:
            said.append(
                f'The voice is {self.voice}, saved with the video. For the default voice, take "voice" out of .work/{self.video}/video.json.'
            )
        return "\n".join(said)

    def with_warnings(self, result):
        warnings = delivery_warnings(self.voice_dir, self.numbers) if self.notes_are_current else []
        if warnings:
            result.message += f"\n{delivery_advice(self.voice_dir, self.video)}"
            result.problems += warnings
        return result

    def details(self, lines):
        voices = sorted({line["voice"] for line in lines})
        return {"voices": voices, "lines": len(lines), "new": sum(line["text"] in self.new for line in lines)}


def speak(command, video, **options):
    try:
        job = Narration(video, **options)
    except Failed as error:
        return stopped(command, video, error)
    status = 1
    try:
        lines, files = job.run()
        status = 0
        result = Result(True, command, video, message=job.message(lines), files=files, next=job.next_step(), details=job.details(lines))
    except Failed as error:
        result = stopped(command, video, error)
    finally:
        job.finish(status)
    return job.with_warnings(result)


def narrate(video, publish=False, fresh=False, finishing=False, keep_warnings=False, options=None):
    return speak("narrate", video, publish=publish, fresh=fresh, finishing=finishing, keep_warnings=keep_warnings, options=options)


def redo(video, phrase, publish=False, finishing=False, options=None):
    return speak("redo", video, phrase=phrase, publish=publish, finishing=finishing, options=options)


def names_only(video, options=None):
    watch, status = None, 1
    try:
        job = Narration(video, options=options, names_only=True)
        watch = job.watch = Stopwatch() if job.scene_there else None
        job.check_names(job.lines())
        job.pending.unlink(missing_ok=True)
        status = 0
    except Failed as error:
        return stopped("narrate", video, error)
    finally:
        if watch:
            watch.finish(config.WORK, video, status, "", "ssh", "names")
    return Result(True, "narrate", video, message="Every name has a pronunciation. Nothing was narrated.", next=job.command)
