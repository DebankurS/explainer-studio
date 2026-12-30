import json
import re
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass
from functools import lru_cache
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from os import fsencode, fstat
from pathlib import Path
from threading import Semaphore
from urllib.parse import quote

from explainer import config
from explainer.formats import SIZES, output_name
from explainer.result import Failed, Result, stopped
from explainer.results import VOICEOVER, folders_in, parts, playlists

HOST = "127.0.0.1"
PAGE = Path(__file__).with_name("player.html")
SPELLINGS = Path(__file__).with_name("pronunciations.json")
TYPES = {".mp4": "video/mp4", ".wav": "audio/wav"}
QUALITY_NAMES = {"1080": "1080p", "4k": "4K"}
VERSIONS = {output_name("", *size): f"{size[0].capitalize()} {QUALITY_NAMES[size[1]]}" for size in SIZES}
BYTES = re.compile(r"bytes=(\d{0,100})-(\d{0,100})", re.ASCII | re.IGNORECASE)
CHAPTER = re.compile(r"(?:(\d+):)?(\d+):(\d\d)\s+(.+)", re.ASCII)
NUMBERED = re.compile(r"(\D*)\d+[ _.-]+(?=.)", re.ASCII)
PART_NUMBER = re.compile(r"\d+[ _.-]+(?=.)", re.ASCII)
PICTURE_PLACES = (0.3, 0.5, 0.7)
DRAWING = Semaphore(3)
SRT_TIMES = re.compile(r"\s*([\d:]+),(\d{3})\s*-->\s*([\d:]+),(\d{3})\s*", re.ASCII)
SAFETY = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'",
    "Cross-Origin-Resource-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
}


@dataclass(frozen=True)
class Version:
    label: str
    media: Path
    subtitles: Path
    chapters: Path


@dataclass
class Entry:
    id: str
    name: str
    voiceover: bool
    versions: list
    part: str | None = None
    title: str = ""


@dataclass
class Group:
    id: str
    name: str | None
    entries: list
    parts: dict


def counting_order(name):
    parts = re.split(r"([0-9]+)", name.casefold())
    return [int(part) if number % 2 else part for number, part in enumerate(parts)], name


@lru_cache
def spellings():
    return {name.casefold(): name for name in json.loads(SPELLINGS.read_text(encoding="utf-8"))}


def spelled(word):
    known = spellings()
    if word.endswith("s") and word not in known and word[:-1] in known:
        return f"{known[word[:-1]]}s"
    return known.get(word, word)


def title_of(name):
    words = [spelled(word) for word in name.replace("_", " ").split()]
    if words and words[0].islower():
        words[0] = words[0][0].upper() + words[0][1:]
    return " ".join(words)


def set_titles(entries, numbered):
    series = Counter(match[1] for entry in entries if (match := NUMBERED.match(entry.name)))
    for entry in entries:
        match = NUMBERED.match(entry.name) if numbered else None
        entry.title = title_of(entry.name[match.end() :] if match and series[match[1]] > 1 else entry.name)


def split_name(stem):
    suffix = max((suffix for suffix in VERSIONS if stem.endswith(suffix)), key=len)
    return stem.removesuffix(suffix), suffix


def quoted(name):
    return quote(fsencode(name))


def is_inside(path, output):
    return path.is_file() and path.resolve().is_relative_to(output.resolve())


def id_of(path, output):
    return quoted(path.relative_to(output).as_posix())


def entries_in(folder, output):
    videos, voiceovers = {}, []
    for path in folder.iterdir() if folder.is_dir() else []:
        if path.name.startswith("."):
            continue
        sound = path / VOICEOVER
        if is_inside(sound, output):
            version = Version("Voice-over", sound, path / "subtitles.srt", path / "chapters.txt")
            voiceovers.append(Entry(f"{id_of(path, output)}/", path.name, True, [version]))
        elif path.suffix == ".mp4" and is_inside(path, output):
            name, suffix = split_name(path.stem)
            version = Version(VERSIONS[suffix], path, path.with_suffix(".srt"), path.with_suffix(".chapters.txt"))
            videos.setdefault(name, {})[suffix] = version
    entries = [
        Entry(id_of(folder / name, output), name, False, [found[suffix] for suffix in VERSIONS if suffix in found])
        for name, found in videos.items()
    ]
    return sorted([*entries, *voiceovers], key=lambda entry: (counting_order(entry.name), entry.voiceover))


def in_order(folders):
    return sorted(folders, key=lambda folder: counting_order(folder.name))


