import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

import soundfile as sf

from explainer.config import OUTPUT, ROOT, WORK
from explainer.delivery import delivery_report, keep_current_notes, keep_right_words, list_again
from explainer.formats import format_args, other_outputs, probe, size_problem
from explainer.loudness import TARGET_LUFS, level_dir
from explainer.publish import publish_video, publish_voiceover
from explainer.timings import report
from explainer.voice import (
    PRONUNCIATIONS_FILE,
    VOICE_MINE,
    VOICE_PUBLISH,
    assemble,
    collect,
    parse_script,
    retake,
    retake_keys,
    unlisted_terms,
    voice_dir_of,
    work_dir,
)
from explainer.words import ensure_words, load_words, whisper_available


def video_lines(video_dir):
    script = video_dir / "script.md"
    if script.exists():
        return [e["text"] for e in parse_script(script) if "text" in e]
    recorded = voice_dir_of(video_dir) / "lines.json"
    if recorded.exists():
        return json.loads(recorded.read_text())
    return None


def add_words(voice_dir):
    index_path = voice_dir / "index.json"
    index = json.loads(index_path.read_text()) if index_path.exists() else {}
    todo = [(voice_dir / f"{key}.wav", text) for key, text in index.items() if (voice_dir / f"{key}.wav").exists()]
    todo = [(wav, text) for wav, text in todo if load_words(wav) is None]
    if not todo:
        print("word timings up to date")
        return 0
    if not whisper_available():
        print(
            f"{len(todo)} lines without word timings; whisper-cli or its model is missing (make models), so word times are estimated",
            file=sys.stderr,
        )
        return 0
    for wav, text in todo:
        ensure_words(wav, text, sf.info(str(wav)).duration)
    print(f"word timings added for {len(todo)} lines")
    return 0


def level(voice_dir):
    levelled = level_dir(voice_dir)
    if not levelled:
        print("loudness up to date")
        return 0
    lufs = [value for _, value in levelled]
    print(f"levelled {len(levelled)} lines to {TARGET_LUFS:g} LUFS (now {min(lufs):.1f} to {max(lufs):.1f})")
    return 0


def terms(voice_dir):
    lines_path = voice_dir / "lines.json"
    lines = json.loads(lines_path.read_text()) if lines_path.exists() else []
    found = unlisted_terms(lines)
    if not found:
        return 0
    print(
        f"{len(found)} names have no entry in explainer/{PRONUNCIATIONS_FILE.name}: {', '.join(sorted(found))}\n"
        'Add each one before narrating: the spoken form if the voice would misread it ("vLLM": "vee el el em"),'
        ' or the name itself if it reads fine ("GPU": "GPU"). Ask the user about names you don\'t know how to say.'
        " Nothing was narrated.",
        file=sys.stderr,
    )
    return 1


