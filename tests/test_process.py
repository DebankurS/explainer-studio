import csv
import json
import os
import shutil
import sys
from pathlib import Path
from unittest import mock

import numpy as np
import pytest
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "voice_kit"))

import clip_store  # noqa: E402
import cut_clips  # noqa: E402
import denoiser  # noqa: E402
import process  # noqa: E402

REAL_RUN = denoiser.subprocess.run
SR = 8000
WORDS = "red green blue pink gold grey plum teal one two three four".split()
SLURRED = {"red": "bread", "pink": "drink"}
SPOKEN = [*WORDS, *(f"{w}." for w in WORDS), *(f"{w}~" for w in SLURRED)]


def recording(path, text):
    parts = [np.zeros(SR)]
    for word in text.split():
        parts += [np.full(int(0.4 * SR), (SPOKEN.index(word) + 1) / 100), np.zeros(int(0.2 * SR))]
        if word.endswith((".", "~")):
            parts.append(np.zeros(SR))
    sf.write(path, np.concatenate([*parts, np.zeros(SR)]), SR, subtype="PCM_24")


def heard_in(path):
    audio, sr = sf.read(path)
    is_clip = path.parent.name in (".takes", "clips")
    edges = np.flatnonzero(np.diff(np.concatenate([[0], audio > 0.005, [0]])))
    tokens = []
    for start, end in zip(edges[::2], edges[1::2]):
        word = SPOKEN[round(audio[start] * 100) - 1]
        if word.endswith("~"):
            word = SLURRED[word[:-1]] if is_clip else word[:-1]
        tokens.append({"text": f" {word}", "t_dtw": int(end / sr * 100)})
    return {"transcription": [{"text": "".join(t["text"] for t in tokens), "tokens": tokens}]}


class Kit:
    def __init__(self, root, monkeypatch):
        self.root, self.whisper, self.denoised = root, [], []
        for module, name in ((process, "sessions"), (clip_store, "cleaned"), (clip_store, "clips")):
            (root / name).mkdir()
            monkeypatch.setattr(module, name.upper(), root / name)
        self.source = root / "source.py"
        self.source.write_text("1")
        monkeypatch.setattr(process, "SOURCES", [self.source])
        monkeypatch.setattr(cut_clips, "run_whisper", self.run_whisper)
        monkeypatch.setattr(denoiser.subprocess, "run", self.run_tool)

    def run_whisper(self, wavs):
        if wavs:
            self.whisper.append([f"{w.parent.name}/{w.name}" for w in wavs])
        return [heard_in(w) for w in wavs]

    def run_tool(self, cmd, **_):
        if cmd[0] == "ffmpeg":
            shutil.copyfile(cmd[cmd.index("-i") + 1], cmd[-1])
            return
        out = Path(cmd[cmd.index("-o") + 1])
        out.mkdir()
        shutil.copyfile(cmd[-1], out / Path(cmd[-1]).name)
        self.denoised.append(Path(cmd[-1]).name)

    def session(self, name, sentences=(), part=None, **free):
        folder = self.root / "sessions" / name
        folder.mkdir(exist_ok=True)
        lines = [f"{i}. {text}" for i, text in enumerate(sentences, 1)]
        (folder / "script.md").write_text("\n".join(["## Part 1", *lines]))
        if part:
            recording(folder / "part1.wav", part)
        for stem, text in free.items():
            recording(folder / f"{stem}.wav", text)
        return folder

    def run(self, *args):
        self.whisper, self.denoised = [], []
        process.main(list(args))
        return self.rows()

    def rows(self):
        with open(self.root / "clips" / "manifest.csv") as f:
            return list(csv.DictReader(f))

    def manifest(self):
        return (self.root / "clips" / "manifest.csv").read_bytes()

    def clips(self):
        return {p.name for p in (self.root / "clips").iterdir()} - {"manifest.csv"}

    def cache(self, name):
        return self.root / "cleaned" / name / "rows.json"

    def heard(self, name):
        return heard_in(self.root / "clips" / name)["transcription"][0]["text"].split()


@pytest.fixture
def kit(tmp_path, monkeypatch):
    return Kit(tmp_path, monkeypatch)


def statuses(rows):
    return [(r["id"], r["status"], r["takes"], r["file"]) for r in rows]


def test_rows_keep_script_then_free_talk_order_and_columns(kit):
    kit.session(
        "02_a",
        ["red green blue", "gold grey plum teal", "one two three"],
        "red green blue. one two three.",
        freetalk_x="gold grey plum teal.",
    )
    rows = kit.run()
    assert list(rows[0]) == clip_store.COLUMNS
    assert statuses(rows) == [
        ("02_s01", "OK", "1", "02_s01.wav"),
        ("02_s02", "MISSING", "0", ""),
        ("02_s03", "OK", "1", "02_s03.wav"),
        ("02_fx01", "FREE", "1", "02_fx01.wav"),
    ]
    assert kit.clips() == {"02_s01.wav", "02_s03.wav", "02_fx01.wav"}
    assert [len(call) for call in kit.whisper] == [2, 3]


def test_unchanged_session_is_not_processed_again(kit, capsys):
    kit.session("02_a", ["red green blue", "gold grey plum teal"], "red green blue.")
    kit.run()
    before, first = kit.manifest(), capsys.readouterr().out
    kit.run()
    assert kit.manifest() == before
    assert kit.whisper == [] and kit.denoised == []
    assert capsys.readouterr().out == "02_a: unchanged, 1 clip reused (fresh=1 rebuilds it)\n" + first


