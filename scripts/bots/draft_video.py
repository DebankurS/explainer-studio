import argparse
import json
import subprocess
import sys
from pathlib import Path

from explainer.formats import DRAFT_SIZES, probe

ROOT = Path(__file__).resolve().parents[2]
SIZES = {"manim": DRAFT_SIZES["landscape"], "remotion": (480, 270)}


class Wrong(Exception):
    pass


def explainer(*words):
    print(f"== explainer {' '.join(words)}", flush=True)
    done = subprocess.run(["explainer", *words, "--json"], cwd=ROOT, stdout=subprocess.PIPE, encoding="utf-8")
    try:
        result = json.loads(done.stdout)
    except ValueError:
        raise Wrong(f"explainer {words[0]} gave no result.") from None
    print(result["message"], flush=True)
    if done.returncode or not result["ok"]:
        for problem in result["problems"]:
            print(problem, flush=True)
        raise Wrong(f"explainer {words[0]} failed.")
    return result


def check_draft(files, size):
    if len(files) != 1 or not Path(files[0]).is_file():
        raise Wrong("The draft doesn't exist.")
    try:
        width, height, *_ = probe(files[0])
    except (KeyError, ValueError, subprocess.CalledProcessError):
        raise Wrong("The draft isn't a readable video.") from None
    if (width, height) != size:
        raise Wrong(f"The draft is {width}x{height}, not {size[0]}x{size[1]}.")


def main():
    parser = argparse.ArgumentParser(description="Make a new video from a template, draft it without audio, and check the draft.")
    parser.add_argument("style", choices=SIZES)
    style = parser.parse_args().style
    video, size = f"weekly_{style}", SIZES[style]
    try:
        explainer("new", video, "--style", style)
        check_draft(explainer("draft", video)["files"], size)
    except Wrong as problem:
        print(f"::error::{problem}")
        return 1
    print(f"The {style} draft exists and is {size[0]}x{size[1]}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
