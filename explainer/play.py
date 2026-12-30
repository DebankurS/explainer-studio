import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from os import fsencode, fstat
from pathlib import Path
from urllib.parse import quote

from explainer import config
from explainer.formats import SIZES, output_name
from explainer.result import Failed, Result, stopped

HOST = "127.0.0.1"
PAGE = Path(__file__).with_name("player.html")
VOICEOVER = "voiceover.wav"
TYPES = {".mp4": "video/mp4", ".wav": "audio/wav"}
QUALITY_NAMES = {"1080": "1080p", "4k": "4K"}
VERSIONS = {output_name("", *size): f"{size[0].capitalize()} {QUALITY_NAMES[size[1]]}" for size in SIZES}
BYTES = re.compile(r"bytes=(\d{0,100})-(\d{0,100})", re.ASCII | re.IGNORECASE)
CHAPTER = re.compile(r"(?:(\d+):)?(\d+):(\d\d)\s+(.+)", re.ASCII)
SRT_TIMES = re.compile(r"\s*([\d:]+),(\d{3})\s*-->\s*([\d:]+),(\d{3})\s*", re.ASCII)
SAFETY = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; frame-ancestors 'none'",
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
    voiceover: bool = False
    versions: list = field(default_factory=list)


def counting_order(name):
    parts = re.split(r"([0-9]+)", name.casefold())
    return [int(part) if number % 2 else part for number, part in enumerate(parts)], name


def split_name(stem):
    suffix = max((suffix for suffix in VERSIONS if stem.endswith(suffix)), key=len)
    return stem.removesuffix(suffix), suffix


def quoted(name):
    return quote(fsencode(name))


def is_inside(path, folder):
    return path.is_file() and path.resolve().is_relative_to(folder.resolve())


def finished(folder):
    videos, voiceovers = {}, []
    for path in folder.iterdir() if folder.is_dir() else []:
        if path.name.startswith("."):
            continue
        sound = path / VOICEOVER
        if is_inside(sound, folder):
            version = Version("Voice-over", sound, path / "subtitles.srt", path / "chapters.txt")
            voiceovers.append(Entry(quoted(f"{path.name}/"), path.name, True, [version]))
        elif path.suffix == ".mp4" and is_inside(path, folder):
            name, suffix = split_name(path.stem)
            version = Version(VERSIONS[suffix], path, path.with_suffix(".srt"), path.with_suffix(".chapters.txt"))
            videos.setdefault(name, {})[suffix] = version
    entries = [
        Entry(quoted(name), name, False, [found[suffix] for suffix in VERSIONS if suffix in found]) for name, found in videos.items()
    ]
    return sorted([*entries, *voiceovers], key=lambda entry: (counting_order(entry.name), entry.voiceover))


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


def address_of(kind, path, folder):
    changed = path.stat().st_mtime_ns
    return f"/{kind}/{quoted(path.relative_to(folder).as_posix())}?changed={changed}"


def listing(folder):
    shown, files = [], {}

    def add(kind, path):
        address = address_of(kind, path, folder)
        files[address] = kind, path
        return address

    for entry in finished(folder):
        versions = []
        for version in entry.versions:
            try:
                versions.append(
                    {
                        "label": version.label,
                        "media": add("media", version.media),
                        "subtitles": add("subtitles", version.subtitles) if is_inside(version.subtitles, folder) else None,
                        "chapters": chapters_of(config.read_text(version.chapters)) if is_inside(version.chapters, folder) else [],
                    }
                )
            except FileNotFoundError:
                continue
        if versions:
            shown.append({"id": entry.id, "name": entry.name, "voiceover": entry.voiceover, "versions": versions})
    return shown, files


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
        shown, files = listing(self.server.folder)
        if self.path == "/list":
            return self.send(json.dumps(shown).encode(), "application/json")
        kind, path = files.get(self.path, (None, None))
        try:
            if kind == "media":
                return self.send_media(path)
            if kind == "subtitles":
                return self.send(webvtt(config.read_text(path)).encode(), "text/vtt")
        except FileNotFoundError:
            pass
        self.refuse(HTTPStatus.NOT_FOUND, "There is no such result. Reload the page.")

    do_HEAD = do_GET


class Player(ThreadingHTTPServer):
    def __init__(self, folder):
        super().__init__((HOST, 0), Handler)
        self.folder = folder

    @property
    def address(self):
        return f"http://{HOST}:{self.server_port}/"

    def handle_error(self, request, client_address):
        if not isinstance(sys.exception(), ConnectionError):
            super().handle_error(request, client_address)


def open_browser(address):
    code = "import sys, webbrowser; webbrowser.open(sys.argv[1])"
    subprocess.Popen([sys.executable, "-P", "-c", code, address], stdin=subprocess.DEVNULL, stdout=2, start_new_session=True)


def find_entry(name, folder):
    entries = finished(folder)
    if not entries:
        raise Failed("no_results", "There are no finished videos in output/ yet.", "make one: explainer finish <name>")
    if name is None:
        return None
    found = next((entry for entry in entries if entry.name == name), None)
    if found is None:
        unfinished = re.fullmatch(r"\w+", name) and (config.WORK / name).is_dir()
        fix = f"finish it first: explainer finish {name}" if unfinished else "see all of them: explainer play"
        raise Failed("no_such_video", f"There is no finished video called {name!r} in output/.", fix)
    return found


def play(name=None):
    try:
        entry = find_entry(name, config.OUTPUT)
    except Failed as error:
        return stopped("play", name, error)
    with Player(config.OUTPUT) as player:
        try:
            address = player.address + (f"#{entry.id}" if entry else "")
            print(f"The player is open at {address}\nPress Ctrl+C here to stop it.", flush=True)
            open_browser(address)
            player.serve_forever()
        except KeyboardInterrupt:
            print(flush=True)
    return Result(True, "play", name, message="The player is stopped.")
