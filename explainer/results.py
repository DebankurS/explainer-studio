import shlex
from contextlib import suppress
from pathlib import Path

from explainer import config
from explainer.formats import SIZES, output_name
from explainer.result import Failed, Result, counted, stopped

VOICEOVER = "voiceover.wav"
OUT = "output"
SUFFIXES = [output_name("", *size) for size in SIZES]
BESIDE_VOICEOVER = {"timeline.json", "subtitles.srt", "captions.json", "chapters.txt", "transcript.txt"}
TEXT_FILES = (".chapters.txt", ".transcript.txt", ".srt")


def is_video_name(video):
    return video not in ("", ".", "..") and not set(video) & set("/\\")


def is_voiceover(folder):
    return (folder / VOICEOVER).is_file()


def is_link(path):
    return path.is_symlink() or path.is_junction()


def is_unfinished_voiceover(folder):
    return folder.is_dir() and not is_link(folder) and {path.name for path in folder.iterdir()} <= BESIDE_VOICEOVER


def shown(path, output):
    return Path(OUT, path.relative_to(output)).as_posix()


def playlists(output):
    folders = sorted(output.iterdir()) if output.is_dir() else []
    return [path for path in folders if path.is_dir() and not path.name.startswith(".") and not is_link(path) and not is_voiceover(path)]


def parts(playlist):
    return playlists(playlist)


def folders_in(output):
    return [folder for playlist in playlists(output) for folder in (playlist, *parts(playlist))]


def places(video, output):
    def is_here(folder):
        return is_voiceover(folder / video) or any((folder / f"{video}{suffix}.mp4").is_file() for suffix in SUFFIXES)

    return [folder for folder in [output, *folders_in(output)] if is_here(folder)]


def place_of(video, output):
    found = places(video, output)
    if len(found) > 1:
        listed = " and ".join(shown(folder, output) for folder in found)
        fix = "keep one of them: rename or remove the files of the other, then run the command again"
        raise Failed("two_places", f"{video} is in two places: {listed}. Nothing was done.", fix)
    return found[0] if found else None


def place_for(video, style, output):
    place = place_of(video, output) or output
    if style == "voiceover":
        for folder in (output / video, place / video):
            if folder.exists() and not is_voiceover(folder) and not is_unfinished_voiceover(folder):
                message = (
                    f"{shown(folder, output)} already exists and isn't a voice-over, so {video} can't be written there. Nothing was done."
                )
                raise Failed("name_taken", message, "rename or remove that folder, then run the command again")
    return place


def names_of(video):
    return [f"{video}{suffix}{end}" for suffix in SUFFIXES for end in (*TEXT_FILES, ".mp4")]


def folder_called(name, output):
    asked, name = name, name.removesuffix("/")
    if name == OUT:
        return output
    names = name.removeprefix(f"{OUT}/").split("/")
    if len(names) > 2 or not all(is_video_name(one) and not one.startswith(".") for one in names):
        message = f"{asked!r} can't be a folder: name a playlist, or a playlist and one part of it, without a dot in front."
        raise Failed("bad_folder", f"{message} Nothing was moved.", "choose a name such as inference or inference/1_basics")
    folder = output
    for one in names:
        folder = folder / one
        if any(is_voiceover(place / one) for place in [output, *folders_in(output)]):
            raise Failed(
                "name_taken", f"{one} is a voice-over, so a folder can't have that name. Nothing was moved.", "choose another name"
            )
        if is_link(folder) or (folder.exists() and not folder.is_dir()):
            raise Failed("bad_folder", f"{shown(folder, output)} isn't a folder of its own. Nothing was moved.", "choose another name")
    return folder


def remove_empty(folder, output):
    with suppress(OSError):
        while folder != output:
            folder.rmdir()
            folder = folder.parent


def moves_of(video, folder, output):
    place = place_of(video, output) if is_video_name(video) else None
    whole = next((video.removesuffix(end) for end in reversed(SUFFIXES) if end and video.endswith(end)), None)
    if place is None or whole:
        fix = f"use its name, without the shape or size: {whole}" if whole else "check the spelling, and look in output/"
        raise Failed("no_such_video", f"There is no finished video called {video!r} in output/. Nothing was moved.", fix)
    if place == folder:
        return []
    names = [name for name in names_of(video) if (place / name).is_file()]
    wanted = names_of(video) if any(name.endswith(".mp4") for name in names) else names
    if is_voiceover(place / video):
        place_for(video, "voiceover", output)
        names, wanted = [*names, video], [*wanted, video]
    taken = [folder / name for name in wanted if (folder / name).exists() or is_link(folder / name)]
    if taken:
        problems = [{"exists": shown(path, output)} for path in taken]
        message = f"{shown(folder, output)} already has files with the name of {video}. Nothing was moved."
        raise Failed("already_exists", message, "rename or remove them, then run the command again", problems)
    return [(place / name, folder / name) for name in names]


def move_all(moves, folder):
    created, done = [path for path in (folder, folder.parent) if not path.exists()], []
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for source, target in moves:
            source.rename(target)
            done.append((source, target))
    except BaseException as error:
        stuck = []
        for source, target in reversed(done):
            try:
                target.rename(source)
            except OSError:
                stuck.append({"file": str(target)})
        if stuck:
            message = f"The files couldn't be moved ({error}), and some couldn't be put back."
            raise Failed("partly_moved", message, "move the files below back by hand", stuck) from error
        for path in created:
            with suppress(OSError):
                path.rmdir()
        raise


def move(videos, to):
    videos, output = list(dict.fromkeys(videos)), config.OUTPUT
    one = videos[0] if len(videos) == 1 else None
    try:
        folder = folder_called(to, output)
        found = {video: moves_of(video, folder, output) for video in videos}
        moves = [pair for pairs in found.values() for pair in pairs]
        if moves:
            move_all(moves, folder)
    except Failed as error:
        return stopped("move", one, error)
    except OSError as error:
        return stopped("move", one, Failed("not_moved", f"The files couldn't be moved: {error}. Everything is where it was."))
    for place in {source.parent for source, _ in moves}:
        remove_empty(place, output)
    moved, stayed = [video for video in videos if found[video]], [video for video in videos if not found[video]]
    where, watch = f"{shown(folder, output)}/", shlex.quote(videos[0] if folder == output else f"{folder.relative_to(output).as_posix()}/")
    said = [f"Moved {', '.join(moved)} to {where} ({counted(len(moves), 'item')})."] if moved else []
    said += [f"{', '.join(stayed)} {'is' if len(stayed) == 1 else 'are'} already in {where}."] if stayed else []
    return Result(True, "move", one, message="\n".join(said), files=[str(target) for _, target in moves], next=f"explainer play {watch}")