@pytest.mark.parametrize(("part", "count"), [("red green blue. one two three.", 2), ("pink grey gold.", 0)])
def test_reused_message_counts_clips_not_sentences(kit, capsys, part, count):
    kit.session("02_a", ["red green blue", "one two three", "gold grey plum teal"], part)
    kit.run()
    before, first = kit.manifest(), capsys.readouterr().out
    kit.run()
    assert len(kit.clips()) == count
    assert kit.manifest() == before
    assert capsys.readouterr().out == f"02_a: unchanged, {count} clips reused (fresh=1 rebuilds them)\n" + first


@pytest.mark.parametrize(
    ("second", "part", "free", "expected", "counts"),
    [
        ("one two three", "red green blue.", {}, ["OK", "MISSING"], "1 of 1"),
        ("one two three", "pink grey gold.", {}, ["MISSING", "MISSING"], "0 of 0"),
        ("pink grey gold", "red green blue. pink~ grey gold.", {}, ["OK", "CHECK"], "1 of 2"),
        ("one two three", "red green blue.", {"freetalk_x": "gold grey plum teal."}, ["OK", "MISSING", "FREE"], "2 of 2"),
    ],
)
def test_last_line_counts_clips_not_sentences(kit, capsys, second, part, free, expected, counts):
    kit.session("02_a", ["red green blue", second], part, **free)
    assert [r["status"] for r in kit.run()] == expected
    *listed, last = capsys.readouterr().out.splitlines()
    assert last.startswith(f"{counts} clips verified for training, ")
    assert sum(" MISSING " in line for line in listed) == expected.count("MISSING")


def test_last_line_counts_a_boomy_clip_in_the_total(kit, capsys, monkeypatch):
    monkeypatch.setattr(cut_clips, "TONE_ENFORCED", True)
    monkeypatch.setattr(cut_clips, "measure_tone", lambda *_: {"tone": "block", "tone_db": 9.0})
    kit.session("02_a", ["red green blue", "one two three"], "red green blue.")
    assert [r["status"] for r in kit.run()] == ["TONE", "MISSING"]
    assert capsys.readouterr().out.splitlines()[-1].startswith("0 of 1 clips verified for training, ")


def test_unchanged_recording_with_an_upper_case_name_is_not_processed_again(kit):
    folder = kit.session("02_a", ["red green blue"], "red green blue.")
    (folder / "part1.wav").rename(folder / "part1.WAV")
    if not (folder / "part1.wav").exists():
        pytest.skip("file names are case-sensitive here")
    before = kit.run()
    assert [r["status"] for r in before] == ["OK"]
    assert kit.run() == before
    assert kit.whisper == [] and kit.denoised == []


def test_only_an_added_session_is_processed(kit):
    kit.session("02_a", ["red green blue"], "red green blue.")
    first = kit.run()
    kit.session("03_b", ["one two three"], "one two three.")
    rows = kit.run()
    assert rows[:1] == first
    assert [r["id"] for r in rows] == ["02_s01", "03_s01"]
    assert kit.denoised == ["part1.wav"]
    assert kit.whisper == [["03_b/part1.wav"], [".takes/0000_0.wav"]]


def test_failed_takes_are_retried_in_one_call_per_round(kit):
    part = "red green blue. red~ green blue. pink grey gold. pink~ grey gold. one two three."
    kit.session("02_a", ["red green blue", "pink grey gold", "one two three"], part)
    rows = kit.run()
    assert statuses(rows) == [
        ("02_s01", "OK", "2", "02_s01.wav"),
        ("02_s02", "OK", "2", "02_s02.wav"),
        ("02_s03", "OK", "1", "02_s03.wav"),
    ]
    assert kit.whisper[1:] == [[".takes/0000_0.wav", ".takes/0001_0.wav", ".takes/0002_0.wav"], [".takes/0000_1.wav", ".takes/0001_1.wav"]]
    assert kit.heard("02_s01.wav") == ["red", "green", "blue."]
    assert not (kit.root / "cleaned" / "02_a" / ".takes").exists()


def test_last_take_is_kept_when_none_matches(kit):
    kit.session("02_a", ["red green blue"], "red~ green blue. red~ green blue.")
    rows = kit.run()
    assert statuses(rows) == [("02_s01", "CHECK", "2", "02_s01.wav")]
    assert rows[0]["heard"] == "bread green blue."
    assert len(kit.whisper) == 3


def test_fresh_rebuilds_every_session_without_denoising(kit):
    kit.session("02_a", ["red green blue"], "red green blue.")
    kit.run()
    before = kit.manifest()
    kit.run("--fresh")
    assert len(kit.whisper) == 2 and kit.denoised == []
    assert kit.manifest() == before


def change_script(kit, folder):
    (folder / "script.md").write_text("## Part 1\n1. red green blue\n2. one two three")


def change_recording(kit, folder):
    recording(folder / "part1.wav", "red green blue. one two three.")


def change_code(kit, folder):
    kit.source.write_text("2")


def delete_clip(kit, folder):
    (kit.root / "clips" / "02_s01.wav").unlink()


def overwrite_clip(kit, folder):
    recording(kit.root / "clips" / "02_s01.wav", "teal")


def delete_cleaned(kit, folder):
    (kit.root / "cleaned" / "02_a" / "part1.wav").unlink()


def corrupt_cache(kit, folder):
    kit.cache("02_a").write_text('{"key": {"code"')


