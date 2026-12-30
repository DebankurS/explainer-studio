import os
import sys
import threading
import time
import traceback
from contextlib import contextmanager, redirect_stderr, redirect_stdout, suppress
from dataclasses import replace

from explainer.narrate import narrate
from explainer.render import Options, Rendering, check_worker, no_pictures
from explainer.result import Failed, Result, stopped
from explainer.video import open_video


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


def finish_one(video, options, voiceover, tag, publish, fresh, keep):
    try:
        job = Rendering(video, Options() if voiceover else options, keep)
    except Failed as error:
        return stopped("finish", video, error)
    log, failure = job.work / "finish.log", None
    with logged(log):
        try:
            announce(f"{tag}: narration")
            narrated = narrate(video, publish, fresh, finishing=True, keep_warnings=True, options=options)
            if narrated.ok:
                job.keep = keep or bool(narrated.problems)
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
    spoken = [video for video in videos if video in voiceovers and options.for_pictures()]
    pictures = [video for video in videos if video not in spoken]
    groups = [(pictures, options.typed()), (spoken, options.place())]
    return [" ".join(["explainer finish", *names, *typed, *flags]) for names, typed in groups if names]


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
    again = ", then ".join(finish_commands([result.video for result in failed], voiceovers, options, flags))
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


def finish(videos, publish=False, fmt=None, quality="1080", remote=False, keep=False, fresh=False, mixed=False, setting=False):
    videos, options, start = list(dict.fromkeys(videos)), Options(fmt, quality, remote, setting), time.monotonic()
    flags = [f"--{name}" for name, given in (("publish", publish), ("fresh", fresh), ("keep", keep)) if given]
    voiceovers = [video for video in videos if is_voiceover(video)]
    try:
        if voiceovers and options.for_pictures() and not mixed:
            raise no_pictures(voiceovers, options.for_pictures(), alone=len(videos) == 1)
        if options.there:
            check_worker(options, "finish it", *finish_commands(videos, voiceovers, replace(options, remote=False), flags))
    except Failed as error:
        return stopped("finish", videos[0] if len(videos) == 1 else None, error)
    results = []
    for number, video in enumerate(videos, 1):
        tag = f"[{number}/{len(videos)}] {video}"
        try:
            result = finish_one(video, options, video in voiceovers, tag, publish, fresh, keep)
        except Exception as error:
            result = crashed(video, error)
        results.append(result)
        minutes, seconds = divmod(round(time.monotonic() - start), 60)
        announce(f"{tag}: {'done' if result.ok else 'FAILED'} ({minutes}m{seconds:02d}s so far)")
        if len(videos) > 1:
            print(result.as_text(), file=sys.stderr, flush=True)
    return results[0] if len(results) == 1 else summary(results, voiceovers, options, flags)
