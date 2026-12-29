import math
import os
import re

from explainer.formats import FPS

DRAFT_LINES = "EXPLAINER_DRAFT_LINES"
LINES_REPORT = "EXPLAINER_LINES_REPORT"


def line_range(text):
    numbers = re.fullmatch(r"([0-9]+)(?:-([0-9]+))?", text)
    first, last = (int(numbers[1]), int(numbers[2] or numbers[1])) if numbers else (0, 0)
    if not 0 < first <= last:
        raise ValueError(f"{text!r} isn't a line, such as 12, or a range of lines, such as 12-15, counting from 1")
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