def empty_cache(kit, folder):
    kit.cache("02_a").write_text("[]")


def cache_without_rows(kit, folder):
    data = json.loads(kit.cache("02_a").read_text())
    kit.cache("02_a").write_text(json.dumps(data | {"rows": [], "clips": data["clips"]}))


@pytest.mark.parametrize(
    "change",
    [
        change_script,
        change_recording,
        change_code,
        delete_clip,
        overwrite_clip,
        delete_cleaned,
        corrupt_cache,
        empty_cache,
        cache_without_rows,
    ],
)
def test_changes_rebuild_only_their_session(kit, change):
    folder = kit.session("02_a", ["red green blue"], "red green blue.")
    kit.session("03_b", ["one two three"], "one two three.")
    kit.run()
    change(kit, folder)
    rows = kit.run()
    assert kit.whisper[0] == ["02_a/part1.wav"]
    assert len(kit.whisper) == (4 if change is change_code else 2)
    assert rows[0]["status"] == "OK"
    assert kit.heard("02_s01.wav") == ["red", "green", "blue."]
    kit.run()
    assert kit.whisper == []


def test_a_new_pronunciation_rebuilds_only_the_sessions_that_use_the_name(kit, monkeypatch):
    kit.session("02_a", ["red green blue"], "red green blue.")
    kit.session("03_b", ["one two three"], "one two three.")
    kit.run()
    monkeypatch.setattr(process, "names_in", lambda text: {"green": "green"} if "green" in text else {})
    kit.run()
    assert kit.whisper[0] == ["02_a/part1.wav"] and len(kit.whisper) == 2


def test_other_whisper_model_rebuilds(kit, monkeypatch):
    kit.session("02_a", ["red green blue"], "red green blue.")
    kit.run()
    monkeypatch.setattr(process, "WHISPER_MODEL", Path("other.bin"))
    kit.run()
    assert len(kit.whisper) == 2


def keep_cache(kit, folder):
    pass


def delete_cache(kit, folder):
    kit.cache("02_a").unlink()


@pytest.mark.parametrize("change", [keep_cache, delete_cache, corrupt_cache])
def test_replaced_recording_with_an_older_time_is_denoised_again(kit, change):
    folder = kit.session("02_a", ["red green blue", "one two three"], "red green blue.")
    kit.run()
    change(kit, folder)
    recording(folder / "part1.wav", "one two three.")
    os.utime(folder / "part1.wav", (1, 1))
    rows = kit.run()
    assert [r["status"] for r in rows] == ["MISSING", "OK"]
    assert kit.denoised == ["part1.wav"]


def process_then_stop_on_a_new_take(kit, patch):
    folder = kit.session("02_a", ["red green blue", "one two three"], "red green blue.")
    kit.run()
    part = folder / "part1.wav"
    audio, info = part.read_bytes(), part.stat()
    recording(part, "one two three.")
    with patch, pytest.raises(KeyboardInterrupt):
        process.main([])
    assert heard_in(kit.root / "cleaned" / "02_a" / "part1.wav")["transcription"][0]["text"].split() == ["one", "two", "three."]
    part.write_bytes(audio)
    os.utime(part, ns=(info.st_atime_ns, info.st_mtime_ns))


@pytest.mark.parametrize("failing_call", [1, 2])
def test_recording_put_back_after_whisper_fails_is_denoised_again(kit, failing_call):
    calls = []

    def interrupted(wavs):
        calls.append(wavs)
        if len(calls) == failing_call:
            raise KeyboardInterrupt
        return kit.run_whisper(wavs)

    process_then_stop_on_a_new_take(kit, mock.patch.object(cut_clips, "run_whisper", interrupted))
    assert len(calls) == failing_call
    rows = kit.run()
    assert [r["status"] for r in rows] == ["OK", "MISSING"]
    assert kit.denoised == ["part1.wav"]


def test_recording_put_back_after_a_stop_before_the_record_is_denoised_again(kit):
    replace = os.replace

    def interrupted(src, dst):
        replace(src, dst)
        if Path(dst) == kit.root / "cleaned" / "02_a" / "part1.wav":
            raise KeyboardInterrupt

    process_then_stop_on_a_new_take(kit, mock.patch.object(clip_store.os, "replace", interrupted))
    rows = kit.run()
    assert [r["status"] for r in rows] == ["OK", "MISSING"]
    assert kit.denoised == ["part1.wav"]


def test_recording_replaced_while_denoising_is_denoised_again(kit):
    folder = kit.session("02_a", ["red green blue", "one two three"], "red green blue.")
    replace = os.replace

    def replaced(src, dst):
        replace(src, dst)
        if Path(dst) == kit.root / "cleaned" / "02_a" / "part1.wav":
            recording(folder / "part1.wav", "one two three.")

    with mock.patch.object(clip_store.os, "replace", replaced):
        kit.run()
    rows = kit.run()
    assert [r["status"] for r in rows] == ["MISSING", "OK"]
    assert kit.denoised == ["part1.wav"]


def test_recording_put_back_after_a_new_take_was_denoised_mid_run_is_denoised_again(kit):
    folder = kit.session("02_a", ["red green blue", "one two three"], "red green blue.")
    part = folder / "part1.wav"
    audio, info = part.read_bytes(), part.stat()
    session_key = process.session_key

    def replaced(*args):
        key = session_key(*args)
        recording(part, "one two three.")
        return key

    with mock.patch.object(process, "session_key", replaced):
        assert [r["status"] for r in kit.run()] == ["MISSING", "OK"]
    part.write_bytes(audio)
    os.utime(part, ns=(info.st_atime_ns, info.st_mtime_ns))
    rows = kit.run()
    assert [r["status"] for r in rows] == ["OK", "MISSING"]
    assert kit.denoised == ["part1.wav"]


