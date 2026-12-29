import json
import subprocess
from fractions import Fraction
from pathlib import Path

FORMATS = ("landscape", "vertical")
QUALITIES = ("1080", "4k")
FPS = 30
DRAFT_FPS = 15
SIZES = {
    ("landscape", "1080"): (1920, 1080),
    ("landscape", "4k"): (3840, 2160),
    ("vertical", "1080"): (1080, 1920),
    ("vertical", "4k"): (2160, 3840),
}
DRAFT_SIZES = {"landscape": (854, 480), "vertical": (480, 854)}
SHORT_SIDE = 8
SAFE_AREAS = {
    "landscape": {"left": 0.5, "right": 0.5, "top": 0.5, "bottom": 0.5},
    "vertical": {"left": 0.5, "right": 1.1, "top": 1.5, "bottom": 3.0},
}


def check(fmt, quality):
    for name, value, choices in (("format", fmt, FORMATS), ("quality", quality, QUALITIES)):
        if value not in choices:
            raise ValueError(f"{name}={value}: expected {' or '.join(choices)}")


def pixel_size(fmt, quality="1080"):
    check(fmt, quality)
    return SIZES[fmt, quality]


def video_settings(work):
    path = Path(work) / "video.json"
    settings = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if not isinstance(settings, dict):
        raise ValueError("it isn't a JSON object")
    return settings


def saved_format(work):
    fmt = video_settings(work).get("format", "landscape")
    check(fmt, "1080")
    return fmt


def format_of(width, height):
    return "vertical" if height > width else "landscape"


def frame_size(width, height):
    ratio = max(width, height) / min(width, height)
    if abs(ratio - 16 / 9) < 0.01:
        ratio = 16 / 9
    long_side = SHORT_SIDE * ratio
    return (SHORT_SIDE, long_side) if height > width else (long_side, SHORT_SIDE)


def output_name(video, fmt="landscape", quality="1080"):
    check(fmt, quality)
    return video + (".vertical" if fmt == "vertical" else "") + (".4k" if quality == "4k" else "")


def remotion_props(fmt):
    return json.dumps({"format": fmt}, separators=(",", ":"))


def format_args(video, fmt="landscape", quality="1080"):
    width, height = pixel_size(fmt, quality)
    draft_width, draft_height = DRAFT_SIZES[fmt]
    return {
        "name": output_name(video, fmt, quality),
        "size": f"{width},{height}",
        "fps": FPS,
        "media": f"{height}p{FPS}",
        "scale": width // pixel_size(fmt)[0],
        "props": remotion_props(fmt),
        "draft_size": f"{draft_width},{draft_height}",
        "draft_media": f"{draft_height}p{DRAFT_FPS}",
    }


def other_outputs(video, fmt, quality, own="landscape"):
    lines = []
    for other_format, other_quality in SIZES:
        if (other_format, other_quality) != (fmt, quality):
            options = [f"format={other_format}"] * (other_format != own) + [f"quality={other_quality}"] * (other_quality != "1080")
            lines.append((f"{output_name(video, other_format, other_quality)}.mp4", " ".join([f"make render video={video}", *options])))
    return lines


def probe(mp4):
    command = ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate:format=duration"]
    result = subprocess.run([*command, "-of", "json", str(mp4)], check=True, capture_output=True, text=True)
    data = json.loads(result.stdout)
    if not data.get("streams"):
        raise ValueError("it has no video stream")
    stream = data["streams"][0]
    return stream["width"], stream["height"], Fraction(stream["r_frame_rate"]), float(data["format"]["duration"])


def size_problem(actual, fmt, quality, remotion=False):
    width, height, fps = actual
    expected = (*pixel_size(fmt, quality), FPS)
    if (width, height, fps) == expected:
        return None
    problem = f"it is {width}x{height} at {float(fps):g} fps, not {expected[0]}x{expected[1]} at {FPS} fps"
    if remotion:
        problem += (
            "; a Remotion project made before format= existed ignores it: copy src/Root.tsx, src/Video.tsx and src/timeline.ts"
            " from templates/remotion/ into the project (keeping your own changes) and render again"
        )
    return problem
