import json
import subprocess
import sys
from difflib import SequenceMatcher
from pathlib import Path

from explainer.voice import parse_script, srt_text

MIN_CHAPTERS = 3
MIN_CHAPTER_SECONDS = 10


def quoted(titles):
    return ", ".join(repr(t) for t in titles)


def from_zero(chapters):
    return [{**chapters[0], "start": 0}, *chapters[1:]] if chapters else []


def script_chapters(entries, timeline):
    script, spoken = [e["text"] for e in entries if "text" in e], [e["text"] for e in timeline]
    if script != spoken:
        print("script.md changed after it was narrated: run make voiceover again to bring the video up to date", file=sys.stderr)
    blocks = SequenceMatcher(None, script, spoken, autojunk=False).get_matching_blocks()
    position = {block.a + i: block.b + i for block in blocks for i in range(block.size)}
    sections, line = [], 0
    for entry in entries:
        if "heading" in entry:
            sections.append((entry["heading"], []))
        elif "text" in entry:
            if sections and line in position:
                sections[-1][1].append(position[line])
            line += 1
    silent = [title for title, lines in sections if not lines]
    if silent:
        print(f"chapters: left out headings with no narration under them: {quoted(silent)}", file=sys.stderr)
    return from_zero([{"title": title, "start": timeline[lines[0]]["start"]} for title, lines in sections if lines])


def timestamp(seconds):
    minutes, s = divmod(int(seconds), 60)
    h, m = divmod(minutes, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def chapters_text(chapters):
    return "".join(f"{timestamp(c['start'])} {c['title']}\n" for c in chapters)


def youtube_warning(chapters, duration):
    if not chapters:
        return None
    problems = []
    if int(chapters[0]["start"]) > 0:
        problems.append(f"the first chapter must start at 0:00 ({quoted([chapters[0]['title']])})")
    if len(chapters) < MIN_CHAPTERS:
        problems.append(f"there must be at least {MIN_CHAPTERS} chapters (this video has {len(chapters)})")
    ends = [c["start"] for c in chapters[1:]] + [duration]
    short = [c["title"] for c, end in zip(chapters, ends) if int(end) - int(c["start"]) < MIN_CHAPTER_SECONDS]
    if short:
        problems.append(f"each chapter must last at least {MIN_CHAPTER_SECONDS} s ({quoted(short)})")
    return f"chapters: YouTube will ignore them: {'; '.join(problems)}" if problems else None


def transcript_text(chapters, timeline):
    starts = [c["start"] for c in chapters]
    groups = [[c["title"]] for c in chapters] or [[]]
    for line in timeline:
        groups[max(sum(start <= line["start"] for start in starts) - 1, 0)].append(line["text"])
    return "\n\n".join(text for group in groups for text in group) + "\n"


def write_text_files(chapters, timeline, duration, chapters_path, transcript_path):
    written = [transcript_path]
    transcript_path.write_text(transcript_text(chapters, timeline))
    if chapters:
        chapters_path.write_text(chapters_text(chapters))
        written.insert(0, chapters_path)
    else:
        chapters_path.unlink(missing_ok=True)
    warning = youtube_warning(chapters, duration)
    if warning:
        print(warning, file=sys.stderr)
    return written


def publish_voiceover(script, out_dir, duration):
    timeline = json.loads((out_dir / "timeline.json").read_text())
    chapters = script_chapters(parse_script(script), timeline)
    return write_text_files(chapters, timeline, duration, out_dir / "chapters.txt", out_dir / "transcript.txt")


def video_duration(mp4):
    command = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(mp4)]
    return float(subprocess.run(command, check=True, capture_output=True, text=True).stdout)


def read_json(path):
    if not path.exists():
        raise FileNotFoundError(f"{path.parent.name}/{path.name} is missing from the working files")
    return json.loads(path.read_text())


def publish_video(work, mp4):
    mp4 = Path(mp4)
    if (work / "package.json").exists():
        timeline = read_json(work / "public" / "timeline.json")
        chapters = script_chapters(parse_script(work / "script.md"), timeline)
    else:
        timeline = read_json(work / "timeline.json")
        chapters = from_zero(read_json(work / "chapters.json"))
    written = write_text_files(
        chapters, timeline, video_duration(mp4), mp4.with_suffix(".chapters.txt"), mp4.with_suffix(".transcript.txt")
    )
    subtitles = mp4.with_suffix(".srt")
    subtitles.write_text(srt_text(timeline))
    return [*written, subtitles]