@pytest.mark.parametrize(("change", "args"), [(delete_cache, []), (keep_cache, ["--fresh"])])
def test_unchanged_recording_is_not_denoised_when_its_session_is_rebuilt(kit, change, args):
    folder = kit.session("02_a", ["red green blue"], "red green blue.")
    before = kit.run()
    change(kit, folder)
    assert kit.run(*args) == before
    assert len(kit.whisper) == 2 and kit.denoised == []


@pytest.mark.parametrize("damage", [None, b"", b'{"recording": [', b"[]", b"{}", b"\xff\xfe"])
def test_missing_or_damaged_source_record_causes_one_denoise(kit, damage):
    kit.session("02_a", ["red green blue"], "red green blue.")
    before = kit.run()
    record = kit.root / "cleaned" / "02_a" / "part1.source.json"
    record.unlink()
    if damage is not None:
        record.write_bytes(damage)
    assert kit.run("--fresh") == before
    assert kit.denoised == ["part1.wav"]
    assert kit.run("--fresh") == before
    assert kit.denoised == []


@pytest.mark.parametrize("failing_call", [1, 2])
def test_interrupted_rebuild_leaves_the_old_clips_and_is_rebuilt_next_time(kit, monkeypatch, failing_call):
    folder = kit.session("02_a", ["red green blue"], "red green blue.")
    kit.run()
    before, clip = kit.manifest(), (kit.root / "clips" / "02_s01.wav").read_bytes()
    recording(folder / "part1.wav", "red green blue. red green blue.")
    calls = []

    def interrupted(wavs):
        calls.append(wavs)
        if len(calls) == failing_call:
            raise KeyboardInterrupt
        return kit.run_whisper(wavs)

    with monkeypatch.context() as m:
        m.setattr(cut_clips, "run_whisper", interrupted)
        with pytest.raises(KeyboardInterrupt):
            process.main([])
    assert kit.manifest() == before
    assert (kit.root / "clips" / "02_s01.wav").read_bytes() == clip
    assert kit.run()[0]["takes"] == "2"


def test_interruption_in_a_later_session_never_pairs_old_text_with_new_audio(kit, monkeypatch):
    first = kit.session("02_a", ["red green blue", "one two three"], "red green blue. one two three.")
    second = kit.session("03_b", ["gold grey plum"], "gold grey plum.")
    kit.run()
    (first / "script.md").write_text("## Part 1\n1. one two three\n2. red green blue")
    (second / "script.md").write_text("## Part 1\n2. gold grey plum")

    def interrupted(wavs):
        if any("03_b" in str(w) for w in wavs):
            raise KeyboardInterrupt
        return kit.run_whisper(wavs)

    with monkeypatch.context() as m:
        m.setattr(cut_clips, "run_whisper", interrupted)
        with pytest.raises(KeyboardInterrupt):
            process.main([])
    assert kit.heard("02_s01.wav") == ["one", "two", "three."]
    assert [(r["id"], r["text"]) for r in kit.rows()] == [
        ("02_s01", "one two three"),
        ("02_s02", "red green blue"),
        ("03_s01", "gold grey plum"),
    ]
    rows = kit.run()
    assert [(r["id"], r["text"]) for r in rows] == [("02_s01", "one two three"), ("02_s02", "red green blue"), ("03_s02", "gold grey plum")]


def stop_at(session):
    denoise = process.denoise

    def stopped(src, dst):
        if src.parent.name == session:
            raise SystemExit("stopped")
        denoise(src, dst)

    return mock.patch.object(process, "denoise", stopped)


def run_until(session, *args):
    with stop_at(session), pytest.raises(SystemExit):
        process.main(list(args))


def takes(rows):
    return [(r["id"], r["takes"]) for r in rows]


def three_sessions_with_new_takes(kit):
    texts = {"02_a": "red green blue", "03_b": "one two three", "04_c": "gold grey plum"}
    for name, text in texts.items():
        kit.session(name, [text, "teal pink"], f"{text}.", freetalk_x="gold grey plum teal.")
    before = kit.run()
    for name, text in texts.items():
        recording(kit.root / "sessions" / name / "part1.wav", f"{text}. {text}.")
    return before


def rows_after_the_first(before):
    return [("02_s01", "2"), ("02_s02", "0"), ("02_fx01", "1"), *takes(before)[3:]]


def test_stopped_run_keeps_the_rows_of_the_sessions_it_finished(kit):
    for name, text in (("02_a", "red green blue"), ("03_b", "one two three")):
        kit.session(name, [text], f"{text}.")
    kit.run()
    for name, text in (("02_a", "red green blue"), ("03_b", "one two three")):
        recording(kit.root / "sessions" / name / "part1.wav", f"{text}. {text}.")
    run_until("03_b")
    assert takes(kit.rows()) == [("02_s01", "2"), ("03_s01", "1")]


def test_stopped_run_keeps_the_rows_of_the_sessions_it_did_not_reach_in_order(kit):
    before = three_sessions_with_new_takes(kit)
    run_until("03_b")
    assert takes(kit.rows()) == rows_after_the_first(before)
    assert kit.rows()[3:] == before[3:]