def playlist_in(folder, output):
    entries, titles = entries_in(folder, output), {}
    for part in in_order(parts(folder)):
        inside = entries_in(part, output)
        for entry in inside:
            entry.part = f"{id_of(part, output)}/"
        if inside:
            entries += inside
            titles[f"{id_of(part, output)}/"] = part.name
    set_titles(entries, numbered=True)
    return Group(f"{id_of(folder, output)}/", folder.name, entries, titles)


def changed(entry):
    with suppress(FileNotFoundError):
        return max(version.media.stat().st_mtime for version in entry.versions)
    return 0


def finished(output):
    loose = Group("", None, sorted(entries_in(output, output), key=changed, reverse=True), {})
    set_titles(loose.entries, numbered=False)
    groups = [playlist_in(folder, output) for folder in in_order(playlists(output))]
    return [group for group in [*groups, loose] if group.entries]


def skipped_folders(output):
    known = folders_in(output)
    deeper = [
        path for folder in known for path in folder.iterdir() if path.is_dir() and not path.name.startswith(".") and path not in known
    ]
    paths = [path.relative_to(output).as_posix() for path in deeper if not is_inside(path / VOICEOVER, output)]
    return sorted(paths, key=counting_order)


def tool_output(*command):
    try:
        return subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=30, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return b""


