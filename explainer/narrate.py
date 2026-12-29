import json
import os
import shutil
import subprocess
import sys

import soundfile as sf

from explainer import config
from explainer.checks import discard_record
from explainer.formats import format_args, saved_format
from explainer.line_match import differences
from explainer.loudness import TARGET_LUFS, level_dir
from explainer.result import Result
from explainer.timings import Stopwatch
from explainer.video import open_video, run_scene, unlisted_names
from explainer.voice import (
    LOCAL_ENGINES,
    PRONUNCIATIONS_FILE,
    VIDEO_VOICE,
    VOICE_MINE,
    VOICE_PUBLISH,
    assemble,
    load_takes,
    parse_script,
    retake,
    retake_keys,
    save_takes,
    save_voice,
    saved_voice,
    tts,
    voice_item,
)
from explainer.words import ensure_words, load_words, parse_text, whisper_available, whisper_path
from explainer.worker import TRY_AGAIN, Failed, ProgressBars, chosen_worker, compute, last_line, stream, worker_kind

KIT = config.ROOT / "voice_kit"


def counted(number, thing):
    return f"{number} {thing}{'' if number == 1 else 's'}"


def add_words(voice_dir):
    index_path = voice_dir / "index.json"
    index = json.loads(index_path.read_text()) if index_path.exists() else {}
    todo = [(voice_dir / f"{key}.wav", text) for key, text in index.items() if (voice_dir / f"{key}.wav").exists()]
    todo = [(wav, text) for wav, text in todo if load_words(wav) is None]
    if not todo:
        print("word timings up to date")
    elif not whisper_available():
        print(f"{len(todo)} lines without word timings; whisper-cli or its model is missing (make models), so word times are estimated")
    else:
        for wav, text in todo:
            ensure_words(wav, text, sf.info(str(wav)).duration)
        print(f"word timings added for {len(todo)} lines")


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
    print(done.stdout, end="", flush=True)
    *above, last = done.stderr.strip().splitlines() or [""]
    print("\n".join(above if done.returncode else [*above, last]), end="\n" if last else "", flush=True)
    if done.returncode:
        raise Failed("not_narrated", last, "do what the message says, then run the command again")


def gpu_step(verb, *words, env):
    code, said, last = compute(verb, *words, env=env)
    if code:
        raise Failed("not_narrated", "The GPU machine couldn't make the audio. The reason is above.", TRY_AGAIN, [{"problem": last}])
    return said


def failed_keys(said):
    answers = [line for line in said.splitlines() if line.startswith("[")]
    try:
        return json.loads(answers[-1])
    except (IndexError, ValueError):
        raise Failed("not_narrated", f"The check of the audio gave no result: {last_line(said)}", TRY_AGAIN) from None