@pytest.mark.parametrize("damage", [None, b"id,file\n\xff\xfe,x\n", b"", b"id,file,text\n04_s01,04_s01.wav,old\n"])
def test_stopped_run_without_a_usable_manifest_takes_the_other_rows_from_the_cache(kit, damage):
    before = three_sessions_with_new_takes(kit)
    (kit.root / "clips" / "manifest.csv").unlink()
    if damage is not None:
        (kit.root / "clips" / "manifest.csv").write_bytes(damage)
    run_until("03_b")
    assert takes(kit.rows()) == rows_after_the_first(before)
    assert kit.rows()[3:] == before[3:]


@pytest.mark.parametrize("damage", [None, b"id,file\n\xff\xfe,x\n"])
def test_run_stopped_in_its_first_session_rebuilds_a_lost_manifest_from_the_cache(kit, damage):
    before = three_sessions_with_new_takes(kit)
    (kit.root / "clips" / "manifest.csv").unlink()
    if damage is not None:
        (kit.root / "clips" / "manifest.csv").write_bytes(damage)
    run_until("02_a")
    assert kit.rows() == before
    aside = kit.root / "clips" / "manifest.unreadable.csv"
    assert damage is None or aside.read_bytes() == damage


def test_cached_rows_are_left_out_when_one_of_their_clips_changed(kit):
    three_sessions_with_new_takes(kit)
    (kit.root / "clips" / "manifest.csv").unlink()
    recording(kit.root / "clips" / "04_s01.wav", "teal")
    run_until("03_b")
    assert [r["id"] for r in kit.rows()] == ["02_s01", "02_s02", "02_fx01", "03_s01", "03_s02", "03_fx01"]


def test_stopped_run_adds_the_rows_of_an_unchanged_session_missing_from_the_manifest(kit):
    kit.session("02_a", ["red green blue"], "red green blue.")
    folder = kit.session("03_b", ["one two three"], "one two three.")
    before = kit.run()
    process.write_manifest(before[1:])
    recording(folder / "part1.wav", "one two three. one two three.")
    run_until("03_b")
    assert kit.rows() == before


@pytest.mark.parametrize("lost", [False, True])
def test_stop_while_clips_are_replaced_leaves_no_row_for_another_take(kit, monkeypatch, lost):
    before = three_sessions_with_new_takes(kit)
    if lost:
        (kit.root / "clips" / "manifest.csv").unlink()
    move = clip_store.shutil.move

    def interrupted(src, dst):
        move(src, dst)
        if Path(dst).name == "03_s01.wav":
            raise KeyboardInterrupt

    with monkeypatch.context() as m:
        m.setattr(clip_store.shutil, "move", interrupted)
        with pytest.raises(KeyboardInterrupt):
            process.main([])
    assert takes(kit.rows()) == [*rows_after_the_first(before)[:3], ("03_s02", "0"), *takes(before)[6:]]


def test_stopped_run_never_pairs_rows_with_the_clips_of_a_session_sharing_the_number(kit):
    kit.session("02_a", ["red green blue"], "red green blue.")
    kit.session("02_b", ["one two three"], "one two three.")
    kit.session("03_c", ["gold grey plum"], "gold grey plum.")
    run_until("03_c")
    assert [(r["session"], r["text"]) for r in kit.rows()] == [("02_b", "one two three")]
    assert kit.heard("02_s01.wav") == ["one", "two", "three."]