@lru_cache(maxsize=4096)
def seconds_of(path, changed):
    found = tool_output("ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path))
    try:
        return float(found)
    except ValueError:
        return None


@lru_cache(maxsize=1024)
def picture_of(path, changed):
    seconds = seconds_of(path, changed) or 0
    with DRAWING:
        pictures = [
            tool_output(
                *("ffmpeg", "-v", "error", "-threads", "2", "-ss", f"{seconds * place:.2f}", "-i", str(path)),
                *("-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "4", "-f", "mjpeg", "-"),
            )
            for place in PICTURE_PLACES
        ]
    return max(pictures, key=len)


def chapters_of(text):
    found = [CHAPTER.fullmatch(line.strip()) for line in text.splitlines()]
    return [
        {"start": int(match[1] or 0) * 3600 + int(match[2]) * 60 + int(match[3]), "time": match[0].split()[0], "title": match[4]}
        for match in found
        if match
    ]


def webvtt(srt):
    lines = []
    for line in srt.splitlines():
        times = SRT_TIMES.fullmatch(line)
        if times:
            lines.append(f"{times[1]}.{times[2]} --> {times[3]}.{times[4]}")
        else:
            lines.append(line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
    return "\n".join(["WEBVTT", "", *lines, ""])


def address_of(kind, path, output):
    return f"/{kind}/{id_of(path, output)}?changed={path.stat().st_mtime_ns}"


def listing(output):
    files = {}

    def add(kind, path):
        address = address_of(kind, path, output)
        files[address] = kind, path
        return address

    def shown_version(version):
        return {
            "label": version.label,
            "media": add("media", version.media),
            "seconds": seconds_of(version.media, version.media.stat().st_mtime_ns),
            "picture": add("picture", version.media) if version.media.suffix == ".mp4" else None,
            "subtitles": add("subtitles", version.subtitles) if is_inside(version.subtitles, output) else None,
            "chapters": chapters_of(config.read_text(version.chapters)) if is_inside(version.chapters, output) else [],
        }

    def shown_entry(entry):
        versions = []
        for version in entry.versions:
            with suppress(FileNotFoundError):
                versions.append(shown_version(version))
        shown = {"id": entry.id, "name": entry.name, "title": entry.title, "part": entry.part}
        return {**shown, "voiceover": entry.voiceover, "versions": versions}

    groups = []
    with ThreadPoolExecutor(8) as pool:
        for group in finished(output):
            entries = [entry for entry in pool.map(shown_entry, group.entries) if entry["versions"]]
            if entries:
                titles = [
                    {"id": part, "title": title_of(PART_NUMBER.sub("", name, count=1) if PART_NUMBER.match(name) else name)}
                    for part, name in group.parts.items()
                ]
                title = title_of(group.name) if group.name else None
                groups.append({"id": group.id, "name": group.name, "title": title, "parts": titles, "entries": entries})
    return {"groups": groups, "skipped": skipped_folders(output)}, files


def byte_range(header, size):
    match = BYTES.fullmatch((header or "").strip())
    if not match or not (match[1] or match[2]):
        return None
    if not match[1]:
        start, end = max(size - int(match[2]), 0), size - 1
    else:
        start, end = int(match[1]), min(int(match[2] or size), size - 1)
        if match[2] and int(match[2]) < start:
            return None
    return range(start, end + 1)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def answer(self, status, kind, length, **headers):
        self.send_response(status)
        shown = {"Content-Type": kind, "Content-Length": length, **SAFETY, **headers}
        for name, value in shown.items():
            self.send_header(name.replace("_", "-"), str(value))
        self.end_headers()

    def send(self, data, kind, status=HTTPStatus.OK):
        self.answer(status, f"{kind}; charset=utf-8", len(data))
        if self.command != "HEAD":
            self.wfile.write(data)

    def send_picture(self, data):
        self.answer(HTTPStatus.OK, "image/jpeg", len(data))
        if self.command != "HEAD":
            self.wfile.write(data)

    def refuse(self, status, message):
        self.send(f"{message}\n".encode(), "text/plain", status)

    def send_media(self, path):
        with path.open("rb") as file:
            size = fstat(file.fileno()).st_size
            part = byte_range(self.headers.get("Range"), size) if self.command == "GET" else None
            kind = TYPES[path.suffix]
            if part is not None and not part:
                return self.answer(HTTPStatus.RANGE_NOT_SATISFIABLE, kind, 0, Content_Range=f"bytes */{size}")
            if part is None:
                part = range(size)
                self.answer(HTTPStatus.OK, kind, size, Accept_Ranges="bytes")
            else:
                shown = f"bytes {part[0]}-{part[-1]}/{size}"
                self.answer(HTTPStatus.PARTIAL_CONTENT, kind, len(part), Accept_Ranges="bytes", Content_Range=shown)
            if part and self.command == "GET" and self.connection.sendfile(file, part.start, len(part)) != len(part):
                self.close_connection = True

    def do_GET(self):
        if self.headers.get_all("Host") not in ([f"{name}:{self.server.server_port}"] for name in (HOST, "localhost")):
            return self.refuse(HTTPStatus.FORBIDDEN, "This player only answers on this computer.")
        if self.path == "/":
            return self.send(PAGE.read_bytes(), "text/html")
        shown, files = listing(self.server.output)
        if self.path == "/list":
            return self.send(json.dumps(shown).encode(), "application/json")
        kind, path = files.get(self.path, (None, None))
        try:
            if kind == "media":
                return self.send_media(path)
            if kind == "subtitles":
                return self.send(webvtt(config.read_text(path)).encode(), "text/vtt")
            if kind == "picture" and (picture := picture_of(path, path.stat().st_mtime_ns)):
                return self.send_picture(picture)
        except FileNotFoundError:
            pass
        self.refuse(HTTPStatus.NOT_FOUND, "There is no such result. Reload the page.")

    do_HEAD = do_GET


class Player(ThreadingHTTPServer):
    def __init__(self, output):
        super().__init__((HOST, 0), Handler)
        self.output = output

    @property
    def address(self):
        return f"http://{HOST}:{self.server_port}/"

    def handle_error(self, request, client_address):
        if not isinstance(sys.exception(), ConnectionError):
            super().handle_error(request, client_address)


def open_browser(address):
    code = "import sys, webbrowser; webbrowser.open(sys.argv[1])"
    subprocess.Popen([sys.executable, "-P", "-c", code, address], stdin=subprocess.DEVNULL, stdout=2, start_new_session=True)


def find_result(name, output):
    groups = finished(output)
    if not groups:
        raise Failed("no_results", "There are no finished videos in output/ yet.", "make one: explainer finish <name>")
    if name is None:
        return ""
    entries = [entry for group in sorted(groups, key=lambda group: group.name is not None) for entry in group.entries]
    named = [(one.name, one.id) for one in [*entries, *groups]]
    named += [(f"{group.name}/{part}", place) for group in groups for place, part in group.parts.items()]
    found = [place for one, place in named if one == name.removesuffix("/")]
    if name.endswith("/"):
        found = [one for one in found if one.endswith("/")]
    if not found:
        unfinished = re.fullmatch(r"\w+", name) and (config.WORK / name).is_dir()
        fix = f"finish it first: explainer finish {name}" if unfinished else "see all of them: explainer play"
        raise Failed("no_such_video", f"There is no finished video or playlist called {name!r} in output/.", fix)
    return found[0]


def play(name=None):
    try:
        found = find_result(name, config.OUTPUT)
    except Failed as error:
        return stopped("play", name, error)
    with Player(config.OUTPUT) as player:
        try:
            address = player.address + (f"#{found}" if found else "")
            print(f"The player is open at {address}\nPress Ctrl+C here to stop it.", flush=True)
            open_browser(address)
            player.serve_forever()
        except KeyboardInterrupt:
            print(flush=True)
    return Result(True, "play", name, message="The player is stopped.")
