import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from explainer import cli
from explainer.formats import format_args, format_of, frame_size, other_outputs, output_name, pixel_size, saved_format

ROOT = Path(__file__).resolve().parents[1]
REMOTION = ROOT / "templates" / "remotion"
needs_ffmpeg = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="needs ffmpeg")
needs_make = pytest.mark.skipif(not (shutil.which("make") and shutil.which("uv")), reason="needs make and uv")


@pytest.mark.parametrize(
    "fmt, quality, size, media, scale, name",
    [
        ("landscape", "1080", (1920, 1080), "1080p30", 1, "x"),
        ("landscape", "4k", (3840, 2160), "2160p30", 2, "x.4k"),
        ("vertical", "1080", (1080, 1920), "1920p30", 1, "x.vertical"),
        ("vertical", "4k", (2160, 3840), "3840p30", 2, "x.vertical.4k"),
    ],
)
def test_sizes_names_and_flags(fmt, quality, size, media, scale, name):
    args = format_args("x", fmt, quality)
    assert pixel_size(fmt, quality) == size
    assert (args["size"], args["media"], args["scale"], args["fps"]) == (f"{size[0]},{size[1]}", media, scale, 30)
    assert args["name"] == output_name("x", fmt, quality) == name
    assert json.loads(args["props"]) == {"format": fmt}
    assert format_of(*size) == fmt


@pytest.mark.parametrize(
    "pixels, frame",
    [((1920, 1080), (14.2222, 8)), ((854, 480), (14.2222, 8)), ((2160, 3840), (8, 14.2222)), ((480, 854), (8, 14.2222))],
)
def test_frame_keeps_the_short_side_at_8_units(pixels, frame):
    assert frame_size(*pixels) == pytest.approx(frame, abs=1e-4)


def test_other_outputs_name_the_rest():
    assert other_outputs("x", "vertical", "1080") == [
        ("x.mp4", "make render video=x"),
        ("x.4k.mp4", "make render video=x quality=4k"),
        ("x.vertical.4k.mp4", "make render video=x format=vertical quality=4k"),
    ]


def test_format_args_command(capsys):
    assert cli.main(["format-args", "x", "--format", "vertical", "--quality", "4k"]) == 0
    words = capsys.readouterr().out.split()
    assert {"name=x.vertical.4k", "size=2160,3840", 'props={"format":"vertical"}'} <= set(words)
    assert all("=" in w for w in words)


@pytest.mark.parametrize("option, value, choices", [("--format", "square", "landscape or vertical"), ("--quality", "8k", "1080 or 4k")])
def test_format_args_rejects_other_values(option, value, choices, capsys):
    assert cli.main(["format-args", "x", option, value]) == 1
    assert choices in capsys.readouterr().err


@pytest.fixture
def make(tmp_path):
    for name in ("Makefile", "scripts"):
        (tmp_path / name).symlink_to(ROOT / name)
    work = tmp_path / ".work" / "x"
    work.mkdir(parents=True)
    (work / "x.py").write_text("class X(NarratedScene):\n    pass\n")

    def run(*args):
        command = ["make", "-n", "video=x", *args]
        env = {"PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin:/usr/local/bin", "HOME": str(tmp_path)}
        return subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, text=True)

    (tmp_path / "bin").mkdir()
    uv = tmp_path / "bin" / "uv"
    uv.write_text(f'#!/bin/sh\nshift 2\ncd "{ROOT}" && exec "{shutil.which("uv")}" run --no-sync explainer "$@"\n')
    uv.chmod(0o755)
    return run


@needs_make
@pytest.mark.parametrize(
    "args, expected",
    [
        (["render"], ["manim -r 1920,1080 --frame_rate 30", "1080p30/X.mp4 output/x.mp4", "cleanup.sh x output/x.mp4"]),
        (["render", "format=vertical"], ["manim -r 1080,1920 --frame_rate 30", "1920p30/X.mp4 output/x.vertical.mp4"]),
        (["render", "quality=4k"], ["manim -r 3840,2160 --frame_rate 30", "output/x.4k.mp4"]),
        (
            ["render", "IS_REMOTION=1", "format=vertical", "quality=4k"],
            ["""--props='{"format":"vertical"}' --scale=2""", "x.vertical.4k.mp4"],
        ),
        (["render", "where=remote", "format=vertical"], ['render x "X" vertical 1080', "--dry_run --progress_bar none -r 1080,1920"]),
        (["draft"], ["explainer draft x"]),
        (["draft", "format=vertical", "quality=4k"], ["explainer draft x  --vertical", "note: quality=4k"]),
    ],
)
def test_make_passes_the_options(make, args, expected):
    result = make(*args)
    assert result.returncode == 0, result.stderr
    for part in expected:
        assert part in result.stdout