def test_manifest_from_before_the_tone_columns_survives_an_interruption(kit, monkeypatch):
    kit.session("02_a", ["red green blue"], "red green blue.")
    (kit.root / "clips" / "manifest.csv").write_text("id,file,text\n02_s01,02_s01.wav,old\n09_s01,09_s01.wav,other\n")
    with monkeypatch.context() as m:
        m.setattr(clip_store.shutil, "move", lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
        with pytest.raises(KeyboardInterrupt):
            process.main([])
    assert kit.rows() == [{"id": "09_s01", "file": "09_s01.wav", "text": "other"}]


@pytest.mark.parametrize(
    "damage", [b"id,file,text\n02_s01,02_s01.wav,a,extra,cells\n09_s01,09_s01.wav,b,extra\n", b"id,file\n\xff\xfe,x\n", b""]
)
def test_a_damaged_manifest_is_replaced(kit, damage):
    kit.session("02_a", ["red green blue"], "red green blue.")
    expected = kit.run()
    (kit.root / "clips" / "manifest.csv").write_bytes(damage)
    assert kit.run("--fresh") == expected
    aside = kit.root / "clips" / "manifest.unreadable.csv"
    assert aside.exists() == (b"\xff" in damage)
    assert not aside.exists() or aside.read_bytes() == damage


def test_interruption_while_clips_are_replaced_is_rebuilt_next_time(kit, monkeypatch):
    kit.session("02_a", ["red green blue", "one two three"], "red green blue. one two three.")
    before = kit.run()
    moved = []

    def interrupted(src, dst):
        if moved:
            raise KeyboardInterrupt
        moved.append(dst)
        os.replace(src, dst)

    with monkeypatch.context() as m:
        m.setattr(clip_store.shutil, "move", interrupted)
        with pytest.raises(KeyboardInterrupt):
            process.main(["--fresh"])
    assert kit.run() == before
    assert len(kit.whisper) == 2


def test_interrupted_denoise_leaves_no_cleaned_file(kit, monkeypatch):
    folder = kit.session("02_a", ["red green blue"], "red green blue.")

    def interrupted(cmd, **_):
        kit.run_tool(cmd)
        if cmd[0] == "ffmpeg" and "pcm_s24le" in cmd:
            raise KeyboardInterrupt

    with monkeypatch.context() as m:
        m.setattr(denoiser.subprocess, "run", interrupted)
        with pytest.raises(KeyboardInterrupt):
            process.main([])
    assert not (kit.root / "cleaned" / "02_a" / "part1.wav").exists()
    assert folder.exists() and kit.run()[0]["status"] == "OK"


@pytest.mark.parametrize(
    ("code", "stderr", "reason"),
    [
        (1, b"Ill-formed WAVE file: no RIFF tag found\n", "deep-filter exited with code 1: Ill-formed WAVE file: no RIFF tag found"),
        (1, b"bad byte \xff here\n", "deep-filter exited with code 1: bad byte \ufffd here"),
        (3, b"", "deep-filter printed nothing and exited with code 3"),
        (3, b" \n", "deep-filter printed nothing and exited with code 3"),
    ],
)
def test_failed_denoise_says_why_and_leaves_the_old_files(kit, monkeypatch, code, stderr, reason):
    folder = kit.session("02_a", ["red green blue", "one two three"], "red green blue.")
    kit.run()
    cleaned = kit.root / "cleaned" / "02_a"
    before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in cleaned.iterdir()}
    assert set(before) == {"part1.wav", "part1.source.json", "rows.json"}
    recording(folder / "part1.wav", "one two three.")

    def failing(cmd, **options):
        if cmd[0] == "ffmpeg":
            return kit.run_tool(cmd)
        result = denoiser.subprocess.CompletedProcess(cmd, code, b"", stderr if options.get("capture_output") else None)
        if options.get("check"):
            result.check_returncode()
        return result

    with monkeypatch.context() as m:
        m.setattr(denoiser.subprocess, "run", failing)
        with pytest.raises(SystemExit) as stopped:
            process.main([])
    assert stopped.value.code == f"02_a/part1.wav: couldn't be denoised: {reason}"
    assert {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in cleaned.iterdir()} == before
    assert [r["status"] for r in kit.run()] == ["MISSING", "OK"]
    assert kit.denoised == ["part1.wav"]


def cleaned_files(kit):
    return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in (kit.root / "cleaned" / "02_a").iterdir()}


def session_with_a_new_take(kit):
    folder = kit.session("02_a", ["red green blue", "one two three"], "red green blue.")
    kit.run()
    before = cleaned_files(kit)
    assert set(before) == {"part1.wav", "part1.source.json", "rows.json"}
    recording(folder / "part1.wav", "one two three.")
    kit.denoised = []
    return folder / "part1.wav", before


TOOL_CALLS = ["first ffmpeg call", "deep-filter", "last ffmpeg call"]


def failing_tool(kit, monkeypatch, call, *, part=None, changes=0, failures=100, code=1, stderr=b"broken"):
    attempts = []

    def run_tool(cmd, **options):
        current = TOOL_CALLS[1] if cmd[0] != "ffmpeg" else TOOL_CALLS[0 if "pcm_f32le" in cmd else 2]
        if current != call or len(attempts) >= failures:
            kit.run_tool(cmd)
            return denoiser.subprocess.CompletedProcess(cmd, 0, b"", b"")
        attempts.append(cmd)
        if current != TOOL_CALLS[1]:
            Path(cmd[-1]).write_bytes(b"RIFF")
        if len(attempts) <= changes:
            modified = part.stat().st_mtime_ns + 10**9
            os.utime(part, ns=(modified, modified))
        result = denoiser.subprocess.CompletedProcess(cmd, code, b"", stderr if options.get("capture_output") else None)
        if options.get("check"):
            result.check_returncode()
        return result

    monkeypatch.setattr(denoiser.subprocess, "run", run_tool)
    return attempts


@pytest.mark.parametrize("call", TOOL_CALLS)
@pytest.mark.parametrize("failures", [1, 2])
def test_tool_that_fails_while_the_recording_changes_is_run_again(kit, monkeypatch, call, failures):
    part, _ = session_with_a_new_take(kit)
    attempts = failing_tool(kit, monkeypatch, call, part=part, changes=failures, failures=failures)
    process.main([])
    assert [r["status"] for r in kit.rows()] == ["MISSING", "OK"]
    assert len(attempts) == failures
    assert not (kit.root / "cleaned" / "02_a" / "part1.partial.wav").exists()


@pytest.mark.parametrize("call", TOOL_CALLS)
def test_tool_that_fails_while_the_recording_keeps_changing_stops_the_run(kit, monkeypatch, call):
    part, before = session_with_a_new_take(kit)
    attempts = failing_tool(kit, monkeypatch, call, part=part, changes=100)
    with pytest.raises(SystemExit) as stopped:
        process.main([])
    assert stopped.value.code == "02_a/part1.wav: kept changing while it was being denoised"
    assert len(attempts) == 3
    assert cleaned_files(kit) == before


@pytest.mark.parametrize("changes", [1, 2])
def test_tool_that_fails_on_a_later_attempt_without_a_change_is_reported(kit, monkeypatch, changes):
    part, before = session_with_a_new_take(kit)
    attempts = failing_tool(kit, monkeypatch, "deep-filter", part=part, changes=changes)
    with pytest.raises(SystemExit) as stopped:
        process.main([])
    assert stopped.value.code == "02_a/part1.wav: couldn't be denoised: deep-filter exited with code 1: broken"
    assert len(attempts) == changes + 1
    assert cleaned_files(kit) == before


