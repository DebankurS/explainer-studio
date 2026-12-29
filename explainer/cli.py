import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from explainer.config import OUTPUT, ROOT, WORK
from explainer.formats import format_args, other_outputs, probe, size_problem
from explainer.publish import publish_video, publish_voiceover
from explainer.timings import report
from explainer.voice import VOICE_MINE, assemble, saved_voice, voice_dir_of, work_dir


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
    p = sub.add_parser("assemble", help="build voiceover.wav, timeline.json and subtitles.srt")
    p.add_argument("script", type=Path, help="Markdown script: one paragraph per narration line, [pause 1.5] for silence")
    p.add_argument("--gap", type=float, default=0.6, help="silence between lines, in seconds")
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
    video_dir = args.script.resolve().parent
    remotion = (video_dir / "package.json").exists()
    out_dir = work_dir(video_dir) / "public" if remotion else OUTPUT / video_dir.name
    voice = saved_voice(work_dir(video_dir)) or VOICE_MINE
    try:
        out, lines, seconds = assemble(args.script, voice, voice_dir_of(video_dir), out_dir, gap=args.gap)
    except FileNotFoundError as error:
        print(f"{error}\nRun make voiceover video={video_dir.name} to narrate and assemble them.", file=sys.stderr)
        return 1
    shown = out.relative_to(ROOT) if out.is_relative_to(ROOT) else out
    extra = [] if remotion else [p.name for p in publish_voiceover(args.script, out, seconds)]
    files = ["voiceover.wav", "timeline.json", "subtitles.srt", "captions.json", *extra]
    print(f"{lines} lines, {seconds:.1f}s -> {shown}/{', '.join(files)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