@needs_make
@pytest.mark.parametrize("args", [["render", "format=square"], ["draft", "quality=8k"], ["render", "fps=60"], ["finish", "fps=60"]])
def test_make_stops_on_other_values(make, args):
    result = make(*args)
    assert result.returncode != 0
    assert "vertical" in result.stderr or "4k" in result.stderr


@needs_make
@pytest.mark.parametrize("target", ["draft", "render"])
def test_make_without_a_video_shows_the_usage(make, target):
    result = make(target, "video=")
    assert result.returncode == 0, result.stderr
    assert f"usage: make {target} video=<name>" in result.stdout


@pytest.fixture
def stubbed(tmp_path):
    (tmp_path / "Makefile").symlink_to(ROOT / "Makefile")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "finish.sh").symlink_to(ROOT / "scripts" / "finish.sh")
    (tmp_path / "scripts" / "cleanup.sh").write_text('#!/bin/sh\necho "cleaned $1"\n')
    for path in tmp_path.glob("scripts/*.sh"):
        path.chmod(0o755)
    voice = tmp_path / ".work" / "x" / "voice"
    voice.mkdir(parents=True)
    (voice.parent / "script.md").write_text("A line.\n")
    return tmp_path


@needs_make
@pytest.mark.parametrize("warned", [False, True])
def test_a_voice_over_keeps_its_files_while_a_line_may_not_sound_right(stubbed, warned):
    if warned:
        (stubbed / ".work/x/voice/delivery.json").write_text("{}")
    (stubbed / "bin").mkdir()
    (stubbed / "bin" / "uv").write_text('#!/bin/sh\necho "uv $*"\n')
    (stubbed / "bin" / "uv").chmod(0o755)
    env = {**os.environ, "PATH": f"{stubbed / 'bin'}:{os.environ['PATH']}"}
    result = subprocess.run(["make", "voiceover", "video=x"], cwd=stubbed, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert ("cleaned x" in result.stdout) != warned
    assert ("kept .work/x/, because some lines may not sound right" in result.stdout) == warned


@needs_make
@pytest.mark.parametrize("warned", [False, True])
@pytest.mark.parametrize("cached", [False, True])
def test_finish_keeps_the_files_while_a_line_may_not_sound_right(stubbed, warned, cached):
    (stubbed / ".work/x/package.json").write_text("{}")
    (stubbed / "bin").mkdir()
    for name, code in {"uv": "exit 0", "make": 'echo "make $*"' + ("; rm -f .work/x/voice/delivery.json" if cached else "")}.items():
        (stubbed / "bin" / name).write_text(f"#!/bin/sh\n{code}\n")
        (stubbed / "bin" / name).chmod(0o755)
    if warned:
        (stubbed / ".work/x/voice/delivery.json").write_text("{}")
    env = {**os.environ, "PATH": f"{stubbed / 'bin'}:{os.environ['PATH']}", "KEEP": ""}
    result = subprocess.run(["bash", "scripts/finish.sh", "x"], cwd=stubbed, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert ("make render video=x keep=1" in result.stdout) == warned
    assert ("keeping .work/x/" in result.stdout) == warned


@needs_ffmpeg
@pytest.mark.parametrize("remotion", [False, True])
def test_finalize_rejects_the_wrong_size(tmp_path, monkeypatch, capsys, remotion):
    monkeypatch.setattr(cli, "WORK", tmp_path)
    (tmp_path / "x").mkdir()
    if remotion:
        (tmp_path / "x" / "package.json").write_text("{}")
    mp4 = tmp_path / "x.vertical.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=1920x1080:rate=30:duration=1", str(mp4)], check=True)
    assert cli.main(["finalize", "x", str(mp4), "--format", "vertical"]) == 1
    err = capsys.readouterr().err
    assert "1920x1080" in err and "1080x1920" in err
    assert ("src/Root.tsx" in err) == remotion
    assert "wrong-size.mp4" in err
    assert not mp4.exists() and (tmp_path / "x" / "wrong-size.mp4").exists()
    assert not (tmp_path / "x.vertical.srt").exists()


@pytest.mark.skipif(
    not (shutil.which("npx") and (ROOT / "node_modules" / "typescript").exists()), reason="needs Node.js and the Remotion packages"
)
def test_remotion_template_type_checks():
    result = subprocess.run(["npx", "tsc", "--noEmit"], cwd=REMOTION, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout


def test_the_shape_saved_with_a_video(tmp_path):
    assert saved_format(tmp_path) == "landscape"
    (tmp_path / "video.json").write_text('{"format": "vertical"}')
    assert saved_format(tmp_path) == "vertical"