@pytest.mark.parametrize("call", [TOOL_CALLS[0], TOOL_CALLS[2]])
def test_failed_ffmpeg_stops_the_run_and_leaves_the_old_files(kit, monkeypatch, call):
    _, before = session_with_a_new_take(kit)
    attempts = failing_tool(kit, monkeypatch, call)
    with pytest.raises(denoiser.subprocess.CalledProcessError) as stopped:
        process.main([])
    assert stopped.value.cmd[0] == "ffmpeg"
    assert len(attempts) == 1
    assert cleaned_files(kit) == before


def test_killed_deep_filter_shows_its_exit_code_and_what_it_printed(kit, monkeypatch):
    _, before = session_with_a_new_take(kit)
    failing_tool(kit, monkeypatch, "deep-filter", code=-9, stderr=b"a warning\n")
    with pytest.raises(SystemExit) as stopped:
        process.main([])
    assert stopped.value.code == "02_a/part1.wav: couldn't be denoised: deep-filter exited with code -9: a warning"
    assert cleaned_files(kit) == before


DENOISER = '#!/bin/sh\nmkdir -p "$3" && cp "$4" "$3/"\n'


@pytest.fixture
def missing_denoiser(kit, monkeypatch):
    published = kit.root / "published"
    published.write_text(DENOISER)
    name = denoiser.downloads.pinned_name("deep-filter")
    pin = denoiser.downloads.FILES[name]._replace(url=published.as_uri(), sha256=denoiser.downloads.sha256(published))
    monkeypatch.setitem(denoiser.downloads.FILES, name, pin)
    monkeypatch.setattr(denoiser, "ROOT", kit.root)
    monkeypatch.setattr(denoiser, "DEEP_FILTER", kit.root / "tools" / "deep-filter")
    monkeypatch.setattr(denoiser.subprocess, "run", lambda cmd, **o: kit.run_tool(cmd) if cmd[0] == "ffmpeg" else REAL_RUN(cmd, **o))
    return published


def test_missing_deep_filter_is_downloaded_when_a_recording_needs_it(kit, missing_denoiser):
    kit.session("02_a", ["red green blue"], "red green blue.")
    process.main([])
    assert statuses(kit.rows()) == [("02_s01", "OK", "1", "02_s01.wav")]
    assert (kit.root / "tools" / "deep-filter").read_text() == DENOISER


def test_deep_filter_is_not_downloaded_when_nothing_is_recorded(kit, missing_denoiser):
    kit.session("02_a", ["red green blue"])
    process.main([])
    assert not (kit.root / "tools").exists()


def test_deep_filter_that_cant_be_downloaded_stops_the_run(kit, missing_denoiser):
    _, before = session_with_a_new_take(kit)
    missing_denoiser.unlink()
    shutil.rmtree(kit.root / "tools")
    with pytest.raises(SystemExit, match="couldn't download .*check the internet connection"):
        process.main([])
    assert cleaned_files(kit) == before


def test_successful_denoise_prints_nothing(kit, monkeypatch, capfd):
    folder = kit.session("02_a", ["red green blue"], "red green blue.")

    def noisy(cmd, **options):
        kit.run_tool(cmd)
        if cmd[0] != "ffmpeg" and not options.get("capture_output"):
            print("enhanced part1.wav")
        return denoiser.subprocess.CompletedProcess(cmd, 0, b"enhanced part1.wav", b"a warning")

    monkeypatch.setattr(denoiser.subprocess, "run", noisy)
    process.denoise(folder / "part1.wav", kit.root / "cleaned" / "02_a" / "part1.wav")
    assert kit.denoised == ["part1.wav"]
    assert capfd.readouterr() == ("", "")


DENOISE_STEPS = ["before the first ffmpeg call", "during deep-filter", "after the last ffmpeg call"]


def replace_while_denoising(kit, step, part, times):
    remaining = iter(range(times))

    def change():
        if next(remaining, None) is not None:
            modified = part.stat().st_mtime_ns + 10**9
            recording(part, "one two three.")
            os.utime(part, ns=(modified, modified))

    def run_tool(cmd, **options):
        if step == DENOISE_STEPS[0] and "pcm_f32le" in cmd:
            change()
        kit.run_tool(cmd, **options)
        if (step == DENOISE_STEPS[1] and cmd[0] != "ffmpeg") or (step == DENOISE_STEPS[2] and "pcm_s24le" in cmd):
            change()

    return mock.patch.object(denoiser.subprocess, "run", run_tool)


@pytest.mark.parametrize("step", DENOISE_STEPS)
def test_recording_put_back_after_being_replaced_mid_denoise_is_denoised_again(kit, step):
    folder = kit.session("02_a", ["red green blue", "one two three"], "red green blue.")
    part = folder / "part1.wav"
    audio, info = part.read_bytes(), part.stat()
    with replace_while_denoising(kit, step, part, times=1):
        assert [r["status"] for r in kit.run()] == ["MISSING", "OK"]
    part.write_bytes(audio)
    os.utime(part, ns=(info.st_atime_ns, info.st_mtime_ns))
    assert [r["status"] for r in kit.run()] == ["OK", "MISSING"]
    assert kit.denoised == ["part1.wav"]