def finalize(video, mp4, fmt, quality, hint):
    work = WORK / video
    try:
        width, height, fps, duration = probe(mp4)
        problem = size_problem((width, height, fps), fmt, quality, remotion=(work / "package.json").exists())
        if problem:
            rejected = work / "wrong-size.mp4"
            shutil.move(mp4, rejected)
            raise ValueError(f"{problem}. The render is now .work/{video}/{rejected.name}")
        written = publish_video(work, mp4, duration)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"couldn't finish {mp4}: {error}", file=sys.stderr)
        return 1
    print(f"with it: {', '.join(p.name for p in written)}")
    others = [(name, command) for name, command in other_outputs(video, fmt, quality) if not (mp4.parent / name).exists()]
    if others and (hint or (fmt, quality) != ("landscape", "1080")):
        print("other outputs this video can have (use keep=1 on every render but the last):")
        for name, command in others:
            print(f"  {name}: {command}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="explainer", description="Voice-over tools for narrated videos")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_text in [
        ("collect", "queue script lines that have no audio yet"),
        ("assemble", "build voiceover.wav, timeline.json and subtitles.srt"),
    ]:
        p = sub.add_parser(name, help=help_text)
        p.add_argument("script", type=Path, help="Markdown script: one paragraph per narration line, [pause 1.5] for silence")
        p.add_argument("--publish", action="store_true", help="use EXPLAINER_PUBLISH_VOICE instead of EXPLAINER_VOICE")
        if name == "assemble":
            p.add_argument("--gap", type=float, default=0.6, help="silence between lines, in seconds")
    p = sub.add_parser("redo", help="give matching lines a new take (new seed) so the next narration regenerates them")
    p.add_argument("video_dir", type=Path, help=".work/<name>")
    p.add_argument("match", help="case-insensitive text that the lines to retake contain")
    p.add_argument("--publish", action="store_true", help="the video uses EXPLAINER_PUBLISH_VOICE")
    p = sub.add_parser("retake-failed", help="give these lines a new take (used by narrate.sh)")
    p.add_argument("voice_dir", type=Path, help=".work/<name>/voice")
    p.add_argument("pending", type=Path, help="the batch's pending.json")
    p.add_argument("keys", nargs="+", help="JSON lists of line keys, as printed by verify.py and accept.py")
    p = sub.add_parser("keep-right-words", help="go back to each line's take with the right words, and print the keys that have none")
    p.add_argument("voice_dir", type=Path, help=".work/<name>/voice")
    p.add_argument("pending", nargs="?", type=Path, help="the batch's pending.json")
    p.add_argument("keys", nargs="?", default="[]", help="JSON list of failed line keys, as printed by verify.py")
    p = sub.add_parser("keep-current-notes", help="forget the delivery warnings of lines that changed since a run that stopped early")
    p.add_argument("voice_dir", type=Path, help=".work/<name>/voice")
    p.add_argument("pending", type=Path, help="pending.json with every line of the video")
    p = sub.add_parser("delivery-report", help="list the lines whose words are right but may not sound right")
    p.add_argument("voice_dir", type=Path, help=".work/<name>/voice")
    p.add_argument("--publish", action="store_true", help="the video uses EXPLAINER_PUBLISH_VOICE")
    p = sub.add_parser("words", help="add Whisper word timings to every narrated line that lacks them")
    p.add_argument("voice_dir", type=Path, help=".work/<name>/voice")
    p = sub.add_parser("level", help=f"level every narrated line to {TARGET_LUFS:g} LUFS (gain and a true-peak limiter)")
    p.add_argument("voice_dir", type=Path, help=".work/<name>/voice")
    p = sub.add_parser("terms", help="stop narration when acronyms or mixed-case names have no pronunciation entry")
    p.add_argument("voice_dir", type=Path, help=".work/<name>/voice")
    p = sub.add_parser("timings", help="print a run's per-stage timings and append them to .work/<name>/timings.jsonl")
    p.add_argument("stages", type=Path, help="tab-separated stage, seconds, lines, attempt (written by scripts/timings.sh)")
    p.add_argument("--video", required=True)
    p.add_argument("--kind", default="narrate", help="narrate or render")
    p.add_argument("--status", type=int, default=0, help="the run's exit status")
    p.add_argument("--total", type=float, required=True, help="wall time of the whole run, in seconds")
    p.add_argument("--engine", default="", help="narration engine of the batch, if any")
    p.add_argument("--compute", default="", help="compute backend the run used, if any (COMPUTE in config.env)")
    p = sub.add_parser("finalize", help="write a finished video's chapters, transcript and subtitles next to its mp4")
    p.add_argument("video", help="the video's name (its folder under .work/)")
    p.add_argument("mp4", type=Path, help="the finished render")
    p.add_argument("--kept", action="store_true", help="the working files stay, so say which other outputs can be rendered")
    p.add_argument("--format", default="landscape")
    p.add_argument("--quality", default="1080")
    p = sub.add_parser("format-args", help="print the sizes, flags and names for a format and quality, as key=value words")
    p.add_argument("video", help="the video's name")
    p.add_argument("--format", default="landscape")
    p.add_argument("--quality", default="1080")
    args = parser.parse_args(argv)
    if args.command == "format-args":
        try:
            print(" ".join(f"{key}={value}" for key, value in format_args(args.video, args.format, args.quality).items()))
        except ValueError as error:
            print(error, file=sys.stderr)
            return 1
        return 0
    if args.command == "finalize":
        return finalize(args.video, args.mp4, args.format, args.quality, args.kept)
    if args.command == "timings":
        report(args.stages, WORK, args.video, args.kind, args.status, args.total, args.engine, args.compute)
        return 0
    if args.command == "terms":
        return terms(args.voice_dir)
    if args.command == "level":
        return level(args.voice_dir)
    if args.command == "words":
        return add_words(args.voice_dir)
    if args.command == "retake-failed":
        items = json.loads(args.pending.read_text())
        for text in retake_keys(args.voice_dir, items, {key for keys in args.keys for key in json.loads(keys)}):
            print(f"new take: {text[:90]}")
        return 0
    if args.command == "keep-right-words":
        items = json.loads(args.pending.read_text()) if args.pending else []
        print(json.dumps(keep_right_words(args.voice_dir, items, json.loads(args.keys))))
        return 0
    if args.command == "keep-current-notes":
        keep_current_notes(args.voice_dir, json.loads(args.pending.read_text()))
        return 0
    if args.command == "delivery-report":
        if report_text := delivery_report(args.voice_dir, args.voice_dir.resolve().parent.name, args.publish):
            print(report_text)
        return 0
    voice = VOICE_PUBLISH if args.publish else VOICE_MINE

    if args.command == "redo":
        lines = video_lines(args.video_dir)
        if lines is None:
            print("no narration lines recorded yet: run `make narrate` (or `make draft`) once first", file=sys.stderr)
            return 1
        hits = retake(voice_dir_of(args.video_dir), args.match, lines)
        if not hits:
            print(f"no line contains {args.match!r}", file=sys.stderr)
            return 1
        list_again(voice_dir_of(args.video_dir))
        for text, take in hits:
            print(f"take {take + 1}: {text[:90]}")
        if voice.startswith("kokoro:"):
            print("note: Kokoro is deterministic, so a new take sounds the same; reword the line instead", file=sys.stderr)
        return 0

    video_dir = args.script.resolve().parent
    voice_dir = voice_dir_of(video_dir)
    if args.command == "collect":
        entries, missing = collect(args.script, voice, voice_dir)
        lines = sum("text" in e for e in entries)
        print(f"{lines} lines, {missing} without audio" + (f" -> {voice_dir / 'pending.json'}" if missing else ""))
    else:
        remotion = (video_dir / "package.json").exists()
        out_dir = work_dir(video_dir) / "public" if remotion else OUTPUT / video_dir.name
        try:
            out, lines, seconds = assemble(args.script, voice, voice_dir, out_dir, gap=args.gap)
        except FileNotFoundError as error:
            publish = " publish=1" if args.publish else ""
            print(f"{error}\nRun make voiceover video={video_dir.name}{publish} to narrate and assemble them.", file=sys.stderr)
            return 1
        shown = out.relative_to(ROOT) if out.is_relative_to(ROOT) else out
        extra = [] if remotion else [p.name for p in publish_voiceover(args.script, out, seconds)]
        files = ["voiceover.wav", "timeline.json", "subtitles.srt", "captions.json", *extra]
        print(f"{lines} lines, {seconds:.1f}s -> {shown}/{', '.join(files)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