class Narration:
    def __init__(self, video, publish=False, fresh=False, finishing=False):
        self.video, self.fresh, self.finishing = video, fresh, finishing
        self.work, self.style = open_video(video)
        self.voice = VOICE_PUBLISH if publish else saved_voice(self.work)
        self.voice_dir = self.work / "voice"
        self.pending = self.voice_dir / "pending.json"
        self.raw = KIT / "generated" / f"{video}_raw"
        self.staged = self.raw / "checked"
        self.watch = Stopwatch()
        self.engine = self.compute = ""
        self.generated, self.new, self.takes = False, set(), []
        self.command = f"make {'narrate' if self.style == 'manim' else 'voiceover'} video={video}"

    def lines(self):
        if self.style == "manim":
            size = format_args(self.video, saved_format(self.work))["size"]
            options = ["--dry_run", "--progress_bar", "none", "-v", "WARNING", "-r", size]
            code, _, lines = run_scene(self.video, self.work, options, {VIDEO_VOICE: self.voice or ""})
            if code or lines is None:
                raise Failed("scene_failed", f"Manim couldn't run the scene of {self.video}. Its error is above.", TRY_AGAIN)
            return lines
        voice, script = self.voice or VOICE_MINE, self.work / "script.md"
        try:
            voice_item(voice)
        except (ValueError, IndexError):
            fix = "correct EXPLAINER_VOICE or EXPLAINER_PUBLISH_VOICE in config.env, then run the command again"
            raise Failed("bad_voice", f"{voice!r} isn't a voice.", fix) from None
        texts = [entry["text"] for entry in parse_script(script) if "text" in entry] if script.is_file() else []
        if not texts:
            fix = f"write .work/{self.video}/script.md, one paragraph for each line, then run the command again"
            raise Failed("no_lines", f"{self.video} has no lines to narrate yet.", fix)
        return [{"index": number, "text": text, "voice": voice} for number, text in enumerate(texts, 1)]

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

    def leave_out_finished(self, items):
        self.engine = items[0]["engine"] if items else ""
        if not items:
            return []
        local = self.engine in LOCAL_ENGINES
        with self.watch.stage("compare"):
            self.compute = "" if local else self.reachable_worker()
            quiet_step("changed.py", self.pending, self.voice_dir, self.compute, *(["fresh"] if self.fresh else []))
        todo = self.queued()
        if todo and not local:
            chosen_worker()
        if todo and local and not whisper_available():
            fix = "run: uv run explainer setup --check, install what it lists, then run the command again"
            raise Failed("whisper_missing", "Every line is checked with Whisper, and it isn't ready on this computer.", fix)
        return todo

    def reachable_worker(self):
        try:
            return worker_kind()
        except Failed as error:
            if error.reason == "bash_missing":
                return "no-bash"
            raise

    def make(self, items):
        count, self.generated = len(items), True
        shutil.rmtree(self.raw, ignore_errors=True)
        self.staged.mkdir(parents=True)
        if self.engine not in LOCAL_ENGINES:
            print(f"{counted(count, 'line')} to generate with {self.engine}", flush=True)
            env = self.watch.for_compute_sh(count)
            gpu_step("run-pending", self.pending, self.raw, env=env)
            return failed_keys(gpu_step("check", self.pending, self.raw, self.staged, env=env))
        print(f"{counted(count, 'line')} to generate on this computer with Kokoro", flush=True)
        with self.watch.stage("generate", count):
            local_step("engines/kokoro_gen.py", self.pending, self.raw, self.watch.attempt)
        with self.watch.stage("transcribe", count):
            local_step("transcribe.py", self.pending, self.raw, self.staged)
        with self.watch.stage("trim", count):
            local_step("trim_leak.py", self.pending, self.staged)
        with self.watch.stage("verify", count):
            return failed_keys(local_step("verify.py", self.pending, self.staged))

    def wrong_lines(self, lines, items, failed):
        numbers = {line["text"]: line["index"] for line in reversed(lines)}
        found = []
        for item in items:
            if item["key"] not in failed:
                continue
            text = item.get("line", item["text"])
            transcript = whisper_path(self.staged / f"{item['key']}.wav")
            heard = parse_text(json.loads(transcript.read_text())) if transcript.exists() else ""
            for script, said in differences(text, heard, item.get("names")) or [("", "")]:
                found.append({"line": numbers[text], "script": script or "nothing", "heard": said or "nothing", "text": text})
        return sorted(found, key=lambda problem: problem["line"])

    def narrate_all(self, lines, items):
        retries = int(os.environ.get("NARRATE_RETRIES") or 2)
        while items:
            failed = self.make(items)
            wrong = self.wrong_lines(lines, items, failed)
            quiet_step("accept.py", self.pending, self.staged, self.voice_dir, json.dumps(failed))
            self.new |= {item.get("line", item["text"]) for item in items if item["key"] not in failed}
            if not failed:
                return
            if self.watch.attempt >= retries:
                raise self.gave_up(failed, wrong)
            self.watch.attempt += 1
            how = "at a slightly different speed" if self.engine in LOCAL_ENGINES else "with a new take"
            print(f"trying the lines that failed again {how} (try {self.watch.attempt} of {retries})", flush=True)
            if self.engine not in LOCAL_ENGINES:
                for text in retake_keys(self.voice_dir, items, set(failed)):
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

    def build_track(self):
        folder = self.work / ("public" if self.style == "remotion" else "track")
        try:
            assemble(self.work / "script.md", self.voice or VOICE_MINE, self.voice_dir, folder)
        except FileNotFoundError as error:
            raise Failed("script_changed", f"script.md changed while it was narrated. {error}", self.command) from None
        if self.style == "remotion":
            (folder / "fonts").mkdir(exist_ok=True)
            for font in (config.ROOT / "explainer/fonts").glob("*.[ot]tf"):
                shutil.copy(font, folder / "fonts")
        return [str(folder / name) for name in ("voiceover.wav", "timeline.json", "subtitles.srt", "captions.json")]

    def run(self, phrase=None):
        with self.watch.stage("collect"):
            lines = self.lines()
        self.check_voice(lines)
        self.check_names(lines)
        if self.voice and self.voice != saved_voice(self.work):
            save_voice(self.work, self.voice)
        before = load_takes(self.voice_dir)
        if phrase is not None:
            self.takes = retake(self.voice_dir, phrase, list(dict.fromkeys(line["text"] for line in lines)))
            if not self.takes:
                raise Failed("no_such_line", f"No line of {self.video} contains {phrase!r}.", "use words that are in the script")
        try:
            items = self.leave_out_finished(self.queue(lines, everything=True))
        except BaseException:
            if self.takes:
                save_takes(self.voice_dir, before)
            raise
        if self.fresh:
            for item in items:
                discard_record(self.voice_dir / f"{item['key']}.wav")
        self.narrate_all(lines, items)
        with self.watch.stage("level"):
            level(self.voice_dir)
        with self.watch.stage("words"):
            add_words(self.voice_dir)
        if self.style == "manim":
            return lines, []
        with self.watch.stage("assemble"):
            return lines, self.build_track()

    def finish(self, status):
        shutil.rmtree(self.raw, ignore_errors=True)
        for path in (self.pending, self.voice_dir / "made_by.json"):
            path.unlink(missing_ok=True)
        used = (self.engine, self.compute) if self.generated else ("", "")
        self.watch.finish(config.WORK, self.video, status, *used)

    def next_step(self):
        if self.finishing:
            return None
        if self.style == "voiceover":
            return f"listen to the track, then run: make voiceover video={self.video} (it writes output/{self.video}/)"
        return f"make render video={self.video}"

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

    def details(self, lines):
        voices = sorted({line["voice"] for line in lines})
        return {"voices": voices, "lines": len(lines), "new": sum(line["text"] in self.new for line in lines)}


def attempt(command, video, work):
    try:
        return work()
    except Failed as error:
        return Result(False, command, video, reason=error.reason, message=str(error), problems=error.problems, next=error.next_step)


def speak(command, video, phrase=None, **options):
    def work():
        job, status = Narration(video, **options), 1
        try:
            lines, files = job.run(phrase)
            status = 0
        finally:
            job.finish(status)
        return Result(True, command, video, message=job.message(lines), files=files, next=job.next_step(), details=job.details(lines))

    return attempt(command, video, work)


def narrate(video, publish=False, fresh=False, finishing=False):
    return speak("narrate", video, publish=publish, fresh=fresh, finishing=finishing)


def redo(video, phrase, publish=False, finishing=False):
    return speak("redo", video, phrase, publish=publish, finishing=finishing)


def names_only(video):
    def work():
        job = Narration(video)
        try:
            job.check_names(job.lines())
        finally:
            job.pending.unlink(missing_ok=True)
            job.watch.path.unlink()
        return Result(True, "narrate", video, message="Every name has a pronunciation. Nothing was narrated.", next=job.command)

    return attempt("narrate", video, work)