@pytest.mark.parametrize("step", DENOISE_STEPS)
def test_recording_replaced_once_mid_denoise_is_denoised_twice_in_that_run(kit, step):
    folder = kit.session("02_a", ["red green blue", "one two three"], "red green blue.")
    part = folder / "part1.wav"
    with replace_while_denoising(kit, step, part, times=1):
        assert [r["status"] for r in kit.run()] == ["MISSING", "OK"]
    assert kit.denoised == ["part1.wav", "part1.wav"]
    assert [r["status"] for r in kit.run()] == ["MISSING", "OK"]
    assert kit.denoised == []


def test_recording_replaced_mid_denoise_by_a_longer_take_with_the_same_time_is_denoised_again(kit):
    folder = kit.session("02_a", ["red green blue", "gold grey plum teal"], "red green blue.")
    part = folder / "part1.wav"
    info = part.stat()

    def run_tool(cmd, **options):
        kit.run_tool(cmd, **options)
        if cmd[0] != "ffmpeg" and len(kit.denoised) == 1:
            recording(part, "gold grey plum teal.")
            os.utime(part, ns=(info.st_atime_ns, info.st_mtime_ns))

    with mock.patch.object(denoiser.subprocess, "run", run_tool):
        assert [r["status"] for r in kit.run()] == ["MISSING", "OK"]
    assert part.stat().st_mtime_ns == info.st_mtime_ns and part.stat().st_size != info.st_size
    assert kit.denoised == ["part1.wav", "part1.wav"]


@pytest.mark.parametrize("step", DENOISE_STEPS)
def test_recording_that_keeps_changing_stops_the_run_and_leaves_the_old_files(kit, step):
    folder = kit.session("02_a", ["red green blue", "one two three"], "red green blue.")
    part = folder / "part1.wav"
    kit.run()
    cleaned = kit.root / "cleaned" / "02_a"
    before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in cleaned.iterdir()}
    assert set(before) == {"part1.wav", "part1.source.json", "rows.json"}
    recording(part, "one two three.")
    kit.denoised = []
    with replace_while_denoising(kit, step, part, times=10):
        with pytest.raises(SystemExit) as stopped:
            process.main([])
    assert stopped.value.code == "02_a/part1.wav: kept changing while it was being denoised"
    assert kit.denoised == ["part1.wav"] * 3
    assert {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in cleaned.iterdir()} == before
    assert [r["status"] for r in kit.run()] == ["MISSING", "OK"]
    assert kit.denoised == ["part1.wav"]


def test_clips_a_session_no_longer_makes_are_retired(kit):
    folder = kit.session("02_a", ["red green blue", "one two three"], "red green blue. one two three.")
    kit.session("03_b", ["one two three"], "one two three.")
    kit.run()
    (kit.root / "clips" / "mine.wav").write_bytes(b"x")
    (folder / "script.md").write_text("## Part 1\n1. red green blue")
    kit.run()
    assert kit.clips() == {"02_s01.wav", "03_s01.wav", "mine.wav"}
    assert [p.name for p in (kit.root / "cleaned" / "02_a" / "retired").iterdir()] == ["02_s02.wav"]


def test_retiring_the_same_name_again_keeps_both_clips(kit):
    folder = kit.session("02_a", ["red green blue"], "red green blue. one two three. gold grey plum.")
    for dropped in ("one two three", "gold grey plum"):
        (folder / "script.md").write_text(f"## Part 1\n1. red green blue\n2. {dropped}")
        kit.run()
        (folder / "script.md").write_text("## Part 1\n1. red green blue")
        kit.run()
    retired = kit.root / "cleaned" / "02_a" / "retired"
    heard = {p.name: heard_in(p)["transcription"][0]["text"].split() for p in retired.iterdir()}
    assert heard == {"02_s02.wav": ["one", "two", "three."], "02_s02_2.wav": ["gold", "grey", "plum."]}


def test_clips_are_retired_when_no_session_has_rows_left(kit):
    folder = kit.session("02_a", ["red green blue"], "red green blue.")
    kit.run()
    (folder / "script.md").write_text("")
    assert kit.run() == []
    assert kit.clips() == set()
    assert (kit.root / "cleaned" / "02_a" / "retired" / "02_s01.wav").exists()


def test_removed_recording_drops_its_rows(kit):
    folder = kit.session("02_a", ["red green blue"], "red green blue.", freetalk_x="gold grey plum teal.")
    kit.run()
    (folder / "freetalk_x.wav").unlink()
    assert [r["id"] for r in kit.run()] == ["02_s01"]
    assert kit.clips() == {"02_s01.wav"}


def test_sessions_sharing_a_number_never_lose_or_mix_clips(kit, capsys):
    kit.session("02_a", ["red green blue"], "red green blue.")
    folder = kit.session("02_b", ["one two three", "gold grey plum"], "one two three. gold grey plum.")
    kit.run()
    assert "02_a and 02_b write the same clip names" in capsys.readouterr().out
    kit.run()
    assert kit.heard("02_s01.wav") == ["one", "two", "three."]
    (folder / "script.md").write_text("## Part 1\n2. gold grey plum")
    kit.run()
    assert kit.heard("02_s01.wav") == ["red", "green", "blue."]


def test_unrecorded_session_is_reported_every_time(kit, capsys):
    kit.session("02_a", ["red green blue"], "red green blue.")
    kit.session("03_b", ["one two three"])
    kit.run()
    capsys.readouterr()
    kit.run()
    assert "03_b/part1.wav: not recorded yet\n" in capsys.readouterr().out
    assert kit.whisper == []
