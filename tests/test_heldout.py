import csv
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "voice_kit"))

import heldout  # noqa: E402

PACKS = Path(heldout.__file__).parent / "scripts"


def row(id, text, status="OK", file=None):
    return dict(id=id, status=status, file=f"{id}.wav" if file is None else file, text=text, duration="2.0")


def write_manifest(folder, rows):
    with open(folder / "manifest.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["id", "status", "file", "text", "duration"])
        writer.writeheader()
        writer.writerows(rows)


@pytest.fixture
def sentences(tmp_path, monkeypatch):
    path = tmp_path / "heldout.txt"
    path.write_text("Measure twice.\n\nIt's nineteen dollars.\n")
    monkeypatch.setattr(heldout, "LIST", path)
    return path


def test_split_keeps_held_out_sentences_out_of_training(sentences, tmp_path):
    rows = [row("s01", "Fresh bread."), row("s02", "Measure twice."), row("f01", "Free talk.", "FREE"), row("s03", "Other.", "CHECK")]
    write_manifest(tmp_path, rows)
    train, held = heldout.split(tmp_path)
    assert [r["id"] for r in train] == ["s01", "f01"]
    assert [r["id"] for r in held] == ["s02"]


def test_every_recording_of_a_held_out_sentence_is_held_out(sentences, tmp_path):
    rows = [row("s02", "Measure twice."), row("03_s09", "measure  twice"), row("03_f01", "It’s nineteen dollars!", "FREE")]
    write_manifest(tmp_path, rows)
    train, held = heldout.split(tmp_path)
    assert train == []
    assert [r["id"] for r in held] == ["s02", "03_s09", "03_f01"]


def test_unverified_or_missing_recordings_are_in_neither_part(sentences, tmp_path):
    write_manifest(tmp_path, [row("s02", "Measure twice.", "CHECK"), row("s03", "Fresh bread.", "OK", file="")])
    assert heldout.split(tmp_path) == ([], [])


def test_the_list_is_from_the_default_packs_and_spares_the_reference_clips():
    spoken = [
        line.split(". ", 1)[1]
        for pack in ("core.md", "numbers.md")
        for line in (PACKS / pack).read_text().splitlines()
        if line[:1].isdigit()
    ]
    listed = heldout.sentences()
    assert len(listed) == len(set(map(heldout.normalise, listed))) >= 6
    assert set(listed) <= set(spoken)
    assert not {spoken[1], spoken[4]} & set(listed)
