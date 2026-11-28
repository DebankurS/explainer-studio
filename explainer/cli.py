import argparse
import sys
from pathlib import Path

from explainer.voice import VOICE_MINE, VOICE_PUBLISH, assemble, collect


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
    args = parser.parse_args(argv)
    voice = VOICE_PUBLISH if args.publish else VOICE_MINE
    voice_dir = args.script.resolve().parent / "voice"
    if args.command == "collect":
        entries, missing = collect(args.script, voice, voice_dir)
        lines = sum("text" in e for e in entries)
        print(f"{lines} lines, {missing} without audio" + (f" -> {voice_dir / 'pending.json'}" if missing else ""))
    else:
        out, lines, seconds = assemble(args.script, voice, voice_dir, args.script.resolve().parent / "out", gap=args.gap)
        print(f"{lines} lines, {seconds:.1f}s -> {out}/voiceover.wav, timeline.json, subtitles.srt")
    return 0


if __name__ == "__main__":
    sys.exit(main())
