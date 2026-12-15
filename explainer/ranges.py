import json
import math
import os

from explainer.formats import FPS

DRAFT_LINES = "EXPLAINER_DRAFT_LINES"


def line_range(first, last=""):
    if not first:
        raise ValueError("to= needs from=: from=<line> drafts one line, from=<line> to=<line> a range")
    for name, value in (("from", first), ("to", last or first)):
        if not (value.isascii() and value.isdigit() and int(value) > 0):
            raise ValueError(f"{name}={value}: expected a line number, counting from 1")
    first, last = int(first), int(last or first)
    if last < first:
        raise ValueError(f"from={first} to={last}: from must not be after to")
    return first, last


def past_the_end(first, last, total):
    wanted = f"line {first}" if first == last else f"lines {first}-{last}"
    return f"can't draft {wanted}: this video has {total} line{'' if total == 1 else 's'}"


def drafted_lines():
    value = os.environ.get(DRAFT_LINES)
    return tuple(int(n) for n in value.split("-")) if value else None


def frame_range(timeline, first, last):
    if last > len(timeline):
        raise ValueError(past_the_end(first, last, len(timeline)))
    start, end, video_end = (round(t * FPS, 6) for t in (timeline[first - 1]["start"], timeline[last - 1]["end"], timeline[-1]["end"]))
    return math.floor(start), min(math.ceil(end), math.ceil(video_end) - 1)


def draft_range(work, first, last):
    first, last = line_range(first, last)
    if not (work / "package.json").exists():
        return f"{first}-{last}"
    timeline = work / "public" / "timeline.json"
    if not timeline.exists():
        raise ValueError(f"timeline.json is missing from .work/{work.name}/public/: run `make voiceover video={work.name}` first")
    start, end = frame_range(json.loads(timeline.read_text()), first, last)
    return f"{start}-{end}"
