import argparse
import sys

from explainer.formats import format_args


def main(argv=None):
    parser = argparse.ArgumentParser(prog="explainer", description="Internal steps for scripts")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("format-args", help="print the sizes, flags and names for a format and quality, as key=value words")
    p.add_argument("video", help="the video's name")
    p.add_argument("--format", default="landscape")
    p.add_argument("--quality", default="1080")
    args = parser.parse_args(argv)
    try:
        print(" ".join(f"{key}={value}" for key, value in format_args(args.video, args.format, args.quality).items()))
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
